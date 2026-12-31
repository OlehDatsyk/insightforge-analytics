"""Request dependencies: who is calling, and what they may do in which workspace."""

import datetime as dt
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import BoundedSemaphore
from typing import Annotated, Any, TypeVar

from fastapi import Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import security, storage
from app.analytics.table import Column, Table
from app.config import get_settings
from app.db import get_db, now
from app.errors import AppError, Forbidden, NotFound
from app.models import ROLES, Dataset, Membership, User, UserSession

Db = Annotated[Session, Depends(get_db)]
T = TypeVar("T")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def cookie_name() -> str:
    # The __Host- prefix makes browsers refuse the cookie from a subdomain or without HTTPS.
    return "__Host-insightforge" if get_settings().secure_cookies else "insightforge"


@dataclass
class Auth:
    user: User
    session: UserSession


def optional_auth(request: Request, db: Db) -> Auth | None:
    token = request.cookies.get(cookie_name())
    if not token:
        return None
    session = db.get(UserSession, security.hash_token(token))
    if session is None or session.expires_at <= now():
        return None
    if request.method not in SAFE_METHODS and not security.csrf_matches(token, request.headers.get("x-csrf-token", "")):
        raise Forbidden("Your session could not be confirmed. Reload the page and try again.")
    user = db.get(User, session.user_id)
    if user is None:
        return None
    if now() - session.last_seen_at > dt.timedelta(minutes=10):
        session.last_seen_at = now()
        db.commit()
    return Auth(user, session)


def current_auth(auth: Annotated[Auth | None, Depends(optional_auth)]) -> Auth:
    if auth is None:
        raise AppError("Sign in to continue.", 401)
    return auth


CurrentAuth = Annotated[Auth, Depends(current_auth)]


@dataclass
class Member:
    """Proof that the caller belongs to the workspace in the URL. Every query filters by `workspace_id`."""

    user: User
    workspace_id: uuid.UUID
    role: str

    def get(self, db: Session, model: type[T], item_id: uuid.UUID, what: str) -> T:
        """Loads a record of this workspace. Records of other workspaces look exactly like missing ones."""
        entity: Any = model
        found = db.scalar(select(model).where(entity.id == item_id, entity.workspace_id == self.workspace_id))
        if found is None:
            raise NotFound(what)
        return found

    def check_room(self, db: Session, model: Any, limit: int, what: str) -> None:
        """Keeps one workspace from filling the database, and lists short enough to show completely."""
        if (db.scalar(select(func.count(model.id)).where(model.workspace_id == self.workspace_id)) or 0) >= limit:
            raise AppError(f"This workspace already has {limit} {what}. Delete some that you do not need.", 409)


def member(minimum: str) -> Callable[..., Member]:
    def check(workspace_id: uuid.UUID, auth: CurrentAuth, db: Db) -> Member:
        found = db.get(Membership, (workspace_id, auth.user.id))
        if found is None:
            raise NotFound("The workspace")
        if ROLES.index(found.role) < ROLES.index(minimum):
            raise Forbidden(f"Your role ({found.role}) does not allow this. It needs the role {minimum} or higher.")
        return Member(auth.user, workspace_id, found.role)

    return check


Viewer = Annotated[Member, Depends(member("viewer"))]
Analyst = Annotated[Member, Depends(member("analyst"))]
Admin = Annotated[Member, Depends(member("admin"))]
Owner = Annotated[Member, Depends(member("owner"))]


def open_table(dataset: Dataset) -> Table:
    if dataset.status == "failed":
        raise AppError(f"“{dataset.name}” could not be processed: {dataset.error}", 409)
    if dataset.status != "ready" or not dataset.data_key:
        raise AppError(f"“{dataset.name}” is still being processed. Try again in a moment.", 409)
    try:
        path = storage.local_path(dataset.data_key)
    except FileNotFoundError:
        raise AppError(
            f"The data of “{dataset.name}” is no longer on the server. Upload the file again.", 410
        ) from None
    columns = [
        Column(c.name, f"c{c.position}", c.dtype, c.role, c.decimals, c.missing, c.invalid, c.distinct, c.profile)
        for c in dataset.columns
    ]
    return Table(dataset.name, path, dataset.row_count or 0, columns, dataset.duplicate_rows or 0)


_slots: BoundedSemaphore | None = None
# Requests that wait for a slot occupy a thread. The rest stay free for everything else.
_queue = BoundedSemaphore(20)
BUSY = "The server is busy with other calculations. Try again in a moment."


@contextmanager
def analysis_slot() -> Iterator[None]:
    """Limits how many calculations run at once, so that many requests cannot exhaust the memory."""
    global _slots
    if _slots is None:
        _slots = BoundedSemaphore(get_settings().analysis_concurrency)
    if not _queue.acquire(blocking=False):
        raise AppError(BUSY, 503)
    try:
        if not _slots.acquire(timeout=20):
            raise AppError(BUSY, 503)
        try:
            yield
        finally:
            _slots.release()
    finally:
        _queue.release()
