"""Questions in natural language. Conversations are private to the person who asked."""

import datetime as dt
import uuid
from typing import Any

from fastapi import APIRouter
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import security
from app.ai import assistant, builtin
from app.api import schemas as sc
from app.api.datasets import save_analysis, table_of
from app.db import now
from app.deps import Db, Member, Viewer
from app.errors import AiUnavailable, NotFound
from app.models import AiConversation, AiMessage, AiSettings

KEEP_CONVERSATIONS = 100  # for each person and workspace; the oldest are deleted, and the page says so
router = APIRouter(prefix="/api/workspaces/{workspace_id}/assistant", tags=["assistant"])


def _conversation(me: Member, db: Session, conversation_id: uuid.UUID) -> AiConversation:
    found = me.get(db, AiConversation, conversation_id, "The conversation")
    if found.user_id != me.user.id:
        raise NotFound("The conversation")
    return found


@router.get("/suggestions/{dataset_id}")
def suggestions(dataset_id: uuid.UUID, me: Viewer, db: Db) -> list[str]:
    return builtin.suggestions(table_of(me, db, dataset_id))


@router.post("/ask")
def ask(body: sc.AskIn, me: Viewer, db: Db) -> sc.ConversationOut:
    user_id = me.user.id
    security.check_rate("ask", str(user_id), 40, 300)
    history = []
    if body.conversation_id:
        previous = _conversation(me, db, body.conversation_id)
        if previous.dataset_id == body.dataset_id:
            questions = [m.text for m in previous.messages if m.role == "user"]
            plans: list[Any] = [
                m.answer.get("plan", []) if m.answer else [] for m in previous.messages if m.role == "assistant"
            ]
            history = [{"question": q, "plan": p} for q, p in zip(questions, plans, strict=False)]
    connection, notice = None, None
    if body.use_ai:
        try:
            connection = assistant.connection_for(db.get(AiSettings, me.workspace_id))
        except AiUnavailable as error:
            notice = error.message
    # Releases the database connection: the AI provider can take a minute to answer.
    table = table_of(me, db, body.dataset_id)
    answer = assistant.answer(table, body.question, connection, history)
    answer["notice"] = answer["notice"] or notice

    if body.conversation_id:
        conversation = _conversation(me, db, body.conversation_id)
        conversation.dataset_id, conversation.updated_at = body.dataset_id, now()
    else:
        conversation = AiConversation(
            workspace_id=me.workspace_id, user_id=user_id, dataset_id=body.dataset_id, title=body.question[:200]
        )
        db.add(conversation)
        db.flush()
        old = (
            select(AiConversation.id)
            .where(AiConversation.workspace_id == me.workspace_id, AiConversation.user_id == user_id)
            .order_by(AiConversation.updated_at.desc())
            .offset(KEEP_CONVERSATIONS)
        )
        db.execute(delete(AiConversation).where(AiConversation.id.in_(list(db.scalars(old)))))
    asked = now()
    db.add(AiMessage(conversation_id=conversation.id, role="user", text=body.question, created_at=asked))
    # Clocks can be coarse: the answer must still be sorted after the question.
    answered = asked + dt.timedelta(milliseconds=1)
    db.add(
        AiMessage(
            conversation_id=conversation.id,
            role="assistant",
            text=answer["summary"],
            answer=answer,
            created_at=answered,
        )
    )
    save_analysis(db, me, body.dataset_id, "question", body.question, {"conversation_id": str(conversation.id)})
    db.commit()
    db.expire_all()
    return sc.ConversationOut.model_validate(_conversation(me, db, conversation.id))


@router.get("/conversations")
def conversations(me: Viewer, db: Db) -> list[sc.ConversationRef]:
    rows = db.scalars(
        select(AiConversation)
        .where(AiConversation.workspace_id == me.workspace_id, AiConversation.user_id == me.user.id)
        .order_by(AiConversation.updated_at.desc())
        .limit(KEEP_CONVERSATIONS)
    )
    return [sc.ConversationRef.model_validate(row) for row in rows]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: uuid.UUID, me: Viewer, db: Db) -> sc.ConversationOut:
    return sc.ConversationOut.model_validate(_conversation(me, db, conversation_id))


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: uuid.UUID, me: Viewer, db: Db) -> sc.Ok:
    db.delete(_conversation(me, db, conversation_id))
    db.commit()
    return sc.Ok()
