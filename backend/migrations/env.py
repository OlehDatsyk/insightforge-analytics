"""Runs migrations with the engine of the application, on SQLite and on PostgreSQL."""

from alembic import context
from sqlalchemy import text

from app import models  # noqa: F401 - registers all tables
from app.db import Base, UtcDateTime, get_engine

LOCK = 7_203_115  # any fixed number: two servers that start together must not migrate at the same time


def render_item(kind: str, item: object, _context: object) -> str | bool:
    """Migrations use plain column types, so they keep working when the application code changes."""
    return "sa.DateTime(timezone=True)" if kind == "type" and isinstance(item, UtcDateTime) else False


with get_engine().connect() as connection:
    postgres = connection.dialect.name == "postgresql"
    if postgres:
        connection.execute(text("select pg_advisory_lock(:key)"), {"key": LOCK})
        connection.execute(text("set statement_timeout = 0"))
        connection.commit()
    try:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            render_as_batch=not postgres,
            compare_type=True,
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()
    finally:
        if postgres:
            connection.rollback()
            connection.execute(text("select pg_advisory_unlock(:key)"), {"key": LOCK})
            connection.commit()
