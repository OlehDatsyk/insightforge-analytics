"""Runs one validated operation and returns numbers, plain-language observations and limitations."""

from collections.abc import Callable
from itertools import combinations
from typing import Any

import numpy as np
import polars as pl

from app.analytics import anomalies, mathx
from app.analytics import specs as s
from app.analytics.charts import change, run_chart
from app.analytics.forecasting import SEASON, run_forecast
from app.analytics.series import Period, load_series
from app.analytics.table import ADDITIVE, MISSING_LABEL, Column, Table, category_label, collect, period_label
from app.datasets.profile import averaged_name, clean, numeric_profile
from app.errors import DataError

CAUSATION = "A correlation shows that two values move together. It does not prove that one causes the other."
_KEYS = ("facts", "observations", "limitations")


def run_step(table: Table, step: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "op": step.op,
        "table": None,
        "extra_table": None,
        "chart": None,
        "chart_data": None,
    }
    result |= {key: [] for key in _KEYS}
    result["method"] = ""
    if table.rows == 0:
        raise DataError("The dataset has no rows.")
    filters = getattr(step, "filters", [])
    matched = int(collect(table.filtered(filters).select(pl.len())).item()) if filters else table.rows
    if matched == 0:
        raise DataError("No rows match the filters.")
    result |= _RUNNERS[step.op](table, step)
    result["rows_used"], result["rows_total"] = matched, table.rows
    result["filters"] = table.describe_filters(filters)
    if table.duplicate_rows and step.op not in ("quality", "summary"):
        result["limitations"].append(
            f"The dataset contains {table.duplicate_rows:,} duplicate rows. They are included in the calculation."
        )
    if result["chart"] and not result["chart_data"]:
        spec = s.ChartSpec.model_validate(result["chart"])
        result["chart"] = spec.model_dump(mode="json")
        result["chart_data"] = run_chart(table, spec)
    return result


def fmt(value: Any, kind: str = "number") -> str:
    """Numbers inside sentences: the same rounding as on the screen."""
    if value is None:
        return "no value"
    if isinstance(value, str):
        return value
    if kind == "percent":
        return f"{value:,.1f}%"
    if isinstance(value, int) or (float(value).is_integer() and abs(value) < 1e15):
        return f"{int(value):,}"
    if abs(value) >= 1e15 or 0 < abs(value) < 0.01:
        return f"{value:.3g}"
    return f"{value:,.2f}"


def fact(label: str, value: Any, kind: str = "number") -> dict[str, Any]:
    return {"label": label, "value": value, "kind": kind}


def col(key: str, label: str, kind: str = "number") -> dict[str, str]:
    return {"key": key, "label": label, "kind": kind}


def _filters(step: Any) -> list[dict[str, Any]]:
    return [f.model_dump(mode="json") for f in step.filters]


# ---------------------------------------------------------------- overview and quality


def _summary(table: Table, step: s.Summary) -> dict[str, Any]:
    frame = table.filtered(step.filters)
    numeric = [c for c in table.columns if c.numeric and c.role == "measure"][:15]
    rows = []
    if numeric:
        data = collect(frame.select(c.key for c in numeric))
        for c in numeric:
            profile = numeric_profile(data[c.key], c.decimals)
            if profile:
                rows.append({"name": c.name, "count": data.height - data[c.key].null_count()} | profile)
    count = int(collect(frame.select(pl.len())).item())
    missing = sum(c.missing for c in table.columns)
    cells = table.rows * len(table.columns)
    facts = [fact("Rows", count, "integer"), fact("Columns", len(table.columns), "integer")]
    facts += [
        fact("Missing cells", missing, "integer"),
        fact("Duplicate rows", table.duplicate_rows, "integer"),
    ]
    observations = [f"The dataset has {table.rows:,} rows and {len(table.columns)} columns."]
    for c in table.dates[:1]:
        low, high = c.profile.get("min"), c.profile.get("max")
        observations.append(f"“{c.name}” runs from {low} to {high}.")
    for row in rows[:3]:
        observations.append(
            f"The average {row['name']} is {fmt(row['mean'])} and the median is {fmt(row['median'])}."
            if averaged_name(str(row["name"]))
            else f"{row['name']} adds up to {fmt(row['sum'])}. The average is {fmt(row['mean'])} and the median "
            f"is {fmt(row['median'])}."
        )
    for c in [c for c in table.columns if c.role == "category" and c.profile.get("top")][:2]:
        top = c.profile["top"][0]
        observations.append(
            f"The most frequent value in “{c.name}” is {category_label(top['value'])} ({top['count']:,} rows)."
        )
    limitations = []
    if missing:
        limitations.append(f"{missing:,} of {cells:,} cells ({missing / cells:.1%}) are missing.")
    if table.duplicate_rows:
        limitations.append(f"{table.duplicate_rows:,} rows are exact duplicates of other rows and are included.")
    return {
        "title": f"Overview of {table.name}", "facts": facts, "observations": observations,
        "limitations": limitations,
        "method": "Standard deviation is the sample standard deviation (n − 1). Quartiles are interpolated.",
        "table": {
            "columns": [
                col("name", "Column", "text"), col("count", "Values", "integer"), col("sum", "Sum"),
                col("mean", "Average"), col("median", "Median"), col("std", "Standard deviation"),
                col("min", "Lowest"), col("q1", "Lower quartile"), col("q3", "Upper quartile"), col("max", "Highest"),
            ],
            "rows": rows,
        } if rows else None,
    }  # fmt: skip


