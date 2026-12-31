"""Headers, request limits, error messages and concurrency protection."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.main import app
from tests.conftest import Api

client = TestClient(app, raise_server_exceptions=False)


def test_security_headers() -> None:
    page, api = client.get("/api/session"), client.get("/")
    for response in (page, api):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"
    assert "script-src 'self';" in api.headers["content-security-policy"]


def test_health() -> None:
    response = client.get("/api/health")
    assert (response.status_code, response.json()["status"]) == (200, "ok")


def test_unknown_addresses() -> None:
    assert client.get("/api/nope").status_code == 404
    assert client.post("/api/workspaces/not-a-uuid/charts", json={}).status_code in (401, 422)
    for path in ("/../backend/app/config.py", "/%2e%2e/%2e%2e/.env", "/..%5c..%5c.env", "/assets/../../../.env"):
        response = client.get(path)
        assert "ENCRYPTION" not in response.text
        assert "import" not in response.text[:200]


def test_no_other_computer_is_contacted_for_a_file(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from pathlib import Path

    from app import main

    looked: list[str] = []
    real = Path.is_file

    def spy(self: Path) -> bool:
        looked.append(self.as_posix())
        return real(self)

    monkeypatch.setattr(Path, "is_file", spy)
    for path in ("///evil.example/share/x", "/%5c%5cevil.example%5cshare", "/C:/Windows/win.ini", "/a%00b"):
        client.get("http://testserver" + path)
    assert looked
    assert set(looked) == {(main.WEB / "index.html").as_posix()}


def test_large_requests_are_refused(api: Api) -> None:
    body = {"name": "x", "description": "y" * 1_100_000}
    assert api.call("POST", "/dashboards", json=body).status_code == 413
    chunks = (b"x" * 65_536 for _ in range(30))
    headers = {"content-type": "application/json"}
    assert api.call("POST", "/dashboards", content=chunks, headers=headers).status_code == 413


@pytest.mark.parametrize(
    ("error", "status"),
    [(RuntimeError("secret path C:/x"), 500), (OperationalError("select secret", {}, Exception("password=1")), 503)],
)
def test_errors_do_not_reveal_details(api: Api, monkeypatch, caplog, error, status) -> None:  # type: ignore[no-untyped-def]
    def broken(*_args: object, **_kwargs: object) -> None:
        raise error

    dataset = api.upload("a,b\n1,2\n")["id"]
    monkeypatch.setattr("app.api.datasets.run_step", broken)
    response = api.call("POST", f"/datasets/{dataset}/analyze", json={"step": {"op": "summary"}})
    assert response.status_code == status
    for secret in ("secret", "password=1", "Traceback"):
        assert secret not in response.text
        assert secret not in caplog.text


def test_calculations_are_limited(api: Api, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from threading import BoundedSemaphore

    from app import deps

    slots = BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setattr(slots, "acquire", lambda timeout: False)
    dataset = api.upload("a,b\n1,2\n")["id"]
    monkeypatch.setattr(deps, "_slots", slots)
    assert "busy" in api.post(f"/datasets/{dataset}/analyze", {"step": {"op": "summary"}}, 503)["message"]
    # Too many are waiting already: refused at once instead of blocking another thread.
    monkeypatch.setattr(slots, "acquire", lambda timeout: pytest.fail("must not wait"))
    monkeypatch.setattr(deps, "_queue", BoundedSemaphore(1))
    assert deps._queue.acquire(blocking=False)
    assert "busy" in api.post(f"/datasets/{dataset}/analyze", {"step": {"op": "summary"}}, 503)["message"]


def test_production_needs_real_settings(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    for name in ("DATABASE_URL", "ENCRYPTION_KEY", "APP_URL"):
        monkeypatch.delenv(name)
    base = {"_env_file": None, "app_env": "production", "data_dir": tmp_path}
    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        Settings(**base)
    with pytest.raises(ValueError, match="ENCRYPTION_KEY is required"):
        Settings(**base, database_url="postgres://x")
    with pytest.raises(ValueError, match="at least 32"):
        Settings(**base, database_url="postgres://x", encryption_key="short")
    good = Settings(
        **base, database_url="postgres://u:p@h/db", encryption_key="x" * 32, render_external_url="https://a.example/"
    )
    assert (good.database_url, good.app_url, good.secure_cookies) == (
        "postgresql+psycopg://u:p@h/db", "https://a.example", True,
    )  # fmt: skip


def test_the_api_description_is_not_public_in_production(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setattr(get_settings(), "app_env", "production")
    hidden = TestClient(create_app())
    assert hidden.get("/api/docs").status_code == 404
    assert hidden.get("/api/openapi.json").status_code == 404


def test_a_forgotten_password_can_be_reset_on_the_server(api: Api, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    from app import cli

    monkeypatch.setattr("getpass.getpass", lambda _prompt: "short")
    assert cli.reset_password(api.email) == 1
    monkeypatch.setattr("getpass.getpass", lambda _prompt: "a brand new password")
    assert cli.reset_password("nobody@example.com") == 1
    assert cli.reset_password(api.email) == 0
    assert "a brand new password" not in capsys.readouterr().out
    api.get("/datasets", 401)
    api.post("/api/auth/login", {"email": api.email, "password": "a brand new password"})


def test_the_database_matches_the_models() -> None:
    from alembic import command
    from alembic.config import Config

    from app.cli import BACKEND

    command.check(Config(BACKEND / "alembic.ini"))


def test_request_log_has_no_query_strings(api, caplog):
    with caplog.at_level("INFO", logger="insightforge.requests"):
        api.http.get("/api/session?secret=cell-value")
        api.http.get("/api/evil%0A2026-01-01 fake line")
    lines = [r.getMessage() for r in caplog.records if r.name == "insightforge.requests"]
    assert any(line.startswith("GET /api/session 200 ") for line in lines)
    assert not any("cell-value" in line or "\n" in line for line in lines)
