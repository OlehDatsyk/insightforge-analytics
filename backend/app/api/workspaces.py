"""Workspaces, members, invitations, AI settings, audit log and the overview page."""

import datetime as dt
import uuid
from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app import security, storage
from app.api import schemas as sc
from app.api.auth import accept_invitation, create_workspace, delete_workspace_records, find_invitation
from app.api.content import list_analyses
from app.audit import record
from app.db import now
from app.deps import Admin, CurrentAuth, Db, Owner, Viewer
from app.errors import AppError, Forbidden, NotFound
from app.models import (
    ROLES,
    AiSettings,
    AuditEvent,
    Chart,
    Dashboard,
    DashboardWidget,
    Dataset,
    Invitation,
    Membership,
    Report,
    User,
    WorkerHeartbeat,
    Workspace,
)

router = APIRouter(prefix="/api", tags=["workspaces"])
W = "/workspaces/{workspace_id}"


@router.post("/workspaces", status_code=201)
def create(body: sc.WorkspaceIn, auth: CurrentAuth, db: Db) -> sc.WorkspaceRef:
    owned = db.scalar(select(func.count()).where(Membership.user_id == auth.user.id, Membership.role == "owner"))
    if (owned or 0) >= 10:
        raise AppError("You can own up to 10 workspaces.", 409)
    workspace = create_workspace(db, body.name, auth.user)
    db.commit()
    return sc.WorkspaceRef(id=workspace.id, name=workspace.name, role="owner")


@router.patch(W)
def rename(body: sc.WorkspaceIn, me: Admin, db: Db) -> sc.WorkspaceRef:
    workspace = db.get_one(Workspace, me.workspace_id)
    workspace.name = body.name
    record(db, "workspace.renamed", me.workspace_id, me.user.id, body.name)
    db.commit()
    return sc.WorkspaceRef(id=workspace.id, name=workspace.name, role=me.role)


@router.delete(W)
def delete(me: Owner, db: Db) -> sc.Ok:
    keys = delete_workspace_records(db, me.workspace_id)
    db.commit()
    storage.delete_files(*keys)
    return sc.Ok()


# ---------------------------------------------------------------- members


@router.get(f"{W}/members")
def members(me: Viewer, db: Db) -> list[sc.MemberOut]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == me.workspace_id)
        .order_by(Membership.created_at)
    )
    return [
        sc.MemberOut(user_id=u.id, name=u.name, email=u.email, role=m.role, joined_at=m.created_at) for m, u in rows
    ]


def _target(db: Db, me: Admin, user_id: uuid.UUID) -> Membership:
    found = db.get(Membership, (me.workspace_id, user_id))
    if found is None:
        raise NotFound("The member")
    if found.role == "owner":
        if me.role != "owner":
            raise Forbidden("Only an owner can change another owner.")
        # Lock all owners, so that two owners cannot remove each other at the same moment.
        owners = db.scalars(
            select(Membership)
            .where(Membership.workspace_id == me.workspace_id, Membership.role == "owner")
            .with_for_update()
        ).all()
        if len(owners) == 1:
            raise AppError("A workspace needs at least one owner. Make another member an owner first.", 409)
    return found


@router.patch(f"{W}/members/{{user_id}}")
def change_role(user_id: uuid.UUID, body: sc.RoleIn, me: Admin, db: Db) -> sc.Ok:
    if ROLES.index(body.role) > ROLES.index(me.role):
        raise Forbidden("You cannot give a higher role than your own.")
    target = _target(db, me, user_id)
    target.role = body.role
    record(db, "member.role_changed", me.workspace_id, me.user.id, f"{target.user.name}: {body.role}")
    db.commit()
    return sc.Ok()


@router.delete(f"{W}/members/{{user_id}}")
def remove_member(user_id: uuid.UUID, me: Viewer, db: Db) -> sc.Ok:
    """Admins can remove members. Everyone can leave."""
    if user_id != me.user.id and me.role not in ("admin", "owner"):
        raise Forbidden("Only an admin can remove other members.")
    target = _target(db, me, user_id)
    record(db, "member.removed", me.workspace_id, me.user.id, target.user.name)
    db.delete(target)
    db.commit()
    return sc.Ok()


@router.get(f"{W}/invitations")
def invitations(me: Admin, db: Db) -> list[sc.InvitationOut]:
    rows = db.scalars(
        select(Invitation)
        .where(Invitation.workspace_id == me.workspace_id, Invitation.expires_at > now())
        .order_by(Invitation.created_at.desc())
    )
    return [sc.InvitationOut.model_validate(row) for row in rows]


@router.post(f"{W}/invitations", status_code=201)
def invite(body: sc.InviteIn, me: Admin, db: Db) -> sc.InvitationCreated:
    security.check_rate("invite", str(me.user.id), 30, 3600)
    token = security.new_token()
    invitation = Invitation(
        workspace_id=me.workspace_id, token_hash=security.hash_token(token), role=body.role,
        created_by=me.user.id, expires_at=now() + dt.timedelta(days=7),
    )  # fmt: skip
    db.add(invitation)
    record(db, "invitation.created", me.workspace_id, me.user.id, body.role)
    db.commit()
    return sc.InvitationCreated(**sc.InvitationOut.model_validate(invitation).model_dump(), token=token)


@router.delete(f"{W}/invitations/{{invitation_id}}")
def revoke_invitation(invitation_id: uuid.UUID, me: Admin, db: Db) -> sc.Ok:
    db.delete(me.get(db, Invitation, invitation_id, "The invitation"))
    record(db, "invitation.revoked", me.workspace_id, me.user.id)
    db.commit()
    return sc.Ok()