def _quality(table: Table, step: s.Quality) -> dict[str, Any]:
    rows = [
        {"name": c.name, "type": c.dtype, "missing": c.missing, "percent": clean(c.missing / table.rows * 100),
         "invalid": c.invalid, "distinct": c.distinct}
        for c in table.columns
    ]  # fmt: skip
    rows.sort(key=lambda r: -r["missing"])
    keys = [c.key for c in table.columns]
    repeated = collect(
        table.scan().group_by(keys).agg(pl.len().alias("n")).filter(pl.col("n") > 1).sort("n", descending=True).head(5)
    )
    missing = sum(r["missing"] for r in rows)
    cells = table.rows * len(table.columns)
    observations = []
    worst = rows[0]
    if worst["missing"]:
        observations.append(
            f"“{worst['name']}” has the most missing values: {worst['missing']:,} ({fmt(worst['percent'], 'percent')})."
        )
    else:
        observations.append("No values are missing.")
    invalid = sum(r["invalid"] for r in rows)
    if invalid:
        observations.append(f"{invalid:,} values did not fit the type of their column and count as missing.")
    if table.duplicate_rows:
        most = int(repeated["n"][0]) if repeated.height else 0
        observations.append(
            f"{table.duplicate_rows:,} rows repeat an earlier row. The most repeated row appears {most:,} times."
        )
    else:
        observations.append("There are no duplicate rows.")
    return {
        "title": "Data quality",
        "facts": [
            fact("Missing cells", missing, "integer"),
            fact("Share of all cells", clean(missing / cells * 100), "percent"),
            fact("Invalid values", invalid, "integer"), fact("Duplicate rows", table.duplicate_rows, "integer"),
        ],
        "observations": observations,
        "limitations": ["Duplicate rows can be errors or real repeated events. Check them against the source."]
        if table.duplicate_rows else [],
        "method": "A row is a duplicate if every column is equal to an earlier row.",
        "table": {
            "columns": [
                col("name", "Column", "text"), col("type", "Type", "text"), col("missing", "Missing", "integer"),
                col("percent", "Missing in percent", "percent"), col("invalid", "Invalid", "integer"),
                col("distinct", "Distinct values", "integer"),
            ],
            "rows": rows,
        },
    }  # fmt: skip


# ---------------------------------------------------------------- groups


