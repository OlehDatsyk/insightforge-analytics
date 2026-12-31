"""Turns a chart definition into plotted values. Screens, PDF reports and CSV files all use this result."""

from typing import Any

import polars as pl

from app.analytics.series import load_series
from app.analytics.specs import ChartSpec, Metric
from app.analytics.table import (
    ADDITIVE,
    Column,
    Table,
    bucket,
    category_label,
    collect,
    next_period,
    period_label,
)
from app.datasets.profile import clean, histogram
from app.errors import DataError

MAX_SERIES = 8
MAX_SLICES = 6
MAX_POINTS = 2_000
MAX_PERIODS = 1_500
OTHER = "Other"


def run_chart(table: Table, spec: ChartSpec) -> dict[str, Any]:
    frame = table.filtered(spec.filters)
    matched = int(collect(frame.select(pl.len())).item())
    runner = {
        "scatter": _scatter, "histogram": _histogram, "kpi": _kpi, "table": _table, "pie": _pie,
    }.get(spec.type, _grouped)  # fmt: skip
    result: dict[str, Any] = {
        "type": spec.type, "x": None, "series": [], "rows": [], "columns": [], "notes": [], "kpi": None,
    }  # fmt: skip
    if matched:
        result |= runner(table, spec, frame)
    else:
        result["notes"] = ["No rows match the filters." if spec.filters else "The dataset has no rows."]
    result["rows_total"], result["rows_matched"] = table.rows, matched
    result["filters"] = table.describe_filters(spec.filters)
    # Only parts of a total may be put on top of each other: never averages or different metrics.
    result["stacked"] = bool(spec.stacked and spec.series and spec.metrics and spec.metrics[0].agg in ADDITIVE)
    return result


def _missing_note(column: Column, count: int) -> list[str]:
    return [f"{count:,} rows without a value in “{column.name}” are not shown."] if count else []


def _count_missing(frame: pl.LazyFrame, column: Column) -> int:
    return int(collect(frame.select(pl.col(column.key).null_count())).item())


def _grouped(table: Table, spec: ChartSpec, frame: pl.LazyFrame) -> dict[str, Any]:
    x = table.col(spec.x or "")
    exprs = [table.metric_expr(m).alias(f"m{i}") for i, m in enumerate(spec.metrics)]
    notes: list[str] = []
    timed = x.is_date
    grain = spec.grain or "month"
    if timed:
        notes += _missing_note(x, _count_missing(frame, x))
        frame = frame.filter(pl.col(x.key).is_not_null())
    key = (bucket(x, grain) if timed else pl.col(x.key)).alias("x")

    if spec.series:
        series_column = table.col(spec.series)
        if series_column.name == x.name:
            raise DataError("Choose different columns for the axis and for the groups.")
        metric = spec.metrics[0]
        names, frame, folded = _top_series(table, frame, series_column, metric)
        notes += folded
        data = collect(frame.group_by(key, pl.col("series")).agg(exprs))
        cells: dict[Any, dict[str, Any]] = {}
        for value, name, raw in data.iter_rows():
            cells.setdefault(value, {})[f"s{names.index(name)}"] = table.metric_value(metric, raw)
        # One more pass for the order: the total of a category is not always the sum of its groups.
        totals = {v: table.metric_value(metric, raw) for v, raw in collect(frame.group_by(key).agg(exprs)).iter_rows()}
        series = [{"key": f"s{i}", "label": n, "kind": table.metric_kind(metric)} for i, n in enumerate(names)]
        value_label = table.metric_label(metric)
    else:
        data = collect(frame.group_by(key).agg(exprs))
        cells = {
            row[0]: {f"s{i}": table.metric_value(m, row[i + 1]) for i, m in enumerate(spec.metrics)}
            for row in data.iter_rows()
        }
        totals = {value: row["s0"] for value, row in cells.items()}
        series = [
            {"key": f"s{i}", "label": table.metric_label(m), "kind": table.metric_kind(m)}
            for i, m in enumerate(spec.metrics)
        ]
        value_label = table.metric_label(spec.metrics[0]) if len(spec.metrics) == 1 else "Value"
    for item in series:
        if item["kind"] == "date":
            raise DataError("Dates cannot be drawn as chart values. Use a table or a KPI card.")

    additive = [m.agg in ADDITIVE for m in (spec.metrics if not spec.series else spec.metrics * len(series))]
    if timed:
        order, gap_notes = _all_periods(sorted(cells), grain)
        notes += gap_notes
        if spec.sort == "x_desc":
            order.reverse()
    else:
        order, limit_notes = _ordered(cells, totals, x, spec)
        notes += limit_notes
    rows = []
    for value in order:
        row = cells.get(value, {})
        label = period_label(value, grain) if timed else category_label(value)
        filled = {s["key"]: row.get(s["key"], 0 if additive[i] else None) for i, s in enumerate(series)}
        rows.append({"x": clean(value) if value is not None else None, "label": label} | filled)
    return {
        "x": {"label": x.name, "kind": "date" if timed else "category", "grain": grain if timed else None},
        "series": series, "rows": rows, "notes": notes, "value_label": value_label,
    }  # fmt: skip