@router.post("/invitations/preview")
def preview_invitation(body: sc.TokenIn, request: Request, db: Db) -> sc.InvitationPreview:
    security.check_rate("invitation", security.client_ip(request), 60, 900)
    invitation = find_invitation(db, body.token)
    name = db.get_one(Workspace, invitation.workspace_id).name
    return sc.InvitationPreview(workspace=name, role=invitation.role)


@router.post("/invitations/accept")
def accept(body: sc.TokenIn, auth: CurrentAuth, db: Db) -> sc.Ok:
    security.check_rate("invitation-accept", str(auth.user.id), 30, 900)
    accept_invitation(db, find_invitation(db, body.token), auth.user)
    db.commit()
    return sc.Ok()


# ---------------------------------------------------------------- AI settings


@router.get(f"{W}/ai")
def get_ai(me: Viewer, db: Db) -> sc.AiSettingsOut:
    saved = db.get(AiSettings, me.workspace_id)
    if saved is None:
        return sc.AiSettingsOut(configured=False)
    return sc.AiSettingsOut(
        configured=True, provider=saved.provider, model=saved.model,
        key_hint=saved.key_hint if me.role in ("admin", "owner") else None, share_results=saved.share_results,
    )  # fmt: skip


@router.put(f"{W}/ai")
def save_ai(body: sc.AiSettingsIn, me: Admin, db: Db) -> sc.AiSettingsOut:
    saved = db.get(AiSettings, me.workspace_id)
    if saved is None or saved.provider != body.provider:
        if not body.api_key:
            raise AppError("Enter the API key of this provider.", 422, field="api_key")
        if saved is None:
            saved = AiSettings(workspace_id=me.workspace_id)
            db.add(saved)
    if body.api_key:
        key = body.api_key.strip()
        saved.api_key_encrypted, saved.key_hint = security.encrypt(key), key[-4:]
    saved.provider, saved.model, saved.share_results = body.provider, body.model, body.share_results
    record(db, "ai.configured", me.workspace_id, me.user.id, f"{body.provider}, {body.model}")
    db.commit()
    return get_ai(me, db)


@router.delete(f"{W}/ai")
def delete_ai(me: Admin, db: Db) -> sc.Ok:
    if saved := db.get(AiSettings, me.workspace_id):
        db.delete(saved)
        record(db, "ai.removed", me.workspace_id, me.user.id, saved.provider)
        db.commit()
    return sc.Ok()


@router.post(f"{W}/ai/models")
def ai_models(body: sc.AiKeyIn, me: Admin, db: Db) -> sc.AiModels:
    """Checks a key by listing the provider's models. Providers do not charge for this request."""
    from app.ai.providers import list_models

    security.check_rate("ai-models", str(me.user.id), 20, 900)
    key = body.api_key.strip() if body.api_key else None
    if key is None:
        saved = db.get(AiSettings, me.workspace_id)
        if saved is None or saved.provider != body.provider:
            raise AppError("Enter the API key of this provider.", 422, field="api_key")
        key = security.decrypt(saved.api_key_encrypted)
    db.rollback()  # no database connection is held while waiting for the provider
    return sc.AiModels(models=list_models(body.provider, key))


# ---------------------------------------------------------------- audit log and overview


@router.get(f"{W}/audit")
def audit_log(me: Admin, db: Db) -> list[sc.AuditOut]:
    rows = db.execute(
        select(AuditEvent, User.name)
        .outerjoin(User, User.id == AuditEvent.user_id)
        .where(AuditEvent.workspace_id == me.workspace_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(200)
    )
    return [
        sc.AuditOut(id=e.id, action=e.action, target=e.target, user=name, created_at=e.created_at) for e, name in rows
    ]


def worker_running(db: Db) -> bool:
    seen = db.scalar(select(func.max(WorkerHeartbeat.seen_at)))
    return seen is not None and now() - seen < dt.timedelta(seconds=90)


@router.get(f"{W}/overview")
def overview(me: Viewer, db: Db) -> sc.Overview:
    def count(model: Any) -> int:
        return db.scalar(select(func.count(model.id)).where(model.workspace_id == me.workspace_id)) or 0

    def recent(model: Any, order: str = "created_at", limit: int = 5) -> list[Any]:
        query = select(model).where(model.workspace_id == me.workspace_id)
        return list(db.scalars(query.order_by(getattr(model, order).desc()).limit(limit)))

    by_status = db.execute(
        select(Dataset.status, func.count(), func.sum(Dataset.row_count))
        .where(Dataset.workspace_id == me.workspace_id)
        .group_by(Dataset.status)
    ).all()
    widgets = dict(
        db.execute(
            select(DashboardWidget.dashboard_id, func.count())
            .where(DashboardWidget.workspace_id == me.workspace_id)
            .group_by(DashboardWidget.dashboard_id)
        )
        .tuples()
        .all()
    )
    return sc.Overview(
        datasets=sum(row[1] for row in by_status),
        datasets_by_status={row[0]: row[1] for row in by_status},
        rows=int(sum(row[2] or 0 for row in by_status)),
        charts=count(Chart), dashboards=count(Dashboard), reports=count(Report),
        recent_datasets=[sc.DatasetOut.model_validate(d) for d in recent(Dataset)],
        recent_analyses=list_analyses(me, db)[:6],
        recent_dashboards=[
            sc.DashboardRef(
                id=d.id, name=d.name, description=d.description, updated_at=d.updated_at,
                widget_count=widgets.get(d.id, 0),
            )
            for d in recent(Dashboard, "updated_at")
        ],
        recent_reports=[sc.ReportRef.model_validate(r) for r in recent(Report)],
        worker_running=worker_running(db),
    )  # fmt: skip