def _aggregate(table: Table, step: s.Aggregate) -> dict[str, Any]:
    labels = [table.metric_label(m) for m in step.metrics]
    groups = [table.col(name) for name in step.group_by]
    if len({c.name for c in groups}) < len(groups):
        raise DataError("Choose each group column only once.")
    filters = _filters(step)
    metrics = [m.model_dump() for m in step.metrics]
    where = f" by {' and '.join(c.name for c in groups)}" if groups else ""
    title = f"{', '.join(labels)}{where}"

    if step.date_column:
        table.col(step.date_column, need="date")
        if len(groups) > 1:
            raise DataError("Over time, only one group column can be used.")
        chart: dict[str, Any] | None = {
            "type": "line", "x": step.date_column, "grain": step.grain or "month", "metrics": metrics,
            "filters": filters,
        } | ({"series": groups[0].name, "metrics": metrics[:1]} if groups else {})  # fmt: skip
        data = run_chart(table, s.ChartSpec.model_validate(chart))
        columns = [col("label", step.date_column, "text"), *data["series"]]
        return {
            "title": f"{title} per {step.grain or 'month'}", "chart": chart, "chart_data": data,
            "table": {"columns": columns, "rows": data["rows"]}, "limitations": list(data["notes"]),
            "observations": _extremes(data["rows"], data["series"][0]) if len(data["series"]) == 1 else [],
            "method": "Rows are grouped by period and calculated from all matching rows.",
        }  # fmt: skip

    frame = table.filtered(step.filters)
    exprs = [table.metric_expr(m).alias(f"m{i}") for i, m in enumerate(step.metrics)]
    kinds = [table.metric_kind(m) for m in step.metrics]
    totals = [table.metric_value(m, v) for m, v in zip(step.metrics, collect(frame.select(exprs)).row(0), strict=True)]
    facts = [fact(label, value, kind) for label, value, kind in zip(labels, totals, kinds, strict=True)]
    if not groups:
        return {
            "title": title, "facts": facts,
            "observations": [f"{f['label']}: {fmt(f['value'], f['kind'])}." for f in facts],
            "method": "Calculated from all matching rows. Missing values are left out.",
            "chart": {"type": "kpi", "metrics": metrics[:1], "filters": filters},
        }  # fmt: skip

    keys = [pl.col(c.key).alias(f"g{i}") for i, c in enumerate(groups)]
    grouped = frame.group_by(keys).agg(*exprs, pl.len().alias("n"))
    names = [f"g{i}" for i in range(len(groups))]
    count = int(collect(grouped.select(pl.len())).item())
    ordered = grouped.sort(["m0", *names], descending=[step.descending, *[False] * len(names)], nulls_last=True)
    rows: list[dict[str, Any]] = []
    for raw in collect(ordered.head(step.limit)).iter_rows(named=True):
        row = {name: category_label(raw[name]) for name in names}
        row |= {f"m{i}": table.metric_value(m, raw[f"m{i}"]) for i, m in enumerate(step.metrics)}
        rows.append(row | {"n": raw["n"]})
    first = step.metrics[0]
    share = first.agg in ADDITIVE and totals[0] and totals[0] > 0 and all((r["m0"] or 0) >= 0 for r in rows)
    if share:
        for row in rows:
            row["share"] = clean((row["m0"] or 0) / totals[0] * 100)
    observations, limitations = [], []
    known = [r for r in rows if r["m0"] is not None]
    if known:
        top = known[0]
        name = " / ".join(top[n] for n in names)
        extra = f", which is {fmt(top['share'], 'percent')} of the total" if share else ""
        word = "highest" if step.descending else "lowest"
        observations.append(f"{name} has the {word} value: {fmt(top['m0'], kinds[0])}{extra}.")
        if share and len(known) >= 3 and count > 3:
            observations.append(
                f"The first three groups together make up {fmt(sum(r['share'] for r in known[:3]), 'percent')}."
            )
    if count > len(rows):
        limitations.append(f"Showing {len(rows):,} of {count:,} groups.")
    if any(r[n] == MISSING_LABEL for r in rows for n in names):
        limitations.append(f"Rows without a group are shown as {MISSING_LABEL}.")
    limitations += _small_groups(rows, first)
    columns = [col(n, c.name, "text") for n, c in zip(names, groups, strict=True)]
    columns += [col(f"m{i}", label, kind) for i, (label, kind) in enumerate(zip(labels, kinds, strict=True))]
    if share:
        columns.append(col("share", "Share of total", "percent"))
    columns.append(col("n", "Rows", "integer"))
    chart = None
    if len(groups) <= 2 and kinds[0] != "date":
        chart = {
            "type": "bar", "x": groups[0].name, "metrics": metrics[:1], "filters": filters,
            "sort": "value_desc" if step.descending else "value_asc", "limit": min(step.limit, 25),
        } | ({"series": groups[1].name} if len(groups) == 2 else {})  # fmt: skip
    return {
        "title": title, "facts": facts, "observations": observations, "limitations": limitations, "chart": chart,
        "table": {"columns": columns, "rows": rows},
        "method": "Rows are grouped and calculated from all matching rows. Missing values are left out.",
    }  # fmt: skip


def _small_groups(rows: list[dict[str, Any]], metric: s.Metric) -> list[str]:
    small = [r for r in rows if r["n"] < 5]
    if metric.agg in ("mean", "median", "std") and small:
        return [f"{len(small)} groups have fewer than 5 rows, so their {metric.agg} is not reliable."]
    return []