def _top_series(
    table: Table, frame: pl.LazyFrame, column: Column, metric: Metric
) -> tuple[list[str], pl.LazyFrame, list[str]]:
    """Keeps the biggest groups. The rest becomes "Other", but only where values can be added up."""
    ranked = collect(
        frame.group_by(pl.col(column.key).alias("v"))
        .agg(table.metric_expr(metric).alias("m"), pl.len().alias("n"))
        .sort(["m" if metric.agg in ADDITIVE else "n", "v"], descending=[True, False], nulls_last=True)
    )["v"].to_list()
    fold = len(ranked) > MAX_SERIES
    additive = metric.agg in ADDITIVE
    kept = ranked[: MAX_SERIES - 1 if additive else MAX_SERIES] if fold else ranked
    labels = [category_label(v) for v in kept]
    if None in kept:
        labels[kept.index(None)] = category_label(None)
    notes = []
    mapping = pl.DataFrame({"v": pl.Series(kept, dtype=_dtype(table, column)), "series": labels}).lazy()
    joined = frame.join(mapping, left_on=column.key, right_on="v", how="left", nulls_equal=True)
    if fold and additive:
        other = OTHER if OTHER not in labels else f"{OTHER} (combined)"
        joined = joined.with_columns(pl.col("series").fill_null(other))
        labels.append(other)
        notes.append(f"“{other}” adds up {len(ranked) - len(kept):,} smaller groups of “{column.name}”.")
    elif fold:
        joined = joined.filter(pl.col("series").is_not_null())
        notes.append(f"Only the {MAX_SERIES} groups of “{column.name}” with the most rows are shown.")
    return labels, joined, notes


def _dtype(table: Table, column: Column) -> pl.DataType:
    return table.scan().collect_schema()[column.key]


def _all_periods(present: list[Any], grain: str) -> tuple[list[Any], list[str]]:
    """Adds periods without rows, so that a gap in time is visible as a gap."""
    if not present:
        return [], []
    days, current, have = [], present[0], set(present)
    while current <= present[-1]:
        days.append(current)
        current = next_period(current, grain)
        if len(days) > MAX_PERIODS:
            raise DataError(f"There are more than {MAX_PERIODS:,} periods. Choose a longer period than “{grain}”.")
    empty = len(days) - len(have)
    return days, [f"{empty:,} periods have no rows."] if empty else []


def _ordered(cells: dict[Any, Any], totals: dict[Any, Any], x: Column, spec: ChartSpec) -> tuple[list[Any], list[str]]:
    sort = spec.sort or ("x_asc" if x.numeric or spec.type in ("line", "area") else "value_desc")
    present = [v for v in cells if v is not None]
    if sort.startswith("x"):
        order = sorted(present, reverse=sort == "x_desc")
    else:
        worst = float("-inf") if sort == "value_desc" else float("inf")
        order = sorted(present, key=str)
        order.sort(key=lambda v: worst if totals.get(v) is None else totals[v], reverse=sort == "value_desc")
    if None in cells:
        order.append(None)
    limit = spec.limit or (25 if spec.type == "bar" else 200)
    if len(order) <= limit:
        return order, []
    return order[:limit], [f"Showing {limit:,} of {len(order):,} values of “{x.name}”."]


