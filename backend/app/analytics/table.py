"""A dataset opened for analysis: columns by their visible names, data read lazily from Parquet."""

import datetime as dt
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from app.analytics.specs import Filter, Metric
from app.datasets.profile import clean
from app.errors import DataError

NUMERIC = ("integer", "decimal")
DATES = ("date", "datetime")
MISSING_LABEL = "(missing)"
AGG_LABELS = {
    "count": "Count of", "sum": "Total", "mean": "Average", "median": "Median", "min": "Lowest",
    "max": "Highest", "std": "Standard deviation of", "distinct": "Distinct values of",
}  # fmt: skip
ADDITIVE = ("sum", "count")
OP_LABELS = {
    "eq": "is", "ne": "is not", "in": "is one of", "not_in": "is not one of", "gt": "is more than",
    "gte": "is at least", "lt": "is less than", "lte": "is at most", "between": "is between",
    "contains": "contains", "is_missing": "is missing", "not_missing": "is not missing",
}  # fmt: skip


@dataclass(frozen=True)
class Column:
    name: str
    key: str
    dtype: str
    role: str
    decimals: int | None = None
    missing: int = 0
    invalid: int = 0
    distinct: int = 0
    profile: dict[str, Any] = field(default_factory=dict)

    @property
    def numeric(self) -> bool:
        return self.dtype in NUMERIC

    @property
    def is_date(self) -> bool:
        return self.dtype in DATES


@dataclass
class Table:
    name: str
    path: Path
    rows: int
    columns: list[Column]
    duplicate_rows: int = 0

    def __post_init__(self) -> None:
        self._by_name = {c.name: c for c in self.columns}

    def scan(self) -> pl.LazyFrame:
        return pl.scan_parquet(self.path)

    def col(self, name: str, *, need: str | None = None) -> Column:
        column = self._by_name.get(name)
        if column is None:
            raise DataError(f"The dataset has no column named “{name}”.")
        if need == "number" and not column.numeric:
            raise DataError(f"“{name}” is a {column.dtype} column. A number column is needed here.")
        if need == "date" and not column.is_date:
            raise DataError(f"“{name}” is a {column.dtype} column. A date column is needed here.")
        return column

    @property
    def measures(self) -> list[Column]:
        return [c for c in self.columns if c.numeric and c.role == "measure" and c.distinct > 0]

    @property
    def dates(self) -> list[Column]:
        return [c for c in self.columns if c.is_date and c.distinct > 0]

    # ------------------------------------------------------------ filters

    def filtered(self, filters: list[Filter]) -> pl.LazyFrame:
        frame = self.scan()
        for item in filters:
            frame = frame.filter(self._condition(item))
        return frame

    def _condition(self, item: Filter) -> pl.Expr:
        column = self.col(item.column)
        expr = pl.col(column.key)
        if item.op == "is_missing":
            return expr.is_null()
        if item.op == "not_missing":
            return expr.is_not_null()
        if item.op == "contains":
            if column.dtype != "text":
                raise DataError(f"“{item.column}” is not a text column, so “contains” cannot be used.")
            needle = str(item.values[0]).lower()
            return expr.str.to_lowercase().str.contains(needle, literal=True).fill_null(False)
        if item.op in ("gt", "gte", "lt", "lte", "between") and column.dtype in ("text", "boolean"):
            raise DataError(f"“{item.column}” is a {column.dtype} column and has no order to compare.")
        values = [self._value(column, v) for v in item.values]
        # A plain day compared with a time stamp means the whole day.
        if column.dtype == "datetime" and all(type(v) is dt.date for v in values):
            expr = expr.dt.date()
        if item.op == "in":
            return expr.is_in(values).fill_null(False)
        if item.op == "not_in":
            return ~expr.is_in(values).fill_null(False)
        if item.op == "between":
            low, high = values
            if low > high:
                raise DataError(f"The filter on “{item.column}” starts after it ends.")
            return expr.is_between(pl.lit(low), pl.lit(high)).fill_null(False)
        value = pl.lit(values[0])
        if item.op == "eq":
            return expr.eq(value).fill_null(False)
        if item.op == "ne":
            return expr.ne(value).fill_null(True)
        compare = {"gt": expr.gt, "gte": expr.ge, "lt": expr.lt, "lte": expr.le}[item.op]
        return compare(value).fill_null(False)

    @staticmethod
    def _value(column: Column, value: Any) -> Any:
        problem = DataError(f"“{value}” is not a valid value for the {column.dtype} column “{column.name}”.")
        if column.dtype == "text":
            return str(value)
        if column.dtype == "boolean":
            answer = {"true": True, "false": False}.get(str(value).lower())
            if answer is None:
                raise problem
            return answer
        if column.is_date:
            text = str(value).strip().replace("T", " ")
            try:
                return dt.date.fromisoformat(text) if len(text) <= 10 else dt.datetime.fromisoformat(text)
            except ValueError:
                raise problem from None
        if isinstance(value, bool):
            raise problem
        try:
            if isinstance(value, str):
                value = value.strip()
                value = int(value) if value.lstrip("+-").isdigit() else float(value)
        except ValueError:
            raise problem from None
        if (isinstance(value, float) and not math.isfinite(value)) or abs(value) > 2**63 - 1:
            raise problem
        return value

    def describe_filters(self, filters: list[Filter]) -> str:
        parts = []
        for f in filters:
            joined = (" and " if f.op == "between" else ", ").join(str(v) for v in f.values[:5])
            more = f" and {len(f.values) - 5} more" if len(f.values) > 5 else ""
            parts.append(f"{f.column} {OP_LABELS[f.op]} {joined}{more}".strip())
        return "; ".join(parts)

    # ------------------------------------------------------------ metrics

    def metric_label(self, metric: Metric) -> str:
        if metric.column is None:
            return "Number of rows"
        return f"{AGG_LABELS[metric.agg]} {metric.column}"

    def metric_kind(self, metric: Metric) -> str:
        if metric.agg in ("count", "distinct"):
            return "integer"
        column = self.col(metric.column or "")
        if column.is_date:
            return "date"
        return "integer" if column.dtype == "integer" and metric.agg in ("sum", "min", "max") else "number"

    def metric_expr(self, metric: Metric) -> pl.Expr:
        """The value still has to go through `metric_value`, which undoes the exact-sum scaling."""
        if metric.column is None:
            return pl.len()
        needs_number = metric.agg in ("sum", "mean", "median", "std")
        column = self.col(metric.column, need="number" if needs_number else None)
        expr = pl.col(column.key)
        if metric.agg in ("min", "max") and column.dtype in ("text", "boolean"):
            raise DataError(f"“{metric.column}” is a {column.dtype} column and has no lowest or highest value.")
        if metric.agg == "count":
            return expr.count()
        if metric.agg == "distinct":
            return expr.drop_nulls().n_unique()
        if metric.agg == "sum":
            units = expr
            if column.dtype == "integer":
                units = expr.cast(pl.Int128)
            elif column.decimals is not None:
                units = (expr * 10**column.decimals).round(0).cast(pl.Int128)
            # The sum of no values at all is "no value", not zero.
            return pl.when(expr.count() > 0).then(units.sum())
        return {
            "mean": expr.mean, "median": expr.median, "min": expr.min, "max": expr.max,
            "std": lambda: expr.std(ddof=1),
        }[metric.agg]()  # fmt: skip

    def metric_value(self, metric: Metric, raw: Any) -> Any:
        if raw is None:
            return None
        if metric.agg == "sum" and metric.column:
            column = self.col(metric.column)
            if column.dtype == "decimal" and column.decimals is not None:
                return clean(int(raw) / 10**column.decimals)
            if column.dtype == "integer":
                return int(raw)
        return clean(raw)


