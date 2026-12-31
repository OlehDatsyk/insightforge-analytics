"""The built-in analyst: understands common questions by rules, without any AI provider.

It produces the same kind of plan as the AI planner, so both use the same calculations.
"""

import datetime as dt
import re
from typing import Any

from pydantic import TypeAdapter

from app.analytics import specs as s
from app.analytics.table import Column, Table
from app.datasets.profile import averaged_name, name_words
from app.errors import DataError

_STEP: TypeAdapter[Any] = TypeAdapter(s.Step)
_SYNONYMS = [
    {"revenue", "sale", "turnover", "income", "amount", "gmv", "earning"},
    {"cost", "expense", "spend", "spending"},
    {"profit", "margin"},
    {"quantity", "unit", "qty", "volume"},
    {"customer", "client", "buyer"},
    {"region", "area", "territory", "location"},
    {"product", "item", "article", "sku"},
    {"category", "segment"},
    {"rating", "score", "satisfaction"},
    {"channel", "source"},
    {"country", "nation"},
    {"employee", "staff", "worker"},
    {"order", "purchase", "transaction"},
]
_PREFERRED = ["revenue", "sale", "turnover", "amount", "total", "profit", "income", "value", "quantity", "unit"]
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]  # fmt: skip
_INTENTS: list[tuple[str, str]] = [
    ("forecast", r"\b(forecast|predict|projection|project|future|outlook|next (few )?(\d+ )?"
                 r"(day|week|month|quarter|year))"),
    ("correlation", r"\b(correlat|relat(ion|ed)|influence|affect|depend|impact|connect(ed|ion))"),
    ("quality", r"\b(missing|duplicate|data quality|incomplete|invalid|empty (cell|value))"),
    ("anomalies", r"\b(unusual|anomal|outlier|strange|abnormal|spike|odd|weird|suspicious|unexpected)"),
    ("compare_periods", r"\b((previous|prior|last|past) (day|week|month|quarter|year)|(month|week|quarter|year)[- ]"
                        r"(over|on)[- ]|chang(e|ed|es)|grow|grew|growth|declin|dropp?(ed)?\b|increas|decreas)"),
    ("trend", r"\b(trend|over time|develop|evol|histor|per (day|week|month|quarter|year)|daily|weekly|monthly|"
              r"quarterly|yearly|annual|by (day|week|month|quarter|year))"),
    ("summary", r"\b(summar|overview|describe|report on|tell me about|key (facts|figures|insights)|insight)"),
    ("distribution", r"\b(distribut|spread|histogram|typical|range of)"),
]  # fmt: skip


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[^\W_]+|%", text.lower())]


def _score(column: Column, words: list[str]) -> float:
    """How well a question mentions a column: its own words count fully, synonyms partly."""
    own = _words(name_words(column.name))
    own = [word for word in own if word != "%"] or own  # nobody types the unit
    if not own:
        return 0
    asked, points = set(words), 0.0
    for word in own:
        if word in asked:
            points += 1
        elif any(word in group and group & asked for group in _SYNONYMS):
            points += 0.6
    return points / len(own) + points / 100


def _best(columns: list[Column], words: list[str]) -> Column | None:
    scored = sorted(((_score(c, words), -i) for i, c in enumerate(columns)), reverse=True)
    if not scored or scored[0][0] < 0.3:
        return None
    return columns[-scored[0][1]]


def _default_measure(table: Table) -> Column | None:
    for word in _PREFERRED:
        for column in table.measures:
            if word in _words(name_words(column.name)) and not _averaged(column):
                return column
    return table.measures[0] if table.measures else None


def _averaged(column: Column) -> bool:
    return averaged_name(column.name)


def _grain(question: str, date: Column | None) -> str:
    for grain, pattern in (
        ("day", r"\b(daily|(per|by|each|previous|last|next( \d+)?) days?)\b"), ("week", r"\bweek"),
        ("month", r"\bmonth"), ("quarter", r"\bquarter"), ("year", r"\b(year|annual)"),
    ):  # fmt: skip
        if re.search(pattern, question):
            return grain
    try:
        profile = date.profile if date else {}
        days = (dt.date.fromisoformat(profile["max"][:10]) - dt.date.fromisoformat(profile["min"][:10])).days
    except (KeyError, TypeError, ValueError):
        return "month"
    return "day" if days <= 45 else "week" if days <= 200 else "month" if days <= 3650 else "year"


def _value_filters(table: Table, question: str) -> list[dict[str, Any]]:
    """ "in the North region" becomes a filter if "North" is a frequent value of a column."""
    filters, taken = [], set()
    for column in table.columns:
        if column.role != "category" or column.dtype != "text":
            continue
        hits = []
        for item in column.profile.get("top", []):
            value = str(item["value"])
            plain = value.lower().strip()
            if len(plain) < 2 or plain in taken or plain.isdigit() or plain in _MONTHS:
                continue
            if re.search(rf"(?<!\w){re.escape(plain)}(?!\w)", question):
                hits.append(value)
                taken.add(plain)
        if hits:
            filters.append({"column": column.name, "op": "in" if len(hits) > 1 else "eq", "values": hits})
    return filters


