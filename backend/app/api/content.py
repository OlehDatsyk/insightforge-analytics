"""Saved charts, dashboards, analyses and reports."""

import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app import security
from app.analytics.charts import run_chart
from app.analytics.specs import ChartSpec, Filter
from app.analytics.table import Table
from app.api import schemas as sc
from app.api.datasets import _wake
from app.audit import record
from app.db import now
from app.deps import Analyst, Db, Member, Viewer, analysis_slot, open_table
from app.errors import AppError, NotFound
from app.exports import attachment, csv_response
from app.jobs import queue
from app.models import AnalysisSession, Chart, Dashboard, DashboardWidget, Dataset, Report

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["content"])


# ---------------------------------------------------------------- charts


def _chart_out(chart: Chart, dataset_name: str, dashboards: int = 0) -> sc.ChartOut:
    return sc.ChartOut(
        id=chart.id, name=chart.name, dataset_id=chart.dataset_id, dataset_name=dataset_name,
        spec=ChartSpec.model_validate(chart.spec), updated_at=chart.updated_at, dashboards=dashboards,
    )  # fmt: skip


def _check_spec(me: Member, db: Session, body: sc.ChartIn) -> Dataset:
    """A chart is only saved if it can be calculated."""
    dataset = me.get(db, Dataset, body.dataset_id, "The dataset")
    table = open_table(dataset)
    db.rollback()
    with analysis_slot():
        run_chart(table, body.spec)
    return dataset


@router.get("/charts")
def list_charts(me: Viewer, db: Db) -> list[sc.ChartOut]:
    used = (
        select(DashboardWidget.chart_id, func.count(func.distinct(DashboardWidget.dashboard_id)).label("n"))
        .group_by(DashboardWidget.chart_id)
        .subquery()
    )
    rows = db.execute(
        select(Chart, Dataset.name, func.coalesce(used.c.n, 0))
        .join(Dataset, Dataset.id == Chart.dataset_id)
        .outerjoin(used, used.c.chart_id == Chart.id)
        .where(Chart.workspace_id == me.workspace_id)
        .order_by(Chart.updated_at.desc())
        .limit(500)
    )
    return [_chart_out(chart, name, count) for chart, name, count in rows]


@router.post("/charts", status_code=201)
def create_chart(body: sc.ChartIn, me: Analyst, db: Db) -> sc.ChartOut:
    me.check_room(db, Chart, 500, "charts")
    dataset = _check_spec(me, db, body)
    chart = Chart(
        workspace_id=me.workspace_id, dataset_id=body.dataset_id, created_by=me.user.id, name=body.name,
        spec=body.spec.model_dump(mode="json"),
    )  # fmt: skip
    db.add(chart)
    db.commit()
    return _chart_out(chart, dataset.name)


@router.get("/charts/{chart_id}")
def get_chart(chart_id: uuid.UUID, me: Viewer, db: Db) -> sc.ChartOut:
    chart = me.get(db, Chart, chart_id, "The chart")
    return _chart_out(chart, db.get_one(Dataset, chart.dataset_id).name)


@router.put("/charts/{chart_id}")
def update_chart(chart_id: uuid.UUID, body: sc.ChartIn, me: Analyst, db: Db) -> sc.ChartOut:
    me.get(db, Chart, chart_id, "The chart")
    dataset = _check_spec(me, db, body)
    chart = me.get(db, Chart, chart_id, "The chart")
    chart.name, chart.dataset_id, chart.spec = body.name, body.dataset_id, body.spec.model_dump(mode="json")
    db.commit()
    return _chart_out(chart, dataset.name)


@router.delete("/charts/{chart_id}")
def delete_chart(chart_id: uuid.UUID, me: Analyst, db: Db) -> sc.Ok:
    db.delete(me.get(db, Chart, chart_id, "The chart"))
    db.commit()
    return sc.Ok()


# ---------------------------------------------------------------- dashboards


def _dashboard_ref(dashboard: Dashboard, widgets: int) -> sc.DashboardRef:
    return sc.DashboardRef(
        id=dashboard.id, name=dashboard.name, description=dashboard.description, updated_at=dashboard.updated_at,
        widget_count=widgets,
    )  # fmt: skip


