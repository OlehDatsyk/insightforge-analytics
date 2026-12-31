"""Commands for running and maintaining the server: python -m app.cli --help"""

import argparse
import getpass
import json
import logging
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def migrate() -> None:
    """Creates or updates the database tables. Existing data is kept."""
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(BACKEND / "alembic.ini"), "head")


def serve(host: str, port: int | None) -> None:
    import uvicorn

    from app.config import get_settings

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    migrate()
    # The app writes its own request log without query strings, as those can contain values of a dataset.
    uvicorn.run(
        "app.main:app", host=host, port=port or settings.port, access_log=False, server_header=False,
        proxy_headers=False, log_config=None, timeout_graceful_shutdown=20,
    )  # fmt: skip


def openapi(target: str) -> None:
    """Writes the API description that the TypeScript types of the web app are generated from."""
    from app.main import app

    text = json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    Path(target).write_text(text, encoding="utf-8", newline="\n")


def reset_password(email: str) -> int:
    """There is no email service, so a forgotten password is reset on the server."""
    from pydantic import TypeAdapter, ValidationError
    from sqlalchemy import delete, select

    from app import security
    from app.api.schemas import NewPassword
    from app.db import session_factory
    from app.models import User, UserSession

    with session_factory()() as db:
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            print("There is no account with this email address.")
            return 1
        password = getpass.getpass("New password (at least 10 characters): ")
        try:
            TypeAdapter(NewPassword).validate_python(password)
        except ValidationError as error:
            print(error.errors()[0]["msg"])
            return 1
        user.password_hash = security.hash_password(password)
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        db.commit()
    print("The password was changed. All devices were signed out.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the database tables")
    run = commands.add_parser("serve", help="update the database and start the server")
    run.add_argument("--host", default="127.0.0.1")
    run.add_argument("--port", type=int, help="default: PORT or 8000")
    schema = commands.add_parser("openapi", help="write the API description")
    schema.add_argument("target")
    reset = commands.add_parser("reset-password", help="set a new password for an account")
    reset.add_argument("email")
    given = parser.parse_args()
    if given.command == "migrate":
        migrate()
    elif given.command == "serve":
        serve(given.host, given.port)
    elif given.command == "openapi":
        openapi(given.target)
    else:
        return reset_password(given.email)
    return 0


if __name__ == "__main__":
    sys.exit(main())
