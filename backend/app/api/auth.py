"""Registration, login, sessions and the user's own account."""

import datetime as dt
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import __version__, security, storage
from app.api import schemas as sc
from app.audit import record
from app.config import get_settings
from app.db import now
from app.deps import Auth, CurrentAuth, Db, cookie_name, optional_auth
from app.errors import AppError
from app.models import Dataset, Invitation, Membership, User, UserSession, Workspace

router = APIRouter(prefix="/api", tags=["account"])


def _set_session(db: Session, user: User, request: Request, response: Response) -> str:
    settings = get_settings()
    token = security.new_token()
    lifetime = dt.timedelta(days=settings.session_days)
    db.add(
        UserSession(
            token_hash=security.hash_token(token), user_id=user.id, expires_at=now() + lifetime,
            user_agent=request.headers.get("user-agent", "")[:200],
        )
    )  # fmt: skip
    response.set_cookie(
        cookie_name(), token, max_age=int(lifetime.total_seconds()), httponly=True, samesite="lax",
        secure=settings.secure_cookies, path="/",
    )  # fmt: skip
    return token


def _session_out(db: Session, user: User | None, token: str | None) -> sc.SessionOut:
    settings = get_settings()
    workspaces = []
    if user:
        rows = db.execute(
            select(Workspace, Membership.role)
            .join(Membership, Membership.workspace_id == Workspace.id)
            .where(Membership.user_id == user.id)
            .order_by(Membership.created_at, Workspace.name)
        )
        workspaces = [sc.WorkspaceRef(id=w.id, name=w.name, role=role) for w, role in rows]
    return sc.SessionOut(
        user=sc.UserOut.model_validate(user) if user else None,
        csrf_token=security.csrf_token(token) if user and token else "",
        workspaces=workspaces,
        server=sc.ServerInfo(
            version=__version__, max_upload_mb=settings.max_upload_mb, max_rows=settings.max_rows,
            max_columns=settings.max_columns, allow_registration=settings.allow_registration,
            demo_mode=settings.demo_mode,
        ),
    )  # fmt: skip


@router.get("/session")
def get_session(request: Request, db: Db, auth: Annotated[Auth | None, Depends(optional_auth)]) -> sc.SessionOut:
    return _session_out(db, auth.user if auth else None, request.cookies.get(cookie_name()))


