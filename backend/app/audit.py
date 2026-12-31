"""Who did what in a workspace. Never stores cell values, questions, keys or IP addresses."""

import uuid

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record(
    db: Session, action: str, workspace_id: uuid.UUID | None, user_id: uuid.UUID | None, target: str = ""
) -> None:
    """Added to the caller's transaction: the event exists exactly if the change does."""
    db.add(AuditEvent(action=action, workspace_id=workspace_id, user_id=user_id, target=target[:300]))