def _date_filter(question: str, date: Column | None) -> list[dict[str, Any]]:
    if date is None:
        return []
    years = [int(y) for y in re.findall(r"\b(19\d\d|20\d\d)\b", question)]
    if not years:
        return []
    month = next((i + 1 for i, m in enumerate(_MONTHS) if re.search(rf"\b{m}\b", question)), None)
    first, last = min(years), max(years)
    quarter = re.search(r"\bq([1-4])\b", question)
    if quarter:
        start_month, end_month = int(quarter[1]) * 3 - 2, int(quarter[1]) * 3
    else:
        start_month, end_month = month or 1, month or 12
    end = dt.date(last + end_month // 12, end_month % 12 + 1, 1) - dt.timedelta(days=1)
    return [{"column": date.name, "op": "between", "values": [f"{first}-{start_month:02}-01", end.isoformat()]}]


def _asked_period(intent: str | None, text: str, grain: str, dates: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """ "Why did sales fall in July 2025?" needs July and the month before, not only the rows of July."""
    named_grain = re.search(r"\b(day|dai|week|month|quarter|year|annual)", text)
    start, end = (dt.date.fromisoformat(value) for value in dates["values"])
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    if intent == "compare_periods" and not (named_grain and months == 12) and months in (1, 3, 12):
        size = {1: "month", 3: "quarter", 12: "year"}[months]
        return size, {"column": dates["column"], "op": "lte", "values": [end.isoformat()]}
    if intent in ("trend", "anomalies") and months in (1, 3):
        return "day" if months == 1 else "week", dates
    return grain, dates


def make_plan(table: Table, question: str) -> tuple[list[Any], str]:
    """Returns the steps and a sentence that says how the question was understood."""
    text = question.lower()
    words = _words(text)
    groupable = [c for c in table.columns if c.role in ("category", "text", "identifier") and c.distinct > 1]
    date = _best(table.dates, words) or (table.dates[0] if table.dates else None)
    values = _value_filters(table, text)
    filters = values + _date_filter(text, date)

    measure = _best([c for c in table.columns if c.numeric and c.role != "identifier"], words)
    named_measure = measure is not None
    measure = measure or _default_measure(table)
    group = _best(groupable, words)
    if group is None and values and values[0]["op"] == "in":
        group = table.col(values[0]["column"])  # "compare North and South"
    grain = _grain(text, date)

    counting = re.search(r"\b(how many|number of|count)\b", text)
    if counting and not named_measure:
        target = _best([c for c in groupable if c is not group or c.role == "identifier"], words)
        counted = target if target and target is not group else None
        if counted is None and group is not None and not re.search(r"\b(by|per|each|which)\b", text):
            counted, group = group, None
        metric: dict[str, Any] = {"agg": "distinct", "column": counted.name} if counted else {"agg": "count"}
    elif measure is None:
        metric = {"agg": "count"}
    else:
        agg = "sum"
        if re.search(r"\b(average|mean|avg)\b", text) or _averaged(measure):
            agg = "mean"
        elif re.search(r"\bmedian\b", text):
            agg = "median"
        elif re.search(r"\bstandard deviation\b", text):
            agg = "std"
        metric = {"agg": agg, "column": measure.name}

    intent = next((name for name, pattern in _INTENTS if re.search(pattern, text)), None)
    if date and len(filters) > len(values):
        grain, filters[-1] = _asked_period(intent, text, grain, filters[-1])
    if intent == "compare_periods" and group is None and re.search(r"\bwhy\b", text):
        # The data cannot name a cause, but it can show which part of the business changed most.
        group = next((c for c in table.columns if c.role == "category" and 1 < c.distinct <= 50), None)
    steps = _steps(table, intent, text, metric, measure if named_measure else None, group, date, grain, filters)
    if not steps:
        raise DataError(
            "I could not match this question to the columns of the dataset. Name a column, for example: "
            + " or ".join(f"“{q}”" for q in suggestions(table)[:2])
        )
    valid = [_STEP.validate_python(item) for item in steps]
    return valid, "; ".join(_describe(table, step) for step in valid) + "."


def _steps(
    table: Table, intent: str | None, text: str, metric: dict[str, Any], named: Column | None, group: Column | None,
    date: Column | None, grain: str, filters: list[dict[str, Any]],
) -> list[dict[str, Any]]:  # fmt: skip
    base = {"filters": filters}
    timed = base | {"date_column": date.name if date else None, "grain": grain, "metric": metric}
    main = named or _default_measure(table)
    if intent == "quality":
        return [{"op": "quality"}]
    if intent == "correlation" and len(table.measures) >= 2:
        words = _words(text)
        scores = {c.name: _score(c, words) for c in table.columns if c.numeric}
        exact = [name for name, score in scores.items() if score >= 1]
        columns = exact if len(exact) >= 2 else [name for name, score in scores.items() if score >= 0.5]
        return [{"op": "correlation", "columns": columns if len(columns) >= 2 else []} | base]
    if intent == "forecast" and date:
        ahead = re.search(r"next (\d+)", text)
        horizon = min(max(int(ahead[1]), 1), 60) if ahead else 6 if grain != "year" else 2
        return [{"op": "forecast", "horizon": horizon} | timed]
    if intent == "anomalies":
        steps: list[dict[str, Any]] = [{"op": "anomalies"} | timed] if date else []
        if main:
            steps.append({"op": "outliers", "column": main.name} | base)
        return steps
    if intent == "compare_periods" and date:
        extra = {"group_by": group.name} if group else {}
        return [{"op": "compare_periods"} | timed | extra]
    if intent == "trend" and date:
        if group:
            return [{"op": "aggregate", "metrics": [metric], "group_by": [group.name], "date_column": date.name,
                     "grain": grain} | base]  # fmt: skip
        others = [] if named else [c for c in table.measures if main and c.name != main.name][:2]
        steps = [{"op": "trend"} | timed]
        for other in others:
            steps.append(
                {"op": "trend"}
                | timed
                | {"metric": {"agg": "mean" if _averaged(other) else "sum", "column": other.name}}
            )
        return steps
    if intent == "summary":
        steps = [{"op": "summary"} | base]
        if date and main:
            steps.append({"op": "trend"} | timed)
        category = group or next((c for c in table.columns if c.role == "category" and 1 < c.distinct <= 50), None)
        if category and main:
            steps.append({"op": "compare_groups", "group_by": category.name, "metric": metric} | base)
        return steps
    if intent == "distribution" and main:
        return [{"op": "distribution", "column": main.name} | base]
    lowest = re.search(r"\b(lowest|worst|least|bottom|fewest|smallest|weakest)\b", text)
    if group:
        if re.search(r"\b(best|worst|perform|compare)", text):
            return [{"op": "compare_groups", "group_by": group.name, "metric": metric} | base]
        top = re.search(r"\b(?:top|first|bottom) (\d+)", text)
        limit = min(max(int(top[1]), 1), 100) if top else 20
        return [{"op": "aggregate", "metrics": [metric], "group_by": [group.name], "descending": not lowest,
                 "limit": limit} | base]  # fmt: skip
    if named or filters or metric["agg"] in ("count", "distinct"):
        return [{"op": "aggregate", "metrics": [metric]} | base]
    return []


def _describe(table: Table, step: Any) -> str:
    where = f" where {table.describe_filters(step.filters)}" if getattr(step, "filters", None) else ""
    if step.op in ("summary", "quality"):
        return {"summary": "an overview of the dataset", "quality": "a check of the data quality"}[step.op] + where
    if step.op == "correlation":
        return "relations between " + (", ".join(step.columns) or "all number columns") + where
    if step.op in ("outliers", "distribution"):
        return f"{'unusual values' if step.op == 'outliers' else 'the distribution'} of {step.column}{where}"
    if step.op == "aggregate":
        by = f" by {' and '.join(step.group_by)}" if step.group_by else ""
        by += f" per {step.grain}" if step.date_column else ""
        return ", ".join(table.metric_label(m) for m in step.metrics) + by + where
    label = table.metric_label(step.metric)
    if step.op == "compare_groups":
        return f"{label} compared by {step.group_by}{where}"
    words = {"compare_periods": "change of", "trend": "trend of", "anomalies": "unusual periods of",
             "forecast": "forecast of"}  # fmt: skip
    return f"{words[step.op]} {label} per {step.grain}{where}"


def suggestions(table: Table) -> list[str]:
    """Example questions with the real column names of the dataset."""
    measure = _default_measure(table)
    category = next(
        (c for c in table.columns if c.role == "category" and c.dtype == "text" and 1 < c.distinct <= 100), None
    )
    found = ["Summarise this dataset for a business manager."]
    if measure and category:
        found.append(f"Which {category.name} has the highest {measure.name}?")
    if measure and table.dates:
        found += [f"How did {measure.name} change compared with the previous month?", "Are there unusual changes?"]
        found.append(f"Forecast {measure.name} for the next 6 months.")
    if len(table.measures) >= 2:
        found.append(f"Is {table.measures[0].name} related to {table.measures[1].name}?")
    found.append("Are there missing values or duplicate rows?")
    return found[:6]