@router.post("/auth/register", status_code=201)
def register(body: sc.RegisterIn, request: Request, response: Response, db: Db) -> sc.SessionOut:
    security.check_rate("register", security.client_ip(request), 10, 3600)
    invitation = find_invitation(db, body.invitation) if body.invitation else None
    if not get_settings().allow_registration and invitation is None:
        raise AppError("New accounts can only be created with an invitation.", 403)
    user = User(name=body.name, email=body.email, password_hash=security.hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError("There is already an account with this email address.", 409, field="email") from None
    if invitation:
        accept_invitation(db, invitation, user)
    else:
        create_workspace(db, f"{body.name[:80]}’s workspace", user)
    token = _set_session(db, user, request, response)
    db.commit()
    return _session_out(db, user, token)


@router.post("/auth/login")
def login(body: sc.LoginIn, request: Request, response: Response, db: Db) -> sc.SessionOut:
    ip = security.client_ip(request)
    security.check_rate("login-ip", ip, 50, 900)
    security.check_rate("login", f"{ip}|{body.email}", 10, 900)
    user = db.scalar(select(User).where(User.email == body.email))
    password_hash = user.password_hash if user else None
    db.rollback()  # do not hold a database connection while the password is checked
    if not security.verify_password(password_hash, body.password) or user is None:
        raise AppError("The email address or the password is wrong.", 401)
    token = _set_session(db, user, request, response)
    db.commit()
    return _session_out(db, user, token)


@router.post("/auth/logout")
def logout(auth: CurrentAuth, response: Response, db: Db) -> sc.Ok:
    db.delete(auth.session)
    db.commit()
    response.delete_cookie(cookie_name(), path="/", secure=get_settings().secure_cookies, httponly=True, samesite="lax")
    return sc.Ok()


@router.patch("/account")
def update_account(body: sc.AccountIn, auth: CurrentAuth, db: Db) -> sc.UserOut:
    auth.user.name = body.name
    db.commit()
    return sc.UserOut.model_validate(auth.user)


@router.post("/account/password")
def change_password(body: sc.PasswordIn, auth: CurrentAuth, db: Db) -> sc.Ok:
    security.check_rate("password", str(auth.user.id), 10, 900)
    if not security.verify_password(auth.user.password_hash, body.current_password):
        raise AppError("The current password is wrong.", 403, field="current_password")
    auth.user.password_hash = security.hash_password(body.new_password)
    # Whoever knew the old password is signed out everywhere else.
    _end_other_sessions(db, auth)
    db.commit()
    return sc.Ok()


@router.get("/account/sessions")
def list_sessions(auth: CurrentAuth, db: Db) -> list[sc.LoginSessionOut]:
    rows = db.scalars(
        select(UserSession)
        .where(UserSession.user_id == auth.user.id, UserSession.expires_at > now())
        .order_by(UserSession.last_seen_at.desc())
    )
    return [
        sc.LoginSessionOut(
            device=_device(s.user_agent), created_at=s.created_at, last_seen_at=s.last_seen_at,
            current=s.token_hash == auth.session.token_hash,
        )
        for s in rows
    ]  # fmt: skip


def _device(agent: str) -> str:
    browsers = (
        ("Edg/", "Edge"),
        ("OPR/", "Opera"),
        ("Firefox/", "Firefox"),
        ("Chrome/", "Chrome"),
        ("Safari/", "Safari"),
    )
    systems = (("Windows", "Windows"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
               ("Mac OS", "Mac"), ("Linux", "Linux"))  # fmt: skip
    browser = next((name for key, name in browsers if key in agent), "Unknown browser")
    system = next((name for key, name in systems if key in agent), "unknown device")
    return f"{browser} on {system}"


def _end_other_sessions(db: Session, auth: Auth) -> None:
    db.execute(
        delete(UserSession).where(
            UserSession.user_id == auth.user.id, UserSession.token_hash != auth.session.token_hash
        )
    )


@router.delete("/account/sessions")
def end_other_sessions(auth: CurrentAuth, db: Db) -> sc.Ok:
    _end_other_sessions(db, auth)
    db.commit()
    return sc.Ok()


@router.post("/account/delete")
def delete_account(body: sc.DeleteAccountIn, auth: CurrentAuth, response: Response, db: Db) -> sc.Ok:
    security.check_rate("password", str(auth.user.id), 10, 900)
    if not security.verify_password(auth.user.password_hash, body.password):
        raise AppError("The password is wrong.", 403, field="password")
    keys: list[str | None] = []
    for item in db.scalars(select(Membership).where(Membership.user_id == auth.user.id)).all():
        # Locked, so that the last two members cannot both leave at the same moment.
        everyone = db.scalars(
            select(Membership).where(Membership.workspace_id == item.workspace_id).with_for_update()
        ).all()
        others = [m for m in everyone if m.user_id != auth.user.id]
        if not others:
            keys += delete_workspace_records(db, item.workspace_id)
        elif item.role == "owner" and not any(m.role == "owner" for m in others):
            db.rollback()
            raise AppError(
                f"You are the only owner of “{item.workspace.name}”. Make another member an owner first.", 409
            )
    db.delete(auth.user)
    db.commit()
    storage.delete_files(*keys)
    response.delete_cookie(cookie_name(), path="/", secure=get_settings().secure_cookies, httponly=True, samesite="lax")
    return sc.Ok()


# ---------------------------------------------------------------- shared with workspaces.py


def create_workspace(db: Session, name: str, owner: User) -> Workspace:
    workspace = Workspace(name=name)
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=owner.id, role="owner"))
    record(db, "workspace.created", workspace.id, owner.id, name)
    return workspace


def delete_workspace_records(db: Session, workspace_id: uuid.UUID) -> list[str | None]:
    """Deletes the records and returns the files that can be removed after the commit."""
    rows = db.execute(select(Dataset.source_key, Dataset.data_key).where(Dataset.workspace_id == workspace_id))
    keys = [key for row in rows for key in row]
    db.execute(delete(Workspace).where(Workspace.id == workspace_id))
    return keys


def find_invitation(db: Session, token: str) -> Invitation:
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == security.hash_token(token)))
    if invitation is None or invitation.expires_at <= now():
        raise AppError("This invitation is not valid any more. Ask for a new one.", 410)
    return invitation


def accept_invitation(db: Session, invitation: Invitation, user: User) -> None:
    """An invitation works once. Whoever is already a member keeps the current role."""
    # Deleting it first decides between two people who use the same link at the same moment.
    used = db.scalar(delete(Invitation).where(Invitation.id == invitation.id).returning(Invitation.id))
    if used is None:
        raise AppError("This invitation is not valid any more. Ask for a new one.", 410)
    if db.get(Membership, (invitation.workspace_id, user.id)) is None:
        db.add(Membership(workspace_id=invitation.workspace_id, user_id=user.id, role=invitation.role))
        record(db, "member.joined", invitation.workspace_id, user.id, f"{user.name} as {invitation.role}")
