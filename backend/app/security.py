"""Passwords, session tokens, CSRF tokens, encryption at rest and rate limits."""

import base64
import hashlib
import hmac
import secrets
import time

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Request
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.config import get_settings
from app.db import session_factory
from app.errors import AppError
from app.models import RateLimit

# OWASP's low-memory Argon2id profile: a small server can check several logins at once.
_hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1)
# Checked when an account does not exist, so response times do not reveal which emails are registered.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        ok = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (Argon2Error, InvalidHashError):
        return False
    return ok and password_hash is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _derive(purpose: str) -> bytes:
    return hmac.new(get_settings().encryption_key.encode(), purpose.encode(), hashlib.sha256).digest()


def csrf_token(session_token: str) -> str:
    return hmac.new(_derive("csrf"), session_token.encode(), hashlib.sha256).hexdigest()


def csrf_matches(session_token: str, given: str) -> bool:
    return hmac.compare_digest(csrf_token(session_token).encode(), given.encode())


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_derive("credentials")))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        raise AppError(
            "The saved API key cannot be read because the server's encryption key has changed. "
            "Enter the API key again in the workspace settings.",
            503,
        ) from None


def client_ip(request: Request) -> str:
    """Trusts a proxy header only if the server is configured for one."""
    header = get_settings().client_ip_header
    if header and (value := request.headers.get(header)):
        return value.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def check_rate(bucket: str, who: str, limit: int, per_seconds: int) -> None:
    """Fixed window counter in the database, so that it also holds with several processes."""
    settings = get_settings()
    if not settings.rate_limits_enabled:
        return
    window = int(time.time()) // per_seconds * per_seconds
    key = f"{bucket}:{hashlib.sha256(who.encode()).hexdigest()[:32]}"
    insert = sqlite_insert if settings.is_sqlite else pg_insert
    statement = insert(RateLimit).values(key=key, window_start=window, count=1)
    upsert = statement.on_conflict_do_update(
        index_elements=["key", "window_start"], set_={"count": RateLimit.count + 1}
    ).returning(RateLimit.count)
    with session_factory()() as db:
        count = db.execute(upsert).scalar_one()
        if count == 1:
            db.execute(delete(RateLimit).where(RateLimit.window_start < int(time.time()) - 86_400))
        db.commit()
    if count > limit:
        wait = max(1, window + per_seconds - int(time.time()))
        minutes = f"{wait // 60 + 1} minutes" if wait >= 60 else f"{wait} seconds"
        raise AppError(f"Too many attempts. Try again in {minutes}.", 429)