def _widgets(db: Session, dashboard: Dashboard) -> list[tuple[DashboardWidget, Chart, str]]:
    rows = db.execute(
        select(DashboardWidget, Chart, Dataset.name)
        .join(Chart, Chart.id == DashboardWidget.chart_id)
        .join(Dataset, Dataset.id == Chart.dataset_id)
        .where(DashboardWidget.dashboard_id == dashboard.id, DashboardWidget.workspace_id == dashboard.workspace_id)
        .order_by(DashboardWidget.y, DashboardWidget.x)
    )
    return [(widget, chart, name) for widget, chart, name in rows]


def _dashboard_out(db: Session, dashboard: Dashboard) -> sc.DashboardOut:
    widgets = _widgets(db, dashboard)
    return sc.DashboardOut(
        **_dashboard_ref(dashboard, len(widgets)).model_dump(),
        filters=sc.DashboardFilters.model_validate(dashboard.filters),
        widgets=[
            sc.WidgetOut(id=w.id, chart=_chart_out(chart, name), x=w.x, y=w.y, w=w.w, h=w.h)
            for w, chart, name in widgets
        ],
    )


@router.get("/dashboards")
def list_dashboards(me: Viewer, db: Db) -> list[sc.DashboardRef]:
    rows = db.execute(
        select(Dashboard, func.count(DashboardWidget.id))
        .outerjoin(DashboardWidget, DashboardWidget.dashboard_id == Dashboard.id)
        .where(Dashboard.workspace_id == me.workspace_id)
        .group_by(Dashboard.id)
        .order_by(Dashboard.updated_at.desc())
        .limit(500)
    )
    return [_dashboard_ref(dashboard, count) for dashboard, count in rows]


@router.post("/dashboards", status_code=201)
def create_dashboard(body: sc.DashboardIn, me: Analyst, db: Db) -> sc.DashboardOut:
    me.check_room(db, Dashboard, 200, "dashboards")
    dashboard = Dashboard(
        workspace_id=me.workspace_id, created_by=me.user.id, name=body.name, description=body.description, filters={}
    )
    db.add(dashboard)
    db.flush()
    record(db, "dashboard.created", me.workspace_id, me.user.id, body.name)
    db.commit()
    return _dashboard_out(db, dashboard)


@router.get("/dashboards/{dashboard_id}")
def get_dashboard(dashboard_id: uuid.UUID, me: Viewer, db: Db) -> sc.DashboardOut:
    return _dashboard_out(db, me.get(db, Dashboard, dashboard_id, "The dashboard"))


@router.put("/dashboards/{dashboard_id}")
def save_dashboard(dashboard_id: uuid.UUID, body: sc.DashboardSave, me: Analyst, db: Db) -> sc.DashboardOut:
    dashboard = me.get(db, Dashboard, dashboard_id, "The dashboard")
    wanted = {w.chart_id for w in body.widgets}
    owned = set(db.scalars(select(Chart.id).where(Chart.workspace_id == me.workspace_id, Chart.id.in_(wanted))))
    if wanted - owned:
        raise AppError("One of the charts was deleted in the meantime. Reload the page.", 409)
    if any(w.x + w.w > 12 for w in body.widgets):
        raise AppError("A chart does not fit into the 12 columns of the dashboard.", 422)
    _check_dashboard_filters(me, db, body.filters)
    dashboard.name, dashboard.description = body.name, body.description
    dashboard.filters, dashboard.updated_at = body.filters.model_dump(mode="json"), now()
    db.execute(delete(DashboardWidget).where(DashboardWidget.dashboard_id == dashboard.id))
    db.add_all(
        DashboardWidget(workspace_id=me.workspace_id, dashboard_id=dashboard.id, **w.model_dump()) for w in body.widgets
    )
    db.commit()
    db.expire(dashboard)
    return _dashboard_out(db, dashboard)


def _check_dashboard_filters(me: Member, db: Session, filters: sc.DashboardFilters) -> None:
    if filters.date_from and filters.date_to and filters.date_from > filters.date_to:
        raise AppError("The date range starts after it ends.", 422)
    for dataset_id, items in filters.datasets.items():
        table = open_table(me.get(db, Dataset, dataset_id, "The dataset"))
        table.filtered(items)


