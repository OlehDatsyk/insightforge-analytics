"""Accounts, sessions, CSRF and rate limits."""

import datetime as dt

from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import security
from app.db import now, session_factory
from app.main import app
from app.models import User, UserSession
from tests.conftest import PASSWORD, Api


def test_register_login_and_logout() -> None:
    api = Api("Maria")
    session = api.get("/api/session")
    assert session["user"]["name"] == "Maria"
    assert session["workspaces"][0]["role"] == "owner"
    api.post("/api/auth/logout")
    assert api.get("/api/session")["user"] is None
    api.get("/datasets", 401)

    api.post("/api/auth/login", {"email": api.email, "password": "wrong password"}, 401)
    again = api.post("/api/auth/login", {"email": f" {api.email.upper()} ", "password": PASSWORD})
    assert again["user"]["id"] == api.user["id"]


def test_the_password_and_the_session_token_are_stored_as_hashes() -> None:
    api = Api()
    token = api.http.cookies["insightforge"]
    with session_factory()() as db:
        user = db.scalar(select(User).where(User.email == api.email))
        assert user is not None
        assert user.password_hash.startswith("$argon2id$")
        session = db.scalar(select(UserSession).where(UserSession.user_id == user.id))
        assert session is not None
        assert session.token_hash != token
        assert security.hash_token(token) == session.token_hash


def test_registration_is_validated(api: Api) -> None:
    client = TestClient(app)

    def register(**changes: str) -> tuple[int, str | None]:
        body = {"name": "A", "email": "new@example.com", "password": PASSWORD, **changes}
        response = client.post("/api/auth/register", json=body)
        return response.status_code, response.json().get("field")

    assert register(email=api.email.upper()) == (409, "email")
    assert register(email="no-at-sign") == (422, "email")
    assert register(password="short") == (422, "password")
    assert register(password="aaaaaaaaaaaaaa") == (422, "password")
    assert register(name="   ") == (422, "name")


def test_validation_errors_do_not_repeat_the_input() -> None:
    response = TestClient(app).post(
        "/api/auth/register", json={"name": "A", "email": "a@example.com", "password": "s3cret!"}
    )
    assert response.status_code == 422
    assert "s3cret!" not in response.text


def test_login_does_not_reveal_whether_an_account_exists(api: Api) -> None:
    client = TestClient(app)
    known = client.post("/api/auth/login", json={"email": api.email, "password": "wrong password"})
    unknown = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong password"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())


def test_changes_need_the_csrf_token(api: Api) -> None:
    del api.http.headers["x-csrf-token"]
    api.post("/dashboards", {"name": "Attack"}, 403)
    api.http.headers["x-csrf-token"] = "0" * 64
    api.post("/dashboards", {"name": "Attack"}, 403)
    assert api.get("/dashboards") == []


def test_requests_from_other_websites_are_refused(api: Api) -> None:
    for headers in (
        {"origin": "https://evil.example"},
        {"origin": "null"},
        {"sec-fetch-site": "cross-site"},
        {"origin": "http://testserver", "sec-fetch-site": "same-site"},
    ):
        assert api.call("POST", "/dashboards", json={"name": "x"}, headers=headers).status_code == 403
    assert (
        api.call("POST", "/dashboards", json={"name": "x"}, headers={"origin": "http://testserver"}).status_code == 201
    )


def test_cookie_flags(settings) -> None:  # type: ignore[no-untyped-def]
    client = TestClient(app, base_url="https://testserver")
    settings(app_url="https://testserver")
    body = {"name": "A", "email": f"{dt.datetime.now().timestamp()}@example.com", "password": PASSWORD}
    response = client.post("/api/auth/register", json=body)
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-insightforge=")
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert flag in cookie
    assert "Domain" not in cookie
    assert response.headers["strict-transport-security"]


def test_expired_sessions_do_not_work(api: Api) -> None:
    with session_factory()() as db:
        db.execute(update(UserSession).values(expires_at=now() - dt.timedelta(seconds=1)))
        db.commit()
    api.get("/datasets", 401)


def test_a_new_password_ends_other_sessions(api: Api) -> None:
    other = TestClient(app)
    assert other.post("/api/auth/login", json={"email": api.email, "password": PASSWORD}).status_code == 200
    assert len(api.get("/api/account/sessions")) == 2
    api.post("/api/account/password", {"current_password": "wrong", "new_password": "another password"}, 403)
    api.post("/api/account/password", {"current_password": PASSWORD, "new_password": "another password"})
    assert other.get("/api/session").json()["user"] is None
    assert api.get("/api/session")["user"]
    assert other.post("/api/auth/login", json={"email": api.email, "password": PASSWORD}).status_code == 401


def test_logins_are_rate_limited(settings) -> None:  # type: ignore[no-untyped-def]
    settings(rate_limits_enabled=True)
    client = TestClient(app)
    body = {"email": "victim@example.com", "password": "guess guess"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10
    assert codes[10:] == [429] * 2


def test_the_client_address_header_is_only_trusted_if_configured(settings) -> None:  # type: ignore[no-untyped-def]
    settings(rate_limits_enabled=True)
    client = TestClient(app)

    def codes(email: str) -> list[int]:
        return [
            client.post(
                "/api/auth/login",
                json={"email": email, "password": "guess guess"},
                headers={"x-forwarded-for": f"10.0.0.{i}", "cf-connecting-ip": f"10.0.0.{i}"},
            ).status_code
            for i in range(11)
        ]

    assert codes("spoof@example.com")[-1] == 429
    settings(client_ip_header="cf-connecting-ip")
    assert codes("spoof2@example.com")[-1] == 401


def test_registration_can_be_closed(settings) -> None:  # type: ignore[no-untyped-def]
    owner = Api()
    settings(allow_registration=False)
    body = {"name": "A", "email": "late@example.com", "password": PASSWORD}
    assert TestClient(app).post("/api/auth/register", json=body).status_code == 403
    assert owner.invite("viewer").get("/api/session")["workspaces"][0]["role"] == "viewer"


def test_deleting_an_account_deletes_its_own_workspace() -> None:
    api = Api()
    dataset = api.upload("a,b\n1,2\n3,4\n")
    member = api.invite("viewer")
    api.post("/api/account/delete", {"password": "wrong"}, 403)
    api.post("/api/account/delete", {"password": PASSWORD}, 409)  # the workspace would have no owner
    member.delete(f"/members/{member.user['id']}")
    api.post("/api/account/delete", {"password": PASSWORD})
    with session_factory()() as db:
        assert db.scalar(select(User).where(User.email == api.email)) is None
    from app.config import get_settings

    assert not list((get_settings().data_dir / "files").rglob(f"{dataset['id']}/*"))
