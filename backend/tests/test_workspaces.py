"""Roles, invitations and the separation of workspaces."""

import uuid

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

from app.api.auth import accept_invitation, find_invitation
from app.db import session_factory
from app.errors import AppError
from app.main import app
from app.models import Chart, DashboardWidget, User
from tests.conftest import Api

CSV = "day,region,sales\n2025-01-01,North,10\n2025-01-02,South,20\n2025-02-01,North,30\n"
KPI = {"type": "kpi", "metrics": [{"agg": "sum", "column": "sales"}]}


def filled(api: Api) -> dict[str, str]:
    """One record of every kind."""
    dataset = api.upload(CSV)["id"]
    chart = api.post("/charts", {"name": "Total", "dataset_id": dataset, "spec": KPI}, 201)["id"]
    dashboard = api.post("/dashboards", {"name": "Board"}, 201)["id"]
    widget = {"chart_id": chart, "x": 0, "y": 0, "w": 3, "h": 2}
    api.put(f"/dashboards/{dashboard}", {"name": "Board", "widgets": [widget], "filters": {}})
    report = api.post("/reports", {"name": "Report", "dataset_id": dataset, "options": {"metric": "sales"}}, 201)["id"]
    api.post(f"/datasets/{dataset}/analyze", {"step": {"op": "summary"}})
    analysis = api.get("/analyses")[0]["id"]
    conversation = api.post("/assistant/ask", {"dataset_id": dataset, "question": "What are the total sales?"})["id"]
    invitation = api.post("/invitations", {"role": "viewer"}, 201)["id"]
    return {
        "dataset_id": dataset, "chart_id": chart, "dashboard_id": dashboard, "report_id": report,
        "analysis_id": analysis, "conversation_id": conversation, "invitation_id": invitation,
        "user_id": api.user["id"],
    }  # fmt: skip


BODIES = {
    ("PATCH", "/members/{user_id}"): {"role": "viewer"},
    ("PATCH", "/datasets/{dataset_id}"): {"name": "Stolen"},
    ("PUT", "/datasets/{dataset_id}/options"): {},
    ("POST", "/datasets/{dataset_id}/rows"): {},
    ("POST", "/datasets/{dataset_id}/analyze"): {"step": {"op": "summary"}},
    ("POST", "/datasets/{dataset_id}/analyze.csv"): {"step": {"op": "summary"}},
    ("POST", "/datasets/{dataset_id}/chart-data"): KPI,
    ("POST", "/datasets/{dataset_id}/chart-data.csv"): KPI,
    ("PUT", "/dashboards/{dashboard_id}"): {"name": "Stolen", "widgets": [], "filters": {}},
    ("POST", "/dashboards/{dashboard_id}/data"): {"filters": {}},
}


def routes() -> list[tuple[str, str]]:
    """Every endpoint with an id of a record, taken from the app itself, so that new ones are covered too."""
    base, found = "/api/workspaces/{workspace_id}", []
    for path, methods in app.openapi()["paths"].items():
        if path.startswith(base) and "{" in path[len(base) :]:
            found += [(method.upper(), path[len(base) :]) for method in methods]
    return sorted(found)


def test_records_of_another_workspace_look_like_missing_ones() -> None:
    victim, attacker = Api("Victim"), Api("Attacker")
    ids = filled(victim)
    before = {path: victim.get(path) for path in ("/datasets", "/charts", "/dashboards", "/reports", "/members")}
    checked = 0
    for method, path in routes():
        body = BODIES.get((method, path))
        if path == "/charts/{chart_id}" and method == "PUT":
            body = {"name": "Stolen", "dataset_id": ids["dataset_id"], "spec": KPI}
        query = {"column": "sales"} if path.endswith("/values") else None
        target = path.format(**ids)
        # The attacker's own workspace with the victim's record, and the victim's workspace.
        for workspace in (attacker.workspace, victim.workspace):
            url = f"/api/workspaces/{workspace}{target}"
            response = attacker.http.request(method, url, json=body, params=query)
            assert response.status_code == 404, (method, url, response.status_code, response.text[:200])
            checked += 1
    assert checked >= 50
    assert before == {path: victim.get(path) for path in before}


def test_lists_and_bodies_do_not_cross_workspaces() -> None:
    victim, attacker = Api("Victim"), Api("Attacker")
    ids = filled(victim)
    for path in ("/charts", "/dashboards", "/reports", "/analyses", "/assistant/conversations"):
        assert attacker.get(path) == []
        attacker.get(f"/api/workspaces/{victim.workspace}{path}", 404)
    assert attacker.get("/datasets")["total"] == 0
    dataset = ids["dataset_id"]
    attacker.post("/charts", {"name": "x", "dataset_id": dataset, "spec": KPI}, 404)
    attacker.post("/reports", {"name": "x", "dataset_id": dataset, "options": {}}, 404)
    attacker.post("/assistant/ask", {"dataset_id": dataset, "question": "What are the total sales?"}, 404)
    board = attacker.post("/dashboards", {"name": "Mine"}, 201)["id"]
    widget = {"chart_id": ids["chart_id"], "x": 0, "y": 0, "w": 3, "h": 2}
    attacker.put(f"/dashboards/{board}", {"name": "Mine", "widgets": [widget], "filters": {}}, 409)
    own = attacker.upload(CSV)["id"]
    attacker.post("/reports", {"name": "x", "dataset_id": own, "options": {"chart_ids": [ids["chart_id"]]}}, 404)