def _extremes(rows: list[dict[str, Any]], series: dict[str, str]) -> list[str]:
    known = [r for r in rows if r[series["key"]] is not None]
    if len(known) < 2:
        return []
    best, worst = max(known, key=lambda r: r[series["key"]]), min(known, key=lambda r: r[series["key"]])
    return [
        f"The highest value is {fmt(best[series['key']])} in {best['label']}. "
        f"The lowest is {fmt(worst[series['key']])} in {worst['label']}."
    ]


def _compare_groups(table: Table, step: s.CompareGroups) -> dict[str, Any]:
    group = table.col(step.group_by)
    metric, label = step.metric, table.metric_label(step.metric)
    kind = table.metric_kind(metric)
    if kind == "date":
        raise DataError("Choose a number to compare, not a date.")
    frame = table.filtered(step.filters)
    overall = table.metric_value(metric, collect(frame.select(table.metric_expr(metric))).item())
    data = collect(
        frame.group_by(pl.col(group.key).alias("g")).agg(table.metric_expr(metric).alias("m"), pl.len().alias("n"))
    )
    rows = [{"g": category_label(g), "m0": table.metric_value(metric, m), "n": n} for g, m, n in data.iter_rows()]
    known = sorted((r for r in rows if r["m0"] is not None), key=lambda r: (-r["m0"], r["g"]))
    if len(known) < 2:
        raise DataError(f"“{group.name}” has fewer than two groups with a value, so there is nothing to compare.")
    average = clean(sum(r["m0"] for r in known) / len(known))
    for row in known:
        row["difference"] = clean(row["m0"] - average)
        row["percent"] = clean((row["m0"] - average) / average * 100) if average > 0 else None
    best, worst = known[0], known[-1]
    observations = [
        f"{best['g']} is first with {fmt(best['m0'], kind)}. {worst['g']} is last with {fmt(worst['m0'], kind)}."
    ]
    if best["percent"] is not None:
        observations.append(f"{best['g']} is {fmt(best['percent'], 'percent')} above the average of all groups.")
    if worst["m0"] > 0:
        observations.append(f"The first group is {fmt(best['m0'] / worst['m0'])} times the last one.")
    limitations = [f"Showing 100 of {len(known):,} groups."] if len(known) > 100 else []
    limitations += _small_groups(known, metric)
    if metric.agg in ADDITIVE:
        limitations.append("Totals depend on how many rows a group has. Compare averages to judge a typical row.")
    return {
        "title": f"{label} by {group.name}",
        "facts": [
            fact("All rows together", overall, kind), fact("Average of the groups", average),
            fact("Groups", len(known), "integer"),
        ],
        "observations": observations, "limitations": limitations,
        "method": "Each group is compared with the simple average of all groups.",
        "table": {
            "columns": [
                col("g", group.name, "text"), col("m0", label, kind), col("difference", "Difference from average"),
                col("percent", "Difference in percent", "percent"), col("n", "Rows", "integer"),
            ],
            "rows": known[:100],
        },
        "chart": {
            "type": "bar", "x": group.name, "metrics": [metric.model_dump()], "filters": _filters(step),
            "sort": "value_desc",
        },
    }  # fmt: skip


# ---------------------------------------------------------------- time


def _compare_periods(table: Table, step: s.ComparePeriods) -> dict[str, Any]:
    metric, label, kind = step.metric, table.metric_label(step.metric), table.metric_kind(step.metric)
    frame = table.filtered(step.filters)
    series = load_series(table, frame, step.date_column, metric, step.grain)
    periods, notes = series.complete()
    if len(periods) < 2:
        raise DataError(f"There are fewer than two complete periods ({step.grain}) to compare.")
    current, previous = periods[-1], periods[-2]
    names = [period_label(p.start, step.grain) for p in (current, previous)]
    delta = change(current.value, previous.value)
    facts = [
        fact(f"{label}, {names[0]}", current.value, kind),
        fact(f"{label}, {names[1]}", previous.value, kind),
    ]
    facts.append(fact("Change", delta["change"], kind))
    if delta["change_percent"] is not None:
        facts.append(fact("Change in percent", delta["change_percent"], "percent"))
    elif delta["change"] is not None:
        notes.append("A change in percent has no meaning here, because the earlier value is zero or negative.")
    observations = [_change_sentence(label, names[0], names[1], delta, kind)]
    per_year = {"month": 12, "quarter": 4, "week": 52}.get(step.grain)
    if per_year and len(periods) > per_year:
        year_ago = periods[-1 - per_year]
        yearly = change(current.value, year_ago.value)
        name = period_label(year_ago.start, step.grain)
        facts.append(fact(f"{label}, {name}", year_ago.value, kind))
        if yearly["change_percent"] is not None:
            facts.append(fact(f"Change since {name} in percent", yearly["change_percent"], "percent"))
        observations.append(_change_sentence(label, names[0], name, yearly, kind))
    breakdown = None
    if step.group_by:
        breakdown, more = _contributions(table, frame, step, current, previous, names)
        observations += more
    recent = periods[-13:]
    return {
        "title": f"{label}: {names[0]} compared with {names[1]}", "facts": facts, "observations": observations,
        "limitations": notes, "table": breakdown,
        "method": "The latest complete period is compared with the one before it. "
        "Incomplete periods are recognised by comparing how many days they cover.",
        "chart": {
            "type": "bar", "x": step.date_column, "grain": step.grain, "metrics": [metric.model_dump()],
            "filters": [*_filters(step), {
                "column": step.date_column, "op": "gte", "values": [recent[0].start.isoformat()],
            }],
        },
    }  # fmt: skip


