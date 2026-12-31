"""Every test process gets its own empty database and data folder.

By default the tests use SQLite. Set TEST_DATABASE_URL to run them on PostgreSQL.
"""

import atexit
import os
import shutil
import tempfile
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

_DATA = Path(tempfile.mkdtemp(prefix="insightforge-test-"))
atexit.register(shutil.rmtree, _DATA, ignore_errors=True)
_WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
_SERVER = os.environ.get("TEST_DATABASE_URL", "")
_NAME = f"insightforge_test_{_WORKER}"

for _key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
    os.environ.pop(_key, None)
os.environ |= {
    "APP_ENV": "test",
    "APP_URL": "http://testserver",
    "DATA_DIR": str(_DATA),
    "ENCRYPTION_KEY": "test-key-that-is-long-enough-for-tests-only",
    "RATE_LIMITS_ENABLED": "false",
    "DATABASE_URL": f"{_SERVER.rsplit('/', 1)[0]}/{_NAME}"
    if _SERVER
    else f"sqlite:///{(_DATA / 'test.db').as_posix()}",
}

if _SERVER:
    import psycopg

    with psycopg.connect(_SERVER, autocommit=True) as _connection:
        _connection.execute(f"drop database if exists {_NAME} with (force)")
        _connection.execute(f"create database {_NAME}")

from fastapi.testclient import TestClient  # noqa: E402

from app import cli  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import session_factory  # noqa: E402
from app.jobs import queue  # noqa: E402
from app.jobs.handlers import run_job  # noqa: E402
from app.main import app  # noqa: E402
from tests.helpers import SAMPLES  # noqa: E402

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    cli.migrate()


def run_jobs() -> None:
    """Runs everything that is waiting, in this process."""
    while True:
        with session_factory()() as db:
            job = queue.claim(db)
        if job is None:
            return
        run_job(job.id)


class Api:
    """A signed-in browser: keeps the cookie, sends the CSRF token, knows the workspace."""

    def __init__(self, name: str = "Test Person", **register: Any):
        self.http = TestClient(app, raise_server_exceptions=False)
        self.email = f"{uuid.uuid4().hex[:12]}@example.com"
        body = {"name": name, "email": self.email, "password": PASSWORD, **register}
        response = self.http.post("/api/auth/register", json=body)
        assert response.status_code == 201, response.text
        self.load(response.json())

    def load(self, session: dict[str, Any]) -> None:
        self.user = session["user"]
        self.http.headers["x-csrf-token"] = session["csrf_token"]
        self.workspace = session["workspaces"][0]["id"]

    def url(self, path: str) -> str:
        return path if path.startswith("/api") else f"/api/workspaces/{self.workspace}{path}"

    def call(self, method: str, path: str, **options: Any) -> Any:
        return self.http.request(method, self.url(path), **options)

    def get(self, path: str, status: int = 200, **options: Any) -> Any:
        return self._json(self.call("GET", path, **options), status)

    def post(self, path: str, body: Any = None, status: int = 200) -> Any:
        return self._json(self.call("POST", path, json=body), status)

    def put(self, path: str, body: Any, status: int = 200) -> Any:
        return self._json(self.call("PUT", path, json=body), status)

    def patch(self, path: str, body: Any, status: int = 200) -> Any:
        return self._json(self.call("PATCH", path, json=body), status)

    def delete(self, path: str, status: int = 200) -> Any:
        return self._json(self.call("DELETE", path), status)

    @staticmethod
    def _json(response: Any, status: int) -> Any:
        assert response.status_code == status, f"{response.status_code}: {response.text[:500]}"
        return response.json()

    def upload(self, content: bytes | str, name: str = "data.csv", status: int = 201, run: bool = True) -> Any:
        data = content.encode() if isinstance(content, str) else content
        result = self._json(self.call("POST", "/datasets/upload", content=data, headers={"x-file-name": name}), status)
        if status == 201 and run:
            run_jobs()
            return self.get(f"/datasets/{result['id']}")
        return result

    def invite(self, role: str) -> "Api":
        token = self.post("/invitations", {"role": role}, 201)["token"]
        return Api(f"The {role}", invitation=token)


@pytest.fixture
def api() -> Api:
    return Api()


@pytest.fixture(scope="module")
def shop() -> Api:
    """A workspace with the demonstration dataset. Tests only read from it."""
    found = Api("Shop Owner")
    found.sales = found.upload((SAMPLES / "demo-retail-sales.csv").read_bytes(), "sales.csv")  # type: ignore[attr-defined]
    assert found.sales["status"] == "ready"  # type: ignore[attr-defined]
    return found


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Changes server settings for one test."""

    def change(**values: Any) -> None:
        for key, value in values.items():
            monkeypatch.setattr(get_settings(), key, value)

    yield change