def test_the_database_refuses_links_between_workspaces() -> None:
    victim, attacker = Api(), Api()
    ids = filled(victim)
    board = attacker.post("/dashboards", {"name": "Mine"}, 201)["id"]
    with session_factory()() as db, pytest.raises(IntegrityError):
        db.execute(
            insert(DashboardWidget).values(
                workspace_id=uuid.UUID(attacker.workspace), dashboard_id=uuid.UUID(board),
                chart_id=uuid.UUID(ids["chart_id"]), x=0, y=0, w=1, h=1,
            )
        )  # fmt: skip
        db.commit()
    with session_factory()() as db, pytest.raises(IntegrityError):
        db.execute(
            insert(Chart).values(
                workspace_id=uuid.UUID(attacker.workspace), dataset_id=uuid.UUID(ids["dataset_id"]), name="x", spec={}
            )
        )
        db.commit()


def test_roles_limit_what_members_can_do() -> None:
    owner = Api()
    ids = filled(owner)
    viewer, analyst, admin = owner.invite("viewer"), owner.invite("analyst"), owner.invite("admin")
    board = {"name": "New"}
    # Viewers read and analyse, but change nothing.
    assert viewer.get("/datasets")["total"] == 1
    viewer.post(f"/datasets/{ids['dataset_id']}/analyze", {"step": {"op": "summary"}})
    viewer.post("/dashboards", board, 403)
    viewer.delete(f"/datasets/{ids['dataset_id']}", 403)
    viewer.upload(CSV, status=403)
    # Analysts work with data, but do not manage the workspace.
    analyst.post("/dashboards", board, 201)
    analyst.post("/invitations", {"role": "viewer"}, 403)
    analyst.put("/ai", {"provider": "openai", "model": "m", "api_key": "12345678"}, 403)
    analyst.get("/audit", 403)
    # Admins manage members, but not owners.
    admin.patch("", {"name": "Renamed"})
    admin.patch(f"/members/{viewer.user['id']}", {"role": "analyst"})
    admin.patch(f"/members/{viewer.user['id']}", {"role": "owner"}, 403)
    admin.patch(f"/members/{owner.user['id']}", {"role": "viewer"}, 403)
    admin.delete(f"/members/{owner.user['id']}", 403)
    admin.delete("", 403)
    owner.delete("")


def test_conversations_are_private_inside_a_workspace() -> None:
    owner = Api()
    ids = filled(owner)
    colleague = owner.invite("admin")
    colleague.get(f"/assistant/conversations/{ids['conversation_id']}", 404)
    colleague.post(
        "/assistant/ask",
        {"dataset_id": ids["dataset_id"], "question": "And now?", "conversation_id": ids["conversation_id"]},
        404,
    )
    assert "question" not in {a["kind"] for a in colleague.get("/analyses")}
    assert "question" not in {a["kind"] for a in colleague.get("/overview")["recent_analyses"]}
    assert "question" in {a["kind"] for a in owner.get("/overview")["recent_analyses"]}


def test_an_invitation_works_once() -> None:
    owner = Api()
    token = owner.post("/invitations", {"role": "analyst"}, 201)["token"]
    assert owner.post("/api/invitations/preview", {"token": token})["role"] == "analyst"
    guest = Api("Guest")
    guest.post("/api/invitations/accept", {"token": token})
    assert [w["role"] for w in guest.get("/api/session")["workspaces"]] == ["owner", "analyst"]
    Api("Late").post("/api/invitations/accept", {"token": token}, 410)
    revoked = owner.post("/invitations", {"role": "analyst"}, 201)
    owner.delete(f"/invitations/{revoked['id']}")
    guest.post("/api/invitations/accept", {"token": revoked["token"]}, 410)


def test_two_people_cannot_use_one_invitation_at_the_same_moment() -> None:
    token = Api().post("/invitations", {"role": "viewer"}, 201)["token"]
    people = [Api("First"), Api("Second")]
    with session_factory()() as one, session_factory()() as two:
        found = [find_invitation(db, token) for db in (one, two)]  # both checked before either is used
        accept_invitation(one, found[0], one.get_one(User, uuid.UUID(people[0].user["id"])))
        one.commit()
        with pytest.raises(AppError, match="not valid any more"):
            accept_invitation(two, found[1], two.get_one(User, uuid.UUID(people[1].user["id"])))


def test_the_number_of_items_is_limited(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from app.deps import Member

    owner = Api()
    owner.post("/dashboards", {"name": "One"}, 201)
    original = Member.check_room
    monkeypatch.setattr(Member, "check_room", lambda me, db, model, _limit, what: original(me, db, model, 1, what))
    assert "already has 1 dashboards" in owner.post("/dashboards", {"name": "Two"}, 409)["message"]
    Api().post("/dashboards", {"name": "Another workspace"}, 201)


def test_removed_members_lose_access_at_once() -> None:
    owner = Api()
    member = owner.invite("analyst")
    member.get("/datasets")
    owner.delete(f"/members/{member.user['id']}")
    member.get("/datasets", 404)


def test_a_workspace_keeps_an_owner() -> None:
    owner = Api()
    me = owner.user["id"]
    owner.patch(f"/members/{me}", {"role": "viewer"}, 409)
    owner.delete(f"/members/{me}", 409)
    second = owner.invite("admin")
    owner.patch(f"/members/{second.user['id']}", {"role": "owner"})
    owner.patch(f"/members/{me}", {"role": "viewer"})
    owner.post("/dashboards", {"name": "x"}, 403)


def test_the_audit_log_names_actions_without_data() -> None:
    owner = Api("Olha")
    filled(owner)
    events = owner.get("/audit")
    assert {"workspace.created", "dataset.uploaded", "dashboard.created", "report.created"} <= {
        e["action"] for e in events
    }
    assert {e["user"] for e in events} == {"Olha"}