def _change_sentence(label: str, now: str, before: str, delta: dict[str, Any], kind: str) -> str:
    value, percent = delta["change"], delta["change_percent"]
    if value is None:
        return f"{label} cannot be compared, because one of the periods has no value."
    if value == 0:
        return f"{label} was the same in {now} as in {before}."
    word = "higher" if value > 0 else "lower"
    size = f" ({fmt(abs(percent), 'percent')})" if percent is not None else ""
    return f"{label} in {now} was {fmt(abs(value), kind)}{size} {word} than in {before}."


def _contributions(
    table: Table,
    frame: pl.LazyFrame,
    step: s.ComparePeriods,
    current: Period,
    previous: Period,
    names: list[str],
) -> tuple[dict[str, Any], list[str]]:
    from app.analytics.table import bucket

    group = table.col(step.group_by or "")
    kind = table.metric_kind(step.metric)
    date = table.col(step.date_column, need="date")
    data = collect(
        frame.with_columns(bucket(date, step.grain).alias("p"))
        .filter(pl.col("p").is_in([current.start, previous.start]))
        .group_by("p", pl.col(group.key).alias("g"))
        .agg(table.metric_expr(step.metric).alias("m"))
    )
    empty = 0 if step.metric.agg in ADDITIVE else None
    values: dict[Any, dict[str, Any]] = {}
    for period, g, raw in data.iter_rows():
        side = "now" if period == current.start else "before"
        values.setdefault(g, {"now": empty, "before": empty})[side] = table.metric_value(step.metric, raw)
    rows: list[dict[str, Any]] = [
        {"g": category_label(g)} | pair | change(pair["now"], pair["before"]) for g, pair in values.items()
    ]
    rows.sort(key=lambda r: (-abs(r["change"] or 0), r["g"]))
    observations = []
    up = [r for r in rows if (r["change"] or 0) > 0]
    down = [r for r in rows if (r["change"] or 0) < 0]
    if up:
        observations.append(f"The biggest rise in “{group.name}” was {up[0]['g']} ({fmt(up[0]['change'], kind)} more).")
    if down:
        observations.append(
            f"The biggest fall in “{group.name}” was {down[0]['g']} ({fmt(-down[0]['change'], kind)} less)."
        )
    columns = [
        col("g", group.name, "text"), col("now", names[0], kind), col("before", names[1], kind),
        col("change", "Change", kind), col("change_percent", "Change in percent", "percent"),
    ]  # fmt: skip
    return {"columns": columns, "rows": rows[:50]}, observations


def _known(periods: list[Period]) -> tuple[list[Period], Any]:
    known = [p for p in periods if p.value is not None]
    return known, np.asarray([float(p.value or 0) for p in known], dtype=float)


