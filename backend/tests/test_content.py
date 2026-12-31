"""Charts, dashboards and reports: saved, filtered, exported, and always with the same numbers."""

import csv
import io
from typing import Any

import pypdf
import pytest

from tests.conftest import Api, run_jobs

CSV = """day,region,product,sales,units
2025-01-05,North,A,10.10,1
2025-01-06,South,A,20.20,2
2025-02-01,North,B,30.30,3
2025-02-02,South,B,0.40,4
2025-03-01,North,A,5.00,5
2025-03-31,,B,1.00,6
"""
SUM = {"agg": "sum", "column": "sales"}


def read_csv(response: Any) -> list[list[str]]:
    assert response.status_code == 200, response.text
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


def values(data: dict[str, Any], key: str = "s0") -> dict[str, Any]:
    return {row["label"]: row[key] for row in data["rows"]}


@pytest.fixture
def board(api: Api) -> dict[str, Any]:
    dataset = api.upload(CSV)["id"]

    def chart(name: str, **spec: Any) -> str:
        return api.post("/charts", {"name": name, "dataset_id": dataset, "spec": spec}, 201)["id"]

    charts = [
        chart("Per region", type="bar", x="region", metrics=[SUM]),
        chart("Per month", type="line", x="day", grain="month", metrics=[SUM]),
        chart("Total", type="kpi", metrics=[SUM]),
    ]
    dashboard = api.post("/dashboards", {"name": "Board", "description": "For the test"}, 201)["id"]
    widgets = [{"chart_id": c, "x": i * 4, "y": 0, "w": 4, "h": 3} for i, c in enumerate(charts)]
    saved = api.put(f"/dashboards/{dashboard}", {"name": "Board", "widgets": widgets, "filters": {}})
    return {"dataset": dataset, "charts": charts, "id": dashboard, "saved": saved}


def test_every_chart_type_calculates_and_exports(api: Api) -> None:
    dataset = api.upload(CSV)["id"]
    specs: list[dict[str, Any]] = [
        {"type": "bar", "x": "region", "metrics": [SUM]},
        {"type": "bar", "x": "day", "grain": "month", "series": "product", "metrics": [SUM]},
        {"type": "line", "x": "day", "grain": "month", "metrics": [SUM, {"agg": "mean", "column": "units"}]},
        {"type": "area", "x": "day", "grain": "month", "series": "region", "metrics": [SUM]},
        {"type": "pie", "x": "region", "metrics": [SUM]},
        {"type": "scatter", "x": "units", "y": "sales"},
        {"type": "histogram", "x": "sales", "bins": 4},
        {"type": "table", "columns": ["day", "sales"]},
        {"type": "table", "x": "region", "metrics": [SUM, {"agg": "count"}]},
        {"type": "kpi", "metrics": [SUM], "compare": {"date_column": "day", "grain": "month"}},
    ]
    for spec in specs:
        data = api.post(f"/datasets/{dataset}/chart-data", spec)
        assert data["rows_matched"] == 6
        assert data["rows"] or data["kpi"], spec
        exported = read_csv(api.call("POST", f"/datasets/{dataset}/chart-data.csv", json=spec))
        assert len(exported) >= 2, spec
        api.post("/charts", {"name": "x", "dataset_id": dataset, "spec": spec}, 201)
    assert len(api.get("/charts")) == len(specs)


def test_chart_values_and_their_export_are_the_same(api: Api) -> None:
    dataset = api.upload(CSV)["id"]
    spec = {"type": "bar", "x": "region", "metrics": [SUM]}
    data = api.post(f"/datasets/{dataset}/chart-data", spec)
    assert values(data) == {"North": 45.4, "South": 20.6, "(missing)": 1}
    rows = read_csv(api.call("POST", f"/datasets/{dataset}/chart-data.csv", json=spec))
    assert {r[0]: float(r[1]) for r in rows[1:]} == values(data)


@pytest.mark.parametrize(
    "spec",
    [
        {"type": "bar", "x": "region"},
        {"type": "bar", "x": "unknown", "metrics": [SUM]},
        {"type": "bar", "x": "region", "metrics": [{"agg": "sum", "column": "product"}]},
        {"type": "bar", "x": "region", "metrics": [{"agg": "sleep", "column": "sales"}]},
        {"type": "pie", "x": "region", "metrics": [{"agg": "mean", "column": "sales"}]},
        {"type": "scatter", "x": "region", "y": "sales"},
        {"type": "histogram", "x": "region"},
        {"type": "bar", "x": "region", "metrics": [SUM], "sql": "drop table users"},
        {"type": "bar", "x": "region", "metrics": [SUM], "limit": 10**9},
        {
            "type": "bar",
            "x": "region",
            "metrics": [SUM],
            "filters": [{"column": "day", "op": "gte", "values": ["soon"]}],
        },
    ],
)
def test_impossible_charts_are_refused(api: Api, spec: dict[str, Any]) -> None:
    dataset = api.upload(CSV)["id"]
    message = api.post(f"/datasets/{dataset}/chart-data", spec, 422)["message"]
    assert message
    api.post("/charts", {"name": "x", "dataset_id": dataset, "spec": spec}, 422)