@router.post("/dashboards/{dashboard_id}/duplicate", status_code=201)
def duplicate_dashboard(dashboard_id: uuid.UUID, me: Analyst, db: Db) -> sc.DashboardOut:
    source = me.get(db, Dashboard, dashboard_id, "The dashboard")
    me.check_room(db, Dashboard, 200, "dashboards")
    copy = Dashboard(
        workspace_id=me.workspace_id, created_by=me.user.id, name=f"{source.name[:190]} (copy)",
        description=source.description, filters=source.filters,
    )  # fmt: skip
    db.add(copy)
    db.flush()
    db.add_all(
        DashboardWidget(
            workspace_id=me.workspace_id, dashboard_id=copy.id, chart_id=w.chart_id, x=w.x, y=w.y, w=w.w, h=w.h
        )
        for w, _chart, _name in _widgets(db, source)
    )
    record(db, "dashboard.created", me.workspace_id, me.user.id, copy.name)
    db.commit()
    return _dashboard_out(db, copy)


@router.delete("/dashboards/{dashboard_id}")
def delete_dashboard(dashboard_id: uuid.UUID, me: Analyst, db: Db) -> sc.Ok:
    dashboard = me.get(db, Dashboard, dashboard_id, "The dashboard")
    record(db, "dashboard.deleted", me.workspace_id, me.user.id, dashboard.name)
    db.delete(dashboard)
    db.commit()
    return sc.Ok()


def with_dashboard_filters(
    spec: ChartSpec, table: Table, filters: sc.DashboardFilters, dataset_id: uuid.UUID
) -> tuple[ChartSpec, list[str]]:
    """Adds the filters of the dashboard to those of the chart."""
    extra, notes = list(filters.datasets.get(dataset_id, [])), []
    if filters.date_from or filters.date_to:
        # The date the chart itself uses comes first, otherwise the first date column of the dataset.
        names = [spec.compare.date_column if spec.compare else None, spec.x, *(c.name for c in table.dates)]
        dates = {c.name for c in table.dates}
        column = next((name for name in names if name in dates), None)
        if column is None:
            notes.append("The date filter is not applied: the dataset has no date column.")
        else:
            if filters.date_from:
                extra.append(Filter(column=column, op="gte", values=[filters.date_from.isoformat()]))
            if filters.date_to:
                extra.append(Filter(column=column, op="lte", values=[filters.date_to.isoformat()]))
    return spec.model_copy(update={"filters": [*spec.filters, *extra]}), notes


@router.post("/dashboards/{dashboard_id}/data")
def dashboard_data(
    dashboard_id: uuid.UUID, body: sc.DashboardDataIn, me: Viewer, db: Db
) -> dict[uuid.UUID, sc.WidgetData]:
    """Calculates all charts with the same filters. One broken chart does not hide the others."""
    security.check_rate("analysis", str(me.user.id), 600, 300)
    dashboard = me.get(db, Dashboard, dashboard_id, "The dashboard")
    tables: dict[uuid.UUID, Table | AppError] = {}
    work = []
    for widget, chart, _name in _widgets(db, dashboard):
        if chart.dataset_id not in tables:
            try:
                tables[chart.dataset_id] = open_table(me.get(db, Dataset, chart.dataset_id, "The dataset"))
            except AppError as error:
                tables[chart.dataset_id] = error
        work.append((widget.id, chart.dataset_id, ChartSpec.model_validate(chart.spec)))
    db.rollback()
    results = {}
    with analysis_slot():
        for widget_id, dataset_id, spec in work:
            table = tables[dataset_id]
            try:
                if isinstance(table, AppError):
                    raise table
                combined, notes = with_dashboard_filters(spec, table, body.filters, dataset_id)
                data = run_chart(table, combined)
                data["notes"] = [*notes, *data["notes"]]
                results[widget_id] = sc.WidgetData(data=data, spec=combined)
            except AppError as error:
                results[widget_id] = sc.WidgetData(error=error.message)
    return results


# ---------------------------------------------------------------- recent analyses


