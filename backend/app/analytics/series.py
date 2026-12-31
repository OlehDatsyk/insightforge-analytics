"""A metric per day, week, month, quarter or year, with gaps and unfinished periods handled openly."""

import datetime as dt
from dataclasses import dataclass, field

import polars as pl

from app.analytics.specs import Metric
from app.analytics.table import ADDITIVE, Table, bucket, collect, next_period, period_label
from app.errors import DataError

MAX_PERIODS = 5_000
DAYS = {"day": 1, "week": 7, "month": 30, "quarter": 91, "year": 365}


@dataclass
class Period:
    start: dt.date
    value: float | int | None
    rows: int
    first: dt.date | None = None
    last: dt.date | None = None


@dataclass
class Series:
    grain: str
    periods: list[Period]
    notes: list[str] = field(default_factory=list)
    first_partial: bool = False
    last_partial: bool = False

    def complete(self) -> tuple[list[Period], list[str]]:
        """Leaves out a first or last period that the data covers only partly."""
        periods, notes = list(self.periods), list(self.notes)
        if self.last_partial and len(periods) > 1:
            left = periods.pop()
            notes.append(
                f"{period_label(left.start, self.grain)} seems incomplete (data ends on {left.last}) and is left out."
            )
        if self.first_partial and len(periods) > 1:
            left = periods.pop(0)
            notes.append(
                f"{period_label(left.start, self.grain)} seems incomplete (data starts on {left.first}) "
                "and is left out."
            )
        return periods, notes


def load_series(table: Table, frame: pl.LazyFrame, date_column: str, metric: Metric, grain: str) -> Series:
    column = table.col(date_column, need="date")
    if table.metric_kind(metric) == "date":
        raise DataError("Choose a number to follow over time, not a date.")
    day = pl.col(column.key).dt.date() if column.dtype == "datetime" else pl.col(column.key)
    data = collect(
        frame.filter(pl.col(column.key).is_not_null())
        .group_by(bucket(column, grain).alias("p"))
        .agg(
            table.metric_expr(metric).alias("m"),
            pl.len().alias("n"),
            day.min().alias("a"),
            day.max().alias("b"),
        )
        .sort("p")
    )
    missing = int(collect(frame.select(pl.col(column.key).null_count())).item())
    notes = [f"{missing:,} rows without a date in “{column.name}” are not included."] if missing else []
    found = {row[0]: Period(row[0], table.metric_value(metric, row[1]), *row[2:]) for row in data.iter_rows()}
    if not found:
        return Series(grain, [], [*notes, "There are no rows with a date."])
    starts = list(found)
    periods, current = [], starts[0]
    # With no rows, a total or a count really is zero. An average is unknown.
    empty_value = 0 if metric.agg in ADDITIVE else None
    while current <= starts[-1]:
        periods.append(found.get(current) or Period(current, empty_value, 0))
        current = next_period(current, grain)
        if len(periods) > MAX_PERIODS:
            raise DataError(f"There are too many periods. Choose a longer period than “{grain}”.")
    if gaps := len(periods) - len(found):
        treated = "count as zero" if metric.agg in ADDITIVE else "have no value"
        notes.append(f"{gaps:,} periods without rows {treated}.")
    first_partial, last_partial = _partial(list(found.values()), grain)
    return Series(grain, periods, notes, first_partial, last_partial)


def _partial(periods: list[Period], grain: str) -> tuple[bool, bool]:
    """Compares how much of the first and last period the data covers with the periods in between."""
    if grain == "day" or len(periods) < 4:
        return False, False
    slack = max(1, DAYS[grain] // 10)
    ends = [(p.last - p.start).days for p in periods if p.last]
    starts = [(p.first - p.start).days for p in periods if p.first]
    return starts[0] > max(starts[1:-1]) + slack, ends[-1] < min(ends[1:-1]) - slack