def test_charts_are_edited_and_deleted(api: Api, board: dict[str, Any]) -> None:
    chart = board["charts"][0]
    changed = {"type": "pie", "x": "product", "metrics": [SUM]}
    api.put(f"/charts/{chart}", {"name": "Renamed", "dataset_id": board["dataset"], "spec": changed})
    found = api.get(f"/charts/{chart}")
    assert (found["name"], found["spec"]["type"], found["dataset_name"]) == ("Renamed", "pie", "data")
    assert {c["name"]: c["dashboards"] for c in api.get("/charts")} == {"Renamed": 1, "Per month": 1, "Total": 1}
    api.delete(f"/charts/{chart}")
    assert len(api.get(f"/dashboards/{board['id']}")["widgets"]) == 2


def test_dashboard_layout_is_saved(api: Api, board: dict[str, Any]) -> None:
    widgets = [
        {"chart_id": board["charts"][2], "x": 0, "y": 0, "w": 12, "h": 2},
        {"chart_id": board["charts"][0], "x": 2, "y": 2, "w": 5, "h": 6},
    ]
    body = {"name": "New name", "description": "New text", "widgets": widgets, "filters": {"date_from": "2025-02-01"}}
    api.put(f"/dashboards/{board['id']}", body)
    found = api.get(f"/dashboards/{board['id']}")
    assert [{k: w[k] for k in "xywh"} | {"chart_id": w["chart"]["id"]} for w in found["widgets"]] == widgets
    assert (found["name"], found["description"], found["filters"]["date_from"]) == (
        "New name",
        "New text",
        "2025-02-01",
    )
    api.put(f"/dashboards/{board['id']}", body | {"widgets": [widgets[0] | {"x": 6}]}, 422)

    copy = api.post(f"/dashboards/{board['id']}/duplicate", status=201)
    assert (copy["name"], len(copy["widgets"])) == ("New name (copy)", 2)
    api.delete(f"/dashboards/{board['id']}")
    assert [d["id"] for d in api.get("/dashboards")] == [copy["id"]]
    assert len(api.get("/charts")) == 3, "charts stay when a dashboard is deleted"


def test_dashboard_filters_apply_to_all_charts(api: Api, board: dict[str, Any]) -> None:
    def data(**filters: Any) -> list[dict[str, Any]]:
        found = api.post(f"/dashboards/{board['id']}/data", {"filters": filters})
        return [found[w["id"]]["data"] for w in board["saved"]["widgets"]]

    region, month, total = data()
    assert (total["kpi"]["value"], sum(values(region).values())) == (67, pytest.approx(67))
    region, month, total = data(date_from="2025-02-01", date_to="2025-02-28")
    assert (values(region), values(month), total["kpi"]["value"]) == (
        {"North": 30.3, "South": 0.4},
        {"Feb 2025": 30.7},
        30.7,
    )
    north = {board["dataset"]: [{"column": "region", "op": "eq", "values": ["North"]}]}
    region, month, total = data(datasets=north, date_to="2025-03-31")
    assert (values(region), total["kpi"]["value"]) == ({"North": 45.4}, 45.4)


def test_one_broken_chart_does_not_hide_the_others(api: Api, board: dict[str, Any]) -> None:
    api.put(f"/datasets/{board['dataset']}/options", {"columns": {"day": {"type": "text"}}})
    run_jobs()
    found = api.post(f"/dashboards/{board['id']}/data", {"filters": {"date_from": "2025-02-01"}})
    by_name = {w["chart"]["name"]: found[w["id"]] for w in board["saved"]["widgets"]}
    assert "date column" in by_name["Per region"]["data"]["notes"][0]
    assert by_name["Total"]["data"]["kpi"]["value"] == 67
    api.delete(f"/datasets/{board['dataset']}")
    assert api.get(f"/dashboards/{board['id']}")["widgets"] == []


def test_overview_counts(api: Api, board: dict[str, Any]) -> None:
    found = api.get("/overview")
    assert (found["datasets"], found["rows"], found["charts"], found["dashboards"], found["reports"]) == (1, 6, 3, 1, 0)
    assert found["recent_dashboards"][0]["widget_count"] == 3


# ---------------------------------------------------------------- reports


def make_report(api: Api, dataset: str, **options: Any) -> dict[str, Any]:
    body = {"name": "Q1 „Огляд“ <b>", "dataset_id": dataset, "options": options}
    report = api.post("/reports", body, 201)
    assert report["status"] == "queued"
    run_jobs()
    return api.get(f"/reports/{report['id']}")


