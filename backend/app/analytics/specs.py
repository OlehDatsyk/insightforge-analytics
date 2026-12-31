"""The complete list of operations the engine accepts.

The user interface, saved charts, reports and the AI planner all go through these models. There is no
field for code or SQL, unknown fields are rejected, and column names are checked against the dataset.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Name = Annotated[str, Field(min_length=1, max_length=200)]
Grain = Literal["day", "week", "month", "quarter", "year"]
Aggregation = Literal["count", "sum", "mean", "median", "min", "max", "std", "distinct"]
FilterOp = Literal[
    "eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "between", "contains", "is_missing", "not_missing"
]
Scalar = str | int | float | bool
ChartType = Literal["bar", "line", "area", "pie", "scatter", "histogram", "table", "kpi"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=500)


class Filter(Strict):
    column: Name
    op: FilterOp
    values: list[Scalar] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _count(self) -> "Filter":
        needed = {"is_missing": 0, "not_missing": 0, "between": 2, "in": None, "not_in": None}.get(self.op, 1)
        if needed is None:
            if not self.values:
                raise ValueError("choose at least one value for the filter")
        elif len(self.values) != needed:
            raise ValueError(f"this filter needs {needed} value(s)")
        return self


class Metric(Strict):
    """`count` without a column counts rows."""

    agg: Aggregation
    column: Name | None = None

    @model_validator(mode="after")
    def _column(self) -> "Metric":
        if self.column is None and self.agg != "count":
            raise ValueError("choose a column for this calculation")
        return self


Filters = Annotated[list[Filter], Field(default_factory=list, max_length=20)]


class PeriodComparison(Strict):
    date_column: Name
    grain: Grain


class ChartSpec(Strict):
    type: ChartType
    x: Name | None = None
    y: Name | None = None
    grain: Grain | None = None
    series: Name | None = None
    metrics: list[Metric] = Field(default_factory=list, max_length=6)
    columns: list[Name] = Field(default_factory=list, max_length=30)
    filters: Filters
    sort: Literal["x_asc", "x_desc", "value_desc", "value_asc"] | None = None
    limit: int | None = Field(None, ge=1, le=1000)
    bins: int = Field(20, ge=2, le=100)
    stacked: bool = True
    compare: PeriodComparison | None = None

    @model_validator(mode="after")
    def _complete(self) -> "ChartSpec":
        if self.type in ("bar", "line", "area", "pie"):
            if not self.x:
                raise ValueError("choose a column for the categories or the horizontal axis")
            if not self.metrics:
                raise ValueError("choose at least one value to calculate")
            if (self.series or self.type == "pie") and len(self.metrics) > 1:
                raise ValueError("use one value only, with groups or in a pie chart")
            if self.type == "pie" and self.metrics[0].agg not in ("sum", "count"):
                raise ValueError("a pie chart shows parts of a whole, so it needs a sum or a count")
        elif self.type == "scatter" and not (self.x and self.y):
            raise ValueError("choose a column for both axes")
        elif self.type == "histogram" and not self.x:
            raise ValueError("choose a number column")
        elif self.type == "kpi" and len(self.metrics) != 1:
            raise ValueError("choose exactly one value")
        elif self.type == "table" and not (self.columns or (self.x and self.metrics)):
            raise ValueError("choose the columns to show")
        return self


# ---------------------------------------------------------------- analysis operations


class Summary(Strict):
    op: Literal["summary"]
    filters: Filters


class Aggregate(Strict):
    """Totals or averages per group, optionally over time."""

    op: Literal["aggregate"]
    metrics: list[Metric] = Field(min_length=1, max_length=6)
    group_by: list[Name] = Field(default_factory=list, max_length=3)
    date_column: Name | None = None
    grain: Grain | None = None
    filters: Filters
    descending: bool = True
    limit: int = Field(20, ge=1, le=500)


class CompareGroups(Strict):
    op: Literal["compare_groups"]
    group_by: Name
    metric: Metric
    filters: Filters


class ComparePeriods(Strict):
    """The latest complete period against the one before and against the same period a year earlier."""

    op: Literal["compare_periods"]
    date_column: Name
    metric: Metric
    grain: Grain = "month"
    group_by: Name | None = None
    filters: Filters


class Trend(Strict):
    op: Literal["trend"]
    date_column: Name
    metric: Metric
    grain: Grain = "month"
    filters: Filters


class Anomalies(Strict):
    """Unusual periods in a time series."""

    op: Literal["anomalies"]
    date_column: Name
    metric: Metric
    grain: Grain = "month"
    filters: Filters


class Outliers(Strict):
    """Unusual single rows."""

    op: Literal["outliers"]
    column: Name
    method: Literal["iqr", "mad"] = "iqr"
    filters: Filters


class Correlation(Strict):
    op: Literal["correlation"]
    columns: list[Name] = Field(default_factory=list, max_length=12)
    filters: Filters


class Distribution(Strict):
    op: Literal["distribution"]
    column: Name
    bins: int = Field(20, ge=2, le=100)
    filters: Filters


class Quality(Strict):
    """Missing values, invalid values and duplicate rows."""

    op: Literal["quality"]


class Forecast(Strict):
    op: Literal["forecast"]
    date_column: Name
    metric: Metric
    grain: Grain = "month"
    horizon: int = Field(6, ge=1, le=60)
    confidence: Literal[80, 90, 95] = 95
    filters: Filters


Step = Annotated[
    Summary
    | Aggregate
    | CompareGroups
    | ComparePeriods
    | Trend
    | Anomalies
    | Outliers
    | Correlation
    | Distribution
    | Quality
    | Forecast,
    Field(discriminator="op"),
]


class StepRequest(BaseModel):
    """Wrapper that lets FastAPI and tests validate any step."""

    step: Step