def collect(frame: pl.LazyFrame) -> pl.DataFrame:
    try:
        return frame.collect()
    except pl.exceptions.PolarsError:
        raise DataError("This calculation is not possible with these columns.") from None


def bucket(column: Column, grain: str) -> pl.Expr:
    """The first day of the period. Weeks start on Monday (ISO 8601)."""
    every = {"day": "1d", "week": "1w", "month": "1mo", "quarter": "1q", "year": "1y"}[grain]
    expr = pl.col(column.key)
    if column.dtype == "datetime":
        expr = expr.dt.date()
    return expr.dt.truncate(every)


def next_period(day: dt.date, grain: str) -> dt.date:
    if grain == "day":
        return day + dt.timedelta(days=1)
    if grain == "week":
        return day + dt.timedelta(days=7)
    months = {"month": 1, "quarter": 3, "year": 12}[grain]
    index = day.year * 12 + day.month - 1 + months
    return dt.date(index // 12, index % 12 + 1, 1)


def period_label(day: dt.date, grain: str) -> str:
    if grain == "year":
        return str(day.year)
    if grain == "quarter":
        return f"Q{(day.month - 1) // 3 + 1} {day.year}"
    if grain == "month":
        return f"{day:%b %Y}"
    label = f"{day.day} {day:%b %Y}"
    return f"Week of {label}" if grain == "week" else label


def category_label(value: Any) -> str:
    if value is None:
        return MISSING_LABEL
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(clean(value))