def _trend(table: Table, step: s.Trend) -> dict[str, Any]:
    label, kind = table.metric_label(step.metric), table.metric_kind(step.metric)
    series = load_series(table, table.filtered(step.filters), step.date_column, step.metric, step.grain)
    periods, notes = series.complete()
    known, y = _known(periods)
    if len(known) < 4:
        raise DataError(f"A trend needs at least 4 complete periods. The data has {len(known)} ({step.grain}).")
    _, slope, fit = mathx.linear_fit(y)
    p_value = mathx.mann_kendall(y)
    clear = p_value < 0.05
    direction = ("rising" if slope > 0 else "falling") if clear else "no clear direction"
    first, last = known[0], known[-1]
    overall = change(last.value, first.value)
    best, worst = max(known, key=lambda p: p.value or 0), min(known, key=lambda p: p.value or 0)
    observations = []
    if clear:
        observations.append(
            f"{label} is {direction}: on average {fmt(abs(slope))} {'more' if slope > 0 else 'less'} per {step.grain}."
        )
    else:
        observations.append(f"{label} shows no clear upward or downward trend over {len(known)} periods.")
    observations.append(
        f"The highest value was {fmt(best.value, kind)} in {period_label(best.start, step.grain)}, the lowest "
        f"{fmt(worst.value, kind)} in {period_label(worst.start, step.grain)}."
    )
    season = SEASON[step.grain]
    if season > 1 and len(known) < 2 * season:
        notes.append("There are fewer than two full seasons of history, so a seasonal pattern can look like a trend.")
    notes.append("A trend describes the past. It does not explain its cause and may not continue.")
    facts = [
        fact("Direction", direction, "text"), fact(f"Average change per {step.grain}", clean(slope)),
        fact(f"First period, {period_label(first.start, step.grain)}", first.value, kind),
        fact(f"Last period, {period_label(last.start, step.grain)}", last.value, kind),
    ]  # fmt: skip
    if overall["change_percent"] is not None:
        facts.append(fact("Change from first to last in percent", overall["change_percent"], "percent"))
    facts.append(fact("Fit of a straight line (R²)", clean(fit) if fit is not None else None))
    facts.append(fact("p-value of the trend test", clean(p_value)))
    return {
        "title": f"Trend of {label} per {step.grain}", "facts": facts, "observations": observations,
        "limitations": notes,
        "method": "Least-squares line and Mann-Kendall test. A trend is called clear if p is below 0.05.",
        "chart": {
            "type": "line", "x": step.date_column, "grain": step.grain, "metrics": [step.metric.model_dump()],
            "filters": _filters(step),
        },
    }  # fmt: skip


def _anomalies(table: Table, step: s.Anomalies) -> dict[str, Any]:
    label, kind = table.metric_label(step.metric), table.metric_kind(step.metric)
    series = load_series(table, table.filtered(step.filters), step.date_column, step.metric, step.grain)
    periods, notes = series.complete()
    known, y = _known(periods)
    n = len(known)
    if n < 8:
        raise DataError(
            f"At least 8 complete periods are needed to find unusual ones. The data has {n} ({step.grain})."
        )
    season = SEASON[step.grain]
    seasonal = season > 1 and n >= 3 * season
    # Business totals grow and swing in proportion to their size, so totals are compared as ratios.
    ratios = step.metric.agg in ADDITIVE and y.min() > 0
    usual, scores, positions = anomalies.find(np.log(y) if ratios else y, season if seasonal else 1)
    if ratios:
        usual = np.exp(usual)
    rest, found = y - usual, positions.tolist()
    rows = [
        {"label": period_label(known[i].start, step.grain), "value": known[i].value, "usual": clean(float(usual[i])),
         "difference": clean(float(rest[i])), "score": clean(round(float(scores[i]), 2))}
        for i in found[:50]
    ]  # fmt: skip
    if rows:
        top = rows[0]
        word = "above" if top["difference"] > 0 else "below"
        observations = [
            f"{len(found)} of {n} periods {'is' if len(found) == 1 else 'are'} unusual.",
            f"The most unusual one is {top['label']}: {fmt(top['value'], kind)}, which is "
            f"{fmt(abs(top['difference']))} {word} the usual level.",
        ]
    else:
        observations = [f"None of the {n} periods is unusual compared with the periods around it."]
    chart = s.ChartSpec(type="line", x=step.date_column, grain=step.grain, metrics=[step.metric], filters=step.filters)
    data = run_chart(table, chart)
    marked = {known[i].start.isoformat() for i in found}
    data["marks"] = [r["x"] for r in data["rows"] if r["x"] in marked]
    notes.append("Unusual does not mean wrong. Holidays, campaigns and one-off orders are common reasons.")
    return {
        "title": f"Unusual periods in {label} per {step.grain}",
        "facts": [fact("Unusual periods", len(found), "integer"), fact("Periods checked", n, "integer")],
        "observations": observations, "limitations": notes, "chart": chart.model_dump(mode="json"), "chart_data": data,
        "method": "Each period is compared with the usual level of the periods around it"
        + (", its usual season" if seasonal else "")
        + f" and the trend. It is unusual if it is more than {anomalies.LIMIT:g} robust standard deviations away."
        + (" Sizes are compared as ratios, so that small and large periods count equally." if ratios else ""),
        "table": {
            "columns": [
                col("label", "Period", "text"), col("value", label, kind), col("usual", "Usual level"),
                col("difference", "Difference"), col("score", "Score"),
            ],
            "rows": rows,
        } if rows else None,
    }  # fmt: skip