def _pie(table: Table, spec: ChartSpec, frame: pl.LazyFrame) -> dict[str, Any]:
    full = spec.model_copy(update={"sort": "value_desc", "limit": 1000, "type": "bar"})
    result = _grouped(table, full, frame)
    rows = [r for r in result["rows"] if r["s0"]]
    if any(r["s0"] < 0 for r in rows):
        raise DataError("A pie chart cannot show negative values. Use a bar chart.")
    rows.sort(key=lambda r: -r["s0"])
    # The whole is calculated again from the rows, not from the slices.
    whole = collect(frame.select(table.metric_expr(spec.metrics[0])))
    total = table.metric_value(spec.metrics[0], whole.item()) or 0
    limit = min(spec.limit or MAX_SLICES, MAX_SLICES)
    if len(rows) > limit:
        kept = rows[: limit - 1]
        rest = clean(total - sum(r["s0"] for r in kept))
        result["notes"] = [f"“{OTHER}” adds up {len(rows) - len(kept):,} smaller values."]
        rows = [*kept, {"x": None, "label": OTHER, "s0": rest}]
    for row in rows:
        row["share"] = clean(row["s0"] / total * 100) if total else None
    result["rows"] = rows
    result["total"] = total
    return result


def _scatter(table: Table, spec: ChartSpec, frame: pl.LazyFrame) -> dict[str, Any]:
    x, y = table.col(spec.x or "", need="number"), table.col(spec.y or "", need="number")
    notes: list[str] = []
    group = table.col(spec.series) if spec.series else None
    names = [y.name]
    if group:
        names, frame, notes = _top_series(table, frame, group, Metric(agg="count"))
        # More than three colours cannot be told apart reliably in a cloud of points.
        if len(names) > 3:
            names = names[:3]
            frame = frame.filter(pl.col("series").is_in(names))
            notes = [f"Only the 3 most frequent groups of “{group.name}” are shown."]
    selected = [pl.col(x.key).alias("x"), pl.col(y.key).alias("y")]
    selected.append(pl.col("series") if group else pl.lit(names[0]).alias("series"))
    points = collect(frame.select(selected))
    complete = points.drop_nulls(["x", "y"])
    if dropped := points.height - complete.height:
        notes.append(f"{dropped:,} rows without a value on one of the axes are not shown.")
    if complete.height > MAX_POINTS:
        notes.append(f"A random sample of {MAX_POINTS:,} of {complete.height:,} points is shown.")
        complete = complete.sample(MAX_POINTS, seed=7)
    return {
        "x": {"label": x.name, "kind": "number", "grain": None},
        "value_label": y.name,
        "series": [{"key": f"s{i}", "label": n, "kind": "number"} for i, n in enumerate(names)],
        "rows": [
            {"x": clean(px), "y": clean(py), "series": f"s{names.index(name)}"} for px, py, name in complete.iter_rows()
        ],
        "notes": notes,
    }


def _histogram(table: Table, spec: ChartSpec, frame: pl.LazyFrame) -> dict[str, Any]:
    x = table.col(spec.x or "", need="number")
    values = collect(frame.select(x.key)).to_series()
    bins = histogram(values, spec.bins)
    return {
        "x": {"label": x.name, "kind": "bin", "grain": None},
        "value_label": "Number of rows",
        "series": [{"key": "s0", "label": "Number of rows", "kind": "integer"}],
        "rows": [{"x": b["from"], "label": _bin_label(b, x), "to": b["to"], "s0": b["count"]} for b in bins],
        "notes": _missing_note(x, values.null_count()),
    }


def _bin_label(item: dict[str, Any], column: Column) -> str:
    if item["from"] == item["to"] or (column.dtype == "integer" and item["to"] - item["from"] == 1):
        return f"{item['from']:,.6g}"  # a bar for a single whole number
    return f"{item['from']:,.6g} – {item['to']:,.6g}"