def visible_analyses(me: Member) -> Any:
    """Analyses are shared in the workspace. Questions to the assistant are only listed for their author."""
    return (AnalysisSession.workspace_id == me.workspace_id) & (
        (AnalysisSession.kind != "question") | (AnalysisSession.user_id == me.user.id)
    )


@router.get("/analyses")
def list_analyses(me: Viewer, db: Db) -> list[sc.AnalysisOut]:
    rows = db.scalars(
        select(AnalysisSession).where(visible_analyses(me)).order_by(AnalysisSession.created_at.desc()).limit(50)
    )
    return [sc.AnalysisOut.model_validate(row) for row in rows]


@router.get("/analyses/{analysis_id}")
def get_analysis(analysis_id: uuid.UUID, me: Viewer, db: Db) -> sc.AnalysisOut:
    found = db.scalar(select(AnalysisSession).where(visible_analyses(me), AnalysisSession.id == analysis_id))
    if found is None:
        raise NotFound("The analysis")
    return sc.AnalysisOut.model_validate(found)


# ---------------------------------------------------------------- reports


@router.get("/reports")
def list_reports(me: Viewer, db: Db) -> list[sc.ReportRef]:
    rows = db.scalars(
        select(Report).where(Report.workspace_id == me.workspace_id).order_by(Report.created_at.desc()).limit(200)
    )
    return [sc.ReportRef.model_validate(row) for row in rows]


@router.post("/reports", status_code=201)
def create_report(body: sc.ReportIn, request: Request, me: Analyst, db: Db) -> sc.ReportRef:
    security.check_rate("report", str(me.user.id), 60, 3600)
    me.check_room(db, Report, 200, "reports")
    table = open_table(me.get(db, Dataset, body.dataset_id, "The dataset"))
    options = body.options
    if options.metric:
        table.col(options.metric, need="number")
    if options.date_column:
        table.col(options.date_column, need="date")
    for name in options.group_by:
        table.col(name)
    table.filtered(options.filters)
    for chart_id in options.chart_ids:
        if me.get(db, Chart, chart_id, "The chart").dataset_id != body.dataset_id:
            raise AppError("A report can only contain charts of its own dataset.", 422)
    report = Report(
        workspace_id=me.workspace_id, dataset_id=body.dataset_id, created_by=me.user.id, name=body.name,
        options=options.model_dump(mode="json"),
    )  # fmt: skip
    db.add(report)
    db.flush()
    queue.enqueue(db, me.workspace_id, "report", report.id)
    record(db, "report.created", me.workspace_id, me.user.id, body.name)
    db.commit()
    _wake(request)
    return sc.ReportRef.model_validate(report)


@router.get("/reports/{report_id}")
def get_report(report_id: uuid.UUID, me: Viewer, db: Db) -> sc.ReportOut:
    return sc.ReportOut.model_validate(me.get(db, Report, report_id, "The report"))


@router.delete("/reports/{report_id}")
def delete_report(report_id: uuid.UUID, me: Analyst, db: Db) -> sc.Ok:
    report = me.get(db, Report, report_id, "The report")
    record(db, "report.deleted", me.workspace_id, me.user.id, report.name)
    db.delete(report)
    db.commit()
    return sc.Ok()


def _content(me: Member, db: Session, report_id: uuid.UUID) -> tuple[str, dict[str, Any]]:
    report = me.get(db, Report, report_id, "The report")
    if report.status != "ready" or report.content is None:
        raise AppError("The report is not finished yet.", 409)
    db.rollback()
    return report.name, report.content


@router.get("/reports/{report_id}/export.pdf")
async def report_pdf(report_id: uuid.UUID, me: Viewer, db: Db) -> Response:
    from app.reports.pdf import render_pdf

    name, content = await run_in_threadpool(_content, me, db, report_id)
    data = await run_in_threadpool(render_pdf, content)
    return Response(data, media_type="application/pdf", headers=attachment(name, "pdf"))


@router.get("/reports/{report_id}/export.csv")
def report_csv(report_id: uuid.UUID, me: Viewer, db: Db) -> StreamingResponse:
    from app.reports.build import report_rows

    name, content = _content(me, db, report_id)
    return csv_response(name, ["Section", "Item", "Column", "Value"], report_rows(content))