# ---------------------------------------------------------------- distributions and relations


def _outliers(table: Table, step: s.Outliers) -> dict[str, Any]:
    column = table.col(step.column, need="number")
    frame = table.scan().with_row_index("row", offset=1)
    for item in step.filters:
        frame = frame.filter(table._condition(item))
    context = [c for c in table.columns if c.name != column.name][:4]
    values = collect(frame.select(column.key)).to_series().drop_nulls().cast(pl.Float64)
    if values.len() < 8:
        raise DataError(f"“{column.name}” has only {values.len()} values. At least 8 are needed.")
    q1, q3, median = (float(values.quantile(q, "linear") or 0) for q in (0.25, 0.75, 0.5))
    if step.method == "iqr":
        spread, reach = q3 - q1, 1.5
        low, high = q1 - reach * spread, q3 + reach * spread
        method = "A value is an outlier if it is more than 1.5 interquartile ranges outside the quartiles (Tukey)."
    else:
        spread = 1.4826 * float((values - median).abs().median() or 0)  # type: ignore[arg-type]
        low, high = median - 3.5 * spread, median + 3.5 * spread
        method = "A value is an outlier if it is more than 3.5 robust standard deviations from the median."
    limitations = ["Outliers can be errors or real, important cases. Check them before you remove anything."]
    if spread == 0:
        limitations.insert(
            0, "At least half of the values are identical, so every different value counts as an outlier."
        )
    expr = pl.col(column.key)
    found = frame.filter((expr < low) | (expr > high))
    count = int(collect(found.select(pl.len())).item())
    top = collect(
        found.with_columns((expr.cast(pl.Float64) - median).abs().alias("far"))
        .sort(["far", "row"], descending=[True, False])
        .head(50)
        .select("row", expr.alias("value"), *[pl.col(c.key).alias(f"c{i}") for i, c in enumerate(context)])
    )
    rows = [{k: clean(v) for k, v in row.items()} for row in top.iter_rows(named=True)]
    share = clean(count / values.len() * 100)
    observations = [
        f"{count:,} of {values.len():,} values ({fmt(share, 'percent')}) lie outside the usual range from "
        f"{fmt(clean(low))} to {fmt(clean(high))}."
        if count
        else f"All {values.len():,} values lie inside the usual range from {fmt(clean(low))} to {fmt(clean(high))}."
    ]
    if rows:
        observations.append(f"The most extreme value is {fmt(rows[0]['value'])} in data row {rows[0]['row']:,}.")
    return {
        "title": f"Outliers in {column.name}",
        "facts": [
            fact("Outliers", count, "integer"), fact("Share of values", share, "percent"),
            fact("Lower limit", clean(low)), fact("Upper limit", clean(high)), fact("Median", clean(median)),
        ],
        "observations": observations, "limitations": limitations, "method": method,
        "table": {
            "columns": [
                col("row", "Data row", "integer"), col("value", column.name),
                *[col(f"c{i}", c.name, "number" if c.numeric else "text") for i, c in enumerate(context)],
            ],
            "rows": rows,
        } if rows else None,
        "chart": {"type": "histogram", "x": column.name, "bins": 30, "filters": _filters(step)},
    }  # fmt: skip


def _strength(r: float) -> str:
    size = abs(r)
    word = "strong" if size >= 0.7 else "moderate" if size >= 0.4 else "weak" if size >= 0.2 else "almost no"
    return f"{word} {'positive' if r > 0 else 'negative'}" if size >= 0.2 else word