def _kpi(table: Table, spec: ChartSpec, frame: pl.LazyFrame) -> dict[str, Any]:
    metric = spec.metrics[0]
    label, kind = table.metric_label(metric), table.metric_kind(metric)
    if spec.compare is None:
        value = table.metric_value(metric, collect(frame.select(table.metric_expr(metric))).item())
        kpi: dict[str, Any] = {"label": label, "value": value, "kind": kind}
        return {"kpi": kpi, "notes": [] if value is not None else ["There are no values to calculate."]}
    series = load_series(table, frame, spec.compare.date_column, metric, spec.compare.grain)
    periods, notes = series.complete()
    if not periods:
        return {
            "kpi": {"label": label, "value": None, "kind": kind},
            "notes": ["There is no complete period."],
        }
    current = periods[-1]
    previous = periods[-2] if len(periods) > 1 else None
    kpi = {
        "label": label, "kind": kind, "value": current.value,
        "period": period_label(current.start, spec.compare.grain),
    }  # fmt: skip
    if previous:
        kpi |= {
            "previous": previous.value,
            "previous_period": period_label(previous.start, spec.compare.grain),
        }
        kpi |= change(current.value, previous.value)
    return {
        "kpi": kpi | {"trend": [p.value for p in periods[-12:]]},
        "notes": notes,
    }


def change(current: Any, previous: Any) -> dict[str, Any]:
    """The percentage is left out when the base is zero or negative, where it has no meaning."""
    if current is None or previous is None:
        return {"change": None, "change_percent": None}
    difference = clean(current - previous)
    percent = clean((current - previous) / previous * 100) if previous > 0 else None
    return {"change": difference, "change_percent": percent}


def _table(table: Table, spec: ChartSpec, frame: pl.LazyFrame) -> dict[str, Any]:
    if spec.x and spec.metrics:
        grouped = _grouped(table, spec.model_copy(update={"limit": spec.limit or 100}), frame)
        columns = [{"key": "label", "label": grouped["x"]["label"], "kind": "text"}, *grouped["series"]]
        return grouped | {"columns": columns}
    chosen = [table.col(name) for name in spec.columns]
    limit = spec.limit or 100
    selected = frame.select(pl.col(c.key).alias(f"v{i}") for i, c in enumerate(chosen))
    if spec.sort:
        selected = selected.sort("v0", descending=spec.sort.endswith("desc"), nulls_last=True)
    data = collect(selected.head(limit))
    matched = int(collect(frame.select(pl.len())).item())
    return {
        "columns": [
            {"key": f"v{i}", "label": c.name, "kind": c.dtype if c.numeric else "text"}
            for i, c in enumerate(chosen)
        ],
        "rows": [
            {f"v{i}": clean(v) if chosen[i].dtype != "boolean" else category_label(v) if v is not None else None
             for i, v in enumerate(row)}
            for row in data.iter_rows()
        ],
        "notes": [f"Showing {limit:,} of {matched:,} rows."] if matched > limit else [],
    }  # fmt: skip


def chart_csv(result: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    """The plotted values as a plain table."""
    if result["kpi"]:
        kpi = result["kpi"]
        header, row = ["Metric", "Value"], [kpi["label"], kpi["value"]]
        for key, title in (
            ("period", "Period"), ("previous_period", "Previous period"), ("previous", "Previous value"),
            ("change", "Change"), ("change_percent", "Change in percent"),
        ):  # fmt: skip
            if key in kpi:
                header.append(title)
                row.append(kpi[key])
        return header, [row]
    rows = result["rows"]
    if result["type"] == "scatter":
        labels = {s["key"]: s["label"] for s in result["series"]}
        grouped = len(labels) > 1
        header = [result["x"]["label"], result["value_label"], *(["Group"] if grouped else [])]
        return header, [[r["x"], r["y"], *([labels[r["series"]]] if grouped else [])] for r in rows]
    if result["columns"]:
        return [c["label"] for c in result["columns"]], [[r[c["key"]] for c in result["columns"]] for r in rows]
    if not result["x"]:
        return ["Result"], []
    header = [result["x"]["label"], *(s["label"] for s in result["series"])]
    body = [[r["label"], *(r[s["key"]] for s in result["series"])] for r in rows]
    if result["type"] == "pie":
        header.append("Share in percent")
        body = [[*line, r["share"]] for line, r in zip(body, rows, strict=True)]
    return header, body
