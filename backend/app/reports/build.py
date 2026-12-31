"""Builds a report as one JSON snapshot. The web page, the PDF and the CSV only display this snapshot."""

from typing import Any

from app.ai import assistant
from app.analytics import specs as s
from app.analytics.charts import chart_csv, run_chart
from app.analytics.engine import run_step
from app.analytics.table import ADDITIVE, Table
from app.api.schemas import ReportOptions
from app.db import now, session_factory
from app.deps import open_table
from app.errors import AiUnavailable, AppError, DataError
from app.models import AiSettings, Chart, Dataset, Report


def build_report(report: Report) -> dict[str, Any]:
    options = ReportOptions.model_validate(report.options)
    connection, ai_notice = None, None
    with session_factory()() as db:
        dataset = db.get(Dataset, report.dataset_id) if report.dataset_id else None
        if dataset is None or dataset.workspace_id != report.workspace_id:
            raise AppError("The dataset of this report was deleted.")
        table = open_table(dataset)
        charts = [
            (chart.name, s.ChartSpec.model_validate(chart.spec))
            for chart in (db.get(Chart, chart_id) for chart_id in options.chart_ids)
            if chart and chart.workspace_id == report.workspace_id and chart.dataset_id == dataset.id
        ]
        if options.include_ai:
            try:
                connection = assistant.connection_for(db.get(AiSettings, report.workspace_id))
                if connection is None:
                    ai_notice = "No AI provider is set up in this workspace, so the report has no AI explanation."
                elif not connection.share_results:
                    ai_notice = (
                        "The workspace does not share results with the AI provider, so there is no AI explanation."
                    )
                    connection = None
            except AiUnavailable as error:
                ai_notice = error.message
        about = {
            "name": dataset.name, "description": dataset.description, "is_demo": dataset.is_demo,
            "file": dataset.original_filename,
            "rows": table.rows, "columns": len(table.columns),
        }  # fmt: skip

    results, skipped = [], []
    for step in plan(table, options):
        try:
            results.append(run_step(table, step))
        except DataError as error:
            skipped.append(f"{step.op.replace('_', ' ').capitalize()} was left out: {error.message}")
    if not results:
        raise DataError(skipped[0] if skipped else "There is nothing to report.")

    observations = [r["observations"][0] for r in results if r["observations"]]
    summary: dict[str, Any] = {"text": " ".join(observations[:5]), "by_ai": False}
    ai: dict[str, Any] | None = None
    limitations = list(dict.fromkeys([*skipped, *(text for r in results for text in r["limitations"])]))
    if connection:
        ai = {
            "summary": "", "interpretations": [], "recommendations": [], "limitations": [], "results": results,
            "notice": None, "explained_by_ai": False, "removed_sentences": 0,
        }  # fmt: skip
        assistant.explain(connection, f"Write the texts of a business report about “{table.name}”.", ai)
        ai_notice = ai["notice"]
        if ai["explained_by_ai"]:
            if ai["summary"]:
                summary = {"text": ai["summary"], "by_ai": True}
            limitations += ai["limitations"]
        source = f"{assistant.NAMES[connection.provider]}, {connection.model}"
        ai = {"interpretations": ai["interpretations"], "recommendations": ai["recommendations"], "source": source}
    drawn = []
    for name, spec in charts:
        try:
            combined = spec.model_copy(update={"filters": [*spec.filters, *options.filters]})
            drawn.append({"name": name, "data": run_chart(table, combined)})
        except DataError as error:
            limitations.append(f"The chart “{name}” was left out: {error.message}")
    if ai_notice:
        limitations.append(ai_notice)
    return {
        "version": 1, "title": report.name, "created_at": now().isoformat(), "dataset": about,
        "filters": table.describe_filters(options.filters), "summary": summary, "highlights": observations,
        "results": results, "charts": drawn, "ai": ai,
        "columns": [
            {"name": c.name, "type": c.dtype, "missing": c.missing, "distinct": c.distinct} for c in table.columns
        ],
        "limitations": limitations,
    }  # fmt: skip


def plan(table: Table, options: ReportOptions) -> list[Any]:
    filters = options.filters
    steps: list[Any] = [s.Summary(op="summary", filters=filters)]
    metric = s.Metric(agg=options.aggregation, column=options.metric) if options.metric else s.Metric(agg="count")
    date, grain = options.date_column, options.grain
    if date:
        steps.append(
            s.ComparePeriods(op="compare_periods", date_column=date, metric=metric, grain=grain, filters=filters)
        )
        if options.include_trend:
            steps.append(s.Trend(op="trend", date_column=date, metric=metric, grain=grain, filters=filters))
    for name in options.group_by:
        if metric.agg in ADDITIVE:
            steps.append(s.Aggregate(op="aggregate", metrics=[metric], group_by=[name], limit=15, filters=filters))
        else:
            steps.append(s.CompareGroups(op="compare_groups", metric=metric, group_by=name, filters=filters))
    if options.include_anomalies and date:
        steps.append(s.Anomalies(op="anomalies", date_column=date, metric=metric, grain=grain, filters=filters))
    if options.include_forecast and date:
        steps.append(s.Forecast(op="forecast", date_column=date, metric=metric, grain=grain, filters=filters))
    if options.include_quality:
        steps.append(s.Quality(op="quality"))
    return steps


def report_rows(content: dict[str, Any]) -> list[list[Any]]:
    """The snapshot as a long table: section, item, column, value."""
    about = content["dataset"]
    rows: list[list[Any]] = [
        ["Report", "Title", "", content["title"]], ["Report", "Created", "", content["created_at"]],
        ["Dataset", "Name", "", about["name"]], ["Dataset", "Rows", "", about["rows"]],
        ["Dataset", "Columns", "", about["columns"]],
    ]  # fmt: skip
    if content["filters"]:
        rows.append(["Dataset", "Filters", "", content["filters"]])
    rows.append(
        ["Summary", "AI-generated" if content["summary"]["by_ai"] else "Calculated", "", content["summary"]["text"]]
    )
    for result in content["results"]:
        title = result["title"]
        rows += [[title, fact["label"], "", fact["value"]] for fact in result["facts"]]
        for table in (result["table"], result.get("extra_table")):
            if table:
                first, *others = table["columns"]
                for line in table["rows"]:
                    rows += [[title, line.get(first["key"]), c["label"], line.get(c["key"])] for c in others]
        if result["chart_data"] and not result["table"]:
            rows += _chart_rows(title, result["chart_data"])
    for chart in content["charts"]:
        rows += _chart_rows(chart["name"], chart["data"])
    if content["ai"]:
        for key in ("interpretations", "recommendations"):
            rows += [[f"AI {key}", number, "", text] for number, text in enumerate(content["ai"][key], start=1)]
    rows += [["Limitations", number, "", text] for number, text in enumerate(content["limitations"], start=1)]
    return rows


def _chart_rows(title: str, data: dict[str, Any]) -> list[list[Any]]:
    header, lines = chart_csv(data)
    return [
        [title, line[0], label, value]
        for line in lines
        for label, value in zip(header[1:] or header, line[1:] or line, strict=True)
    ]
