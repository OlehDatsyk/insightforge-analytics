"""Column statistics that are stored with a dataset and shown on its pages."""

import datetime as dt
import math
import re
from typing import Any

import polars as pl

_ID_NAME = re.compile(r"(^|[^a-z])(id|uuid|guid|code|sku|number|no|nr|zip|postcode|phone|index|key)$", re.IGNORECASE)
_YEARISH = re.compile(r"(^|[^a-z])(year|month|day|week|quarter|hour)$", re.IGNORECASE)
_AVERAGED = {
    "rating", "score", "price", "rate", "percent", "percentage", "discount", "temperature", "age", "ratio",
    "satisfaction", "share", "index", "duration", "%",
}  # fmt: skip


def clean(value: Any) -> Any:
    """A JSON-safe value: no NaN, no infinity, ISO dates, 15 significant digits."""
    if isinstance(value, float):
        return float(f"{value:.15g}") if math.isfinite(value) else None
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def name_words(name: str) -> str:
    """ "orderID" and "order_id" both read as "order id"."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return re.sub(r"[_\-.\s]+", " ", spaced).strip().lower()


def averaged_name(name: str) -> bool:
    """Prices, rates and scores are normally averaged; adding them up means nothing."""
    return bool(_AVERAGED & set(re.findall(r"[^\W_]+|%", re.sub(r"s\b", "", name_words(name)))))


def role_of(name: str, dtype: str, distinct: int, filled: int) -> str:
    """How a column is meant to be used: this only picks sensible defaults, never blocks a choice."""
    words = name_words(name)
    if dtype in ("date", "datetime"):
        return "date"
    if dtype in ("integer", "decimal"):
        if dtype == "integer" and (_ID_NAME.search(words) or _YEARISH.search(words)):
            return "identifier" if _ID_NAME.search(words) else "category"
        return "measure"
    if dtype == "text" and filled > 20 and distinct > filled * 0.9:
        return "identifier" if _ID_NAME.search(words) else "text"
    return "category"


def exact_sum(series: pl.Series, decimals: int | None) -> float | int:
    """Integer arithmetic where possible, so cents add up exactly and big totals do not overflow."""
    if series.dtype.is_integer():
        return int(series.cast(pl.Int128).sum())
    if decimals is not None:
        units = (series * 10**decimals).round(0).cast(pl.Int128).sum()
        return int(units) / 10**decimals
    return float(series.sum())


def numeric_profile(series: pl.Series, decimals: int | None) -> dict[str, Any]:
    filled = series.drop_nulls()
    if not filled.len():
        return {}
    total = exact_sum(filled, decimals)
    result: dict[str, Any] = {
        "sum": total,
        "mean": total / filled.len(),
        "median": filled.median(),
        "std": filled.std(ddof=1) if filled.len() > 1 else None,
        "min": filled.min(),
        "max": filled.max(),
        "q1": filled.quantile(0.25, "linear"),
        "q3": filled.quantile(0.75, "linear"),
        "zeros": int((filled == 0).sum()),
        "negatives": int((filled < 0).sum()),
    }
    return {key: clean(value) for key, value in result.items()}


def histogram(series: pl.Series, bins: int) -> list[dict[str, Any]]:
    """Equal-width bins. Every value is counted once; the last bin includes its upper edge."""
    values = series.drop_nulls().cast(pl.Float64)
    if not values.len():
        return []
    low, high = float(values.min()), float(values.max())  # type: ignore[arg-type]
    if low == high:
        return [{"from": clean(low), "to": clean(high), "count": values.len()}]
    if series.dtype.is_integer() and high - low < bins:
        # One bin per whole number instead of empty gaps between them.
        bins, high = int(high - low) + 1, high + 1
    width = (high - low) / bins
    index = ((values - low) / width).floor().clip(0, bins - 1).cast(pl.Int64)
    counts = dict(index.value_counts().iter_rows())
    return [
        {"from": clean(low + i * width), "to": clean(low + (i + 1) * width), "count": counts.get(i, 0)}
        for i in range(bins)
    ]


def column_profile(series: pl.Series, dtype: str, decimals: int | None) -> dict[str, Any]:
    if dtype in ("integer", "decimal"):
        return numeric_profile(series, decimals) | {"histogram": histogram(series, 20)}
    filled = series.drop_nulls()
    if not filled.len():
        return {}
    if dtype in ("date", "datetime"):
        return {"min": clean(filled.min()), "max": clean(filled.max())}
    counts = filled.value_counts(sort=True).sort(["count", filled.name], descending=[True, False]).head(20)
    return {"top": [{"value": v if isinstance(v, bool) else str(v)[:200], "count": c} for v, c in counts.iter_rows()]}
