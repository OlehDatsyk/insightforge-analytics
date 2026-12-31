"""Walks through the main functions of a running server and checks the numbers.

    python scripts/smoke_test.py http://localhost:8000
    python scripts/smoke_test.py https://your-app.onrender.com --keep-file account.json   (see below)

It creates a test account with example data and deletes both at the end. To check that data survives a
restart, run it with --keep-file, restart the server, and run it again with the same file.
Needs only Python. No AI provider is contacted.
"""

import argparse
import http.cookiejar
import json
import secrets
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SAMPLES = Path(__file__).resolve().parent.parent / "sample-data"
REVENUE = 495368.70  # of demo-retail-sales.csv, calculated independently with pandas in the tests


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))
        self.csrf = ""

    def send(self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> Any:
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data, method=method)  # noqa: S310 - address given by the user
        request.add_header("User-Agent", "insightforge-smoke-test")
        request.add_header("X-CSRF-Token", self.csrf)
        if data is not None and not isinstance(body, bytes):
            request.add_header("Content-Type", "application/json")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with self.opener.open(request, timeout=120) as response:
                content = response.read()
                return json.loads(content) if "json" in response.headers.get("Content-Type", "") else content
        except urllib.error.HTTPError as error:
            raise SystemExit(f"FAILED {method} {path}: {error.code} {error.read()[:300]!r}") from None


started = time.monotonic()


def ok(text: str) -> None:
    print(f"[{time.monotonic() - started:6.1f} s] {text}", flush=True)


def check(value: Any, expected: Any, what: str) -> None:
    if value != expected:
        raise SystemExit(f"FAILED {what}: expected {expected!r}, got {value!r}")


def wait(client: Client, path: str) -> dict[str, Any]:
    for _ in range(300):
        item: dict[str, Any] = client.send("GET", path)
        if item["status"] == "ready":
            return item
        if item["status"] == "failed":
            raise SystemExit(f"FAILED {path}: {item['error']}")
        time.sleep(1)
    raise SystemExit(f"FAILED {path}: not finished in time")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("address")
    parser.add_argument("--keep-file", type=Path, help="keep the test account and remember it in this file")
    options = parser.parse_args()
    client = Client(options.address)
    health = client.send("GET", "/api/health")
    check(health["status"], "ok", "health")
    ok(f"server answers, version {health['version']}, database reachable, worker running: {health['worker']}")

    if options.keep_file and options.keep_file.exists():
        saved = json.loads(options.keep_file.read_text())
        second_visit(client, saved)
        options.keep_file.unlink()
        return 0

    login = {"email": f"smoke-{secrets.token_hex(6)}@example.com", "password": secrets.token_urlsafe(16)}
    session = client.send("POST", "/api/auth/register", {"name": "Smoke test"} | login)
    client.csrf = session["csrf_token"]
    base = f"/api/workspaces/{session['workspaces'][0]['id']}"
    ok("account created")

    ids = {}
    for name in ("demo-retail-sales.csv", "demo-retail-sales-2025.xlsx"):
        made = client.send("POST", f"{base}/datasets/upload", (SAMPLES / name).read_bytes(), {"X-File-Name": name})
        dataset = wait(client, f"{base}/datasets/{made['id']}")
        ids[name] = dataset["id"]
        ok(f"{name}: {dataset['row_count']:,} rows, {len(dataset['columns'])} columns")
    dataset_id = ids["demo-retail-sales.csv"]
    rows = client.send("POST", f"{base}/datasets/{dataset_id}/rows", {"page_size": 5})
    check((rows["total"], len(rows["rows"])), (5416, 5), "preview")
    ok("preview shows rows")

    metric = {"agg": "sum", "column": "Revenue"}
    step = {"op": "compare_groups", "group_by": "Region", "metric": metric}
    result = client.send("POST", f"{base}/datasets/{dataset_id}/analyze", {"step": step})
    check("161,072.09" in " ".join(result["observations"]), True, "revenue of the best region")
    kpi = {"type": "kpi", "metrics": [metric]}
    total = client.send("POST", f"{base}/datasets/{dataset_id}/chart-data", kpi)
    check(str(REVENUE).rstrip("0") in json.dumps(total), True, "total revenue")
    ok("calculations match the independently calculated values")

    spec = {"type": "bar", "x": "Region", "metrics": [metric]}
    chart = client.send("POST", f"{base}/charts", {"name": "By region", "dataset_id": dataset_id, "spec": spec})
    board = client.send("POST", f"{base}/dashboards", {"name": "Smoke test"})
    widget = {"chart_id": chart["id"], "x": 0, "y": 0, "w": 6, "h": 6}
    client.send("PUT", f"{base}/dashboards/{board['id']}", {"name": "Smoke test", "widgets": [widget], "filters": {}})
    data = client.send("POST", f"{base}/dashboards/{board['id']}/data", {"filters": {}})
    check([w["error"] for w in data.values()], [None], "dashboard")
    ok("chart and dashboard are saved and calculated")

    question = {"dataset_id": dataset_id, "question": "Which region has the highest revenue?", "use_ai": False}
    answer = client.send("POST", f"{base}/assistant/ask", question)
    check("West" in json.dumps(answer["messages"][-1]), True, "answer of the built-in analyst")
    ok("the assistant answers")

    report = client.send(
        "POST", f"{base}/reports",
        {"name": "Smoke test", "dataset_id": dataset_id, "options": {"metric": "Revenue", "group_by": ["Region"]}},
    )  # fmt: skip
    wait(client, f"{base}/reports/{report['id']}")
    pdf = client.send("GET", f"{base}/reports/{report['id']}/export.pdf")
    check(pdf[:5], b"%PDF-", "PDF export")
    ok(f"report created, PDF of {len(pdf) // 1024} kB")

    if options.keep_file:
        saved = login | {"base": base, "dataset": dataset_id, "report": report["id"], "dashboard": board["id"]}
        options.keep_file.write_text(json.dumps(saved))
        ok(f"kept the test account in {options.keep_file}. Restart the server and run this again.")
    else:
        client.send("POST", "/api/account/delete", {"password": login["password"]})
        ok("test account and its data deleted")
    print("PASSED")
    return 0


def second_visit(client: Client, saved: dict[str, str]) -> None:
    session = client.send("POST", "/api/auth/login", {"email": saved["email"], "password": saved["password"]})
    client.csrf = session["csrf_token"]
    base = saved["base"]
    rows = client.send("POST", f"{base}/datasets/{saved['dataset']}/rows", {"page_size": 5})
    check(rows["total"], 5416, "rows after the restart")
    data = client.send("POST", f"{base}/dashboards/{saved['dashboard']}/data", {"filters": {}})
    check([w["error"] for w in data.values()], [None], "dashboard after the restart")
    check(client.send("GET", f"{base}/reports/{saved['report']}/export.pdf")[:5], b"%PDF-", "report after the restart")
    check(len(client.send("GET", f"{base}/datasets/{saved['dataset']}/file")) > 100_000, True, "original file")
    ok("account, dataset, dashboard, report and original file are still there")
    client.send("POST", "/api/account/delete", {"password": saved["password"]})
    ok("test account and its data deleted")
    print("PASSED")


if __name__ == "__main__":
    sys.exit(main())