def _correlation(table: Table, step: s.Correlation) -> dict[str, Any]:
    if step.columns:
        chosen = [table.col(name, need="number") for name in dict.fromkeys(step.columns)]
    else:
        chosen = table.measures[:8]
    if len(chosen) < 2:
        raise DataError("A correlation needs at least two number columns.")
    data = collect(table.filtered(step.filters).select(c.key for c in chosen))
    rows, skipped = [], []
    for a, b in combinations(chosen, 2):
        pair = data.select(a.key, b.key).drop_nulls()
        x, y = (pair[k].cast(pl.Float64).to_numpy() for k in (a.key, b.key))
        r = mathx.correlation(x, y) if pair.height >= 3 else None
        if r is None:
            skipped.append(f"{a.name} and {b.name}")
            continue
        rank = mathx.correlation(*(pair[k].rank("average").to_numpy() for k in (a.key, b.key)))
        rows.append(
            {"a": a.name, "b": b.name, "pearson": clean(r), "spearman": clean(rank) if rank is not None else None,
             "p": clean(mathx.correlation_p(r, pair.height)), "n": pair.height, "strength": _strength(r)}
        )  # fmt: skip
    if not rows:
        raise DataError("These columns do not vary or have too few common values, so no correlation can be calculated.")
    rows.sort(key=lambda item: -abs(item["pearson"]))
    top = rows[0]
    observations = [
        f"The strongest relation is between {top['a']} and {top['b']}: r = {top['pearson']:.2f} "
        f"({top['strength']} correlation, {top['n']:,} rows)."
    ]
    limitations = [CAUSATION]
    if skipped:
        limitations.append(f"Not calculated because of too few or constant values: {'; '.join(skipped[:5])}.")
    curved = [r for r in rows if r["spearman"] is not None and abs(r["spearman"]) - abs(r["pearson"]) > 0.2]
    if curved:
        limitations.append(
            f"{curved[0]['a']} and {curved[0]['b']} may have a curved relation or outliers: the rank correlation "
            "is much stronger than the linear one."
        )
    if len(rows) > 5:
        limitations.append(f"{len(rows)} pairs were tested. Some can look related purely by chance.")
    return {
        "title": "Correlation" if len(chosen) > 2 else f"Correlation of {chosen[0].name} and {chosen[1].name}",
        "facts": [fact(f"{r['a']} and {r['b']}", r["pearson"]) for r in rows[:4]],
        "observations": observations, "limitations": limitations,
        "method": "Pearson (linear) and Spearman (rank) correlation of rows where both values are present.",
        "table": {
            "columns": [
                col("a", "Column", "text"), col("b", "Compared with", "text"), col("pearson", "Pearson r"),
                col("spearman", "Spearman"), col("strength", "Strength", "text"), col("p", "p-value"),
                col("n", "Rows", "integer"),
            ],
            "rows": rows,
        },
        "chart": {"type": "scatter", "x": top["a"], "y": top["b"], "filters": _filters(step)},
    }  # fmt: skip


def _distribution(table: Table, step: s.Distribution) -> dict[str, Any]:
    column: Column = table.col(step.column)
    if not column.numeric:
        return _aggregate(
            table,
            s.Aggregate(op="aggregate", metrics=[s.Metric(agg="count")], group_by=[column.name], filters=step.filters),
        ) | {"title": f"Frequency of {column.name}"}
    values = collect(table.filtered(step.filters).select(column.key)).to_series()
    profile = numeric_profile(values, column.decimals)
    if not profile:
        raise DataError(f"“{column.name}” has no values.")
    labels = {
        "mean": "Average", "median": "Median", "std": "Standard deviation", "min": "Lowest", "q1": "Lower quartile",
        "q3": "Upper quartile", "max": "Highest",
    }  # fmt: skip
    observations = [
        f"Half of the values lie between {fmt(profile['q1'])} and {fmt(profile['q3'])}, with a median of "
        f"{fmt(profile['median'])}."
    ]
    std = profile["std"]
    if std:
        skew = (profile["mean"] - profile["median"]) / std
        if abs(skew) > 0.2:
            side = "above" if skew > 0 else "below"
            kind = "high" if skew > 0 else "low"
            observations.append(f"The average is clearly {side} the median, so a few very {kind} values pull it.")
    missing = values.null_count()
    return {
        "title": f"Distribution of {column.name}",
        "facts": [fact(label, profile[key]) for key, label in labels.items()], "observations": observations,
        "limitations": [f"{missing:,} missing values are left out."] if missing else [],
        "method": "Bins have equal widths. Standard deviation is the sample standard deviation (n − 1).",
        "chart": {"type": "histogram", "x": column.name, "bins": step.bins, "filters": _filters(step)},
    }  # fmt: skip


_RUNNERS: dict[str, Callable[..., dict[str, Any]]] = {
    "summary": _summary,
    "quality": _quality,
    "aggregate": _aggregate,
    "compare_groups": _compare_groups,
    "compare_periods": _compare_periods,
    "trend": _trend,
    "anomalies": _anomalies,
    "outliers": _outliers,
    "correlation": _correlation,
    "distribution": _distribution,
    "forecast": run_forecast,
}