def pdf_text(api: Api, report: dict[str, Any]) -> str:
    response = api.call("GET", f"/reports/{report['id']}/export.pdf")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-")
    pages = pypdf.PdfReader(io.BytesIO(response.content)).pages
    return " ".join(" ".join(page.extract_text() for page in pages).split())


def test_a_full_report_and_its_exports_agree(shop: Api) -> None:
    dataset = shop.sales["id"]  # type: ignore[attr-defined]
    names = {c["name"]: c["dtype"] for c in shop.sales["columns"]}  # type: ignore[attr-defined]
    assert {"Revenue", "Region", "Category"} <= set(names)
    date = next(name for name, kind in names.items() if kind == "date")
    chart = shop.post(
        "/charts",
        {
            "name": "Mix",
            "dataset_id": dataset,
            "spec": {"type": "pie", "x": "Category", "metrics": [{"agg": "sum", "column": "Revenue"}]},
        },
        201,
    )["id"]
    report = make_report(
        shop, dataset, metric="Revenue", date_column=date, group_by=["Region", "Category"], chart_ids=[chart],
        include_forecast=True,
    )  # fmt: skip
    assert report["status"] == "ready", report["error"]
    content = report["content"]
    ops = [r["op"] for r in content["results"]]
    assert ops == ["summary", "compare_periods", "trend", "aggregate", "aggregate", "anomalies", "forecast", "quality"]
    assert content["summary"]["text"]
    assert content["limitations"]

    text = pdf_text(shop, report)
    rows = read_csv(shop.call("GET", f"/reports/{report['id']}/export.csv"))
    regions = next(r for r in content["results"] if r["op"] == "aggregate")
    for line in regions["table"]["rows"]:
        assert line["g0"] in text
        assert f"{line['m0']:,.2f}".rstrip("0").rstrip(".") in text.replace(".00", "")
        assert [regions["title"], line["g0"], regions["table"]["columns"][1]["label"], str(line["m0"])] in rows
    assert "Q1 „Огляд“ <b>" in text
    mix = content["charts"][0]["data"]
    assert {(r[1], float(r[3])) for r in rows if r[0] == "Mix" and r[2] == mix["series"][0]["label"]} == {
        (r["label"], r["s0"]) for r in mix["rows"]
    }
    direct = shop.post(
        f"/datasets/{dataset}/analyze",
        {
            "step": {
                "op": "aggregate",
                "group_by": ["Region"],
                "limit": 15,
                "metrics": [{"agg": "sum", "column": "Revenue"}],
            }
        },
    )
    assert direct["table"] == regions["table"], "report and analysis page show the same numbers"


def test_report_filters_and_unsuitable_parts(api: Api) -> None:
    dataset = api.upload(CSV)["id"]
    report = make_report(
        api, dataset, metric="sales", date_column="day", include_forecast=True,
        filters=[{"column": "region", "op": "eq", "values": ["North"]}],
    )  # fmt: skip
    content = report["content"]
    assert "North" in content["filters"]
    assert any("Forecast was left out" in text for text in content["limitations"])
    assert "forecast" not in [r["op"] for r in content["results"]]
    assert "Forecast was left out" in pdf_text(api, report)


def test_a_report_is_a_snapshot(api: Api) -> None:
    dataset = api.upload(CSV)["id"]
    report = make_report(api, dataset, metric="sales", group_by=["region"])
    api.delete(f"/datasets/{dataset}")
    after = api.get(f"/reports/{report['id']}")
    assert (after["dataset_id"], after["content"]) == (None, report["content"])
    assert "45.40" in pdf_text(api, report) or "45.4" in pdf_text(api, report)
    api.delete(f"/reports/{report['id']}")
    assert api.get("/reports") == []


def test_reports_check_their_options(api: Api) -> None:
    dataset = api.upload(CSV)["id"]
    for options in ({"metric": "region"}, {"date_column": "sales"}, {"group_by": ["nope"]}, {"unknown": 1}):
        api.post("/reports", {"name": "x", "dataset_id": dataset, "options": options}, 422)
    waiting = api.post("/reports", {"name": "x", "dataset_id": dataset, "options": {}}, 201)
    assert api.call("GET", f"/reports/{waiting['id']}/export.pdf").status_code == 409


def test_hostile_text_in_a_pdf_is_only_text(api: Api) -> None:
    text = '<img src="file:///etc/passwd"/><a href="http://evil">x</a> & <unclosed'
    long = "x" * 294 + "&<&<&<&<&<"  # is cut in the PDF, but never inside an escaped character
    out = io.StringIO()
    csv.writer(out).writerows([["group", "n"], [text, 1], [text, 2], [long, 3], [long, 4]])
    report = make_report(api, api.upload(out.getvalue())["id"], metric="n", group_by=["group"])
    assert report["status"] == "ready"
    assert "<img src" in pdf_text(api, report)
    assert b"/URI" not in api.call("GET", f"/reports/{report['id']}/export.pdf").content
