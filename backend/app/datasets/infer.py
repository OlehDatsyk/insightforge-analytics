"""Detects the type of each text column and converts it. A value that does not fit becomes missing
and is counted, so nothing is guessed silently."""

import re
from dataclasses import dataclass, field
from typing import Any

import polars as pl

TYPES = ("integer", "decimal", "boolean", "date", "datetime", "text")
# A column is numeric, a date or true/false if at least this share of its values fits.
THRESHOLD = 0.95
_EMPTY = {"", "null", "#n/a", "#div/0!", "#value!", "#ref!", "#name?", "#num!", "#null!"}
# In a text column these can be real values ("NA" for North America), so there they are kept.
_EMPTY_TYPED = _EMPTY | {"na", "n/a", "nan", "none", "nil", "-", "--", "?"}
_TRUE, _FALSE = {"true", "yes", "y"}, {"false", "no", "n"}

_DATE_FORMATS = [
    ("%Y-%m-%d", r"\d{4}-\d{1,2}-\d{1,2}"),
    ("%Y/%m/%d", r"\d{4}/\d{1,2}/\d{1,2}"),
    ("%Y%m%d", r"(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"),
    ("%d %b %Y", r"\d{1,2} [A-Za-z]{3} \d{4}"),
    ("%d-%b-%Y", r"\d{1,2}-[A-Za-z]{3}-\d{4}"),
    ("%d %B %Y", r"\d{1,2} [A-Za-z]{3,9} \d{4}"),
    ("%b %d, %Y", r"[A-Za-z]{3} \d{1,2}, \d{4}"),
    ("%B %d, %Y", r"[A-Za-z]{3,9} \d{1,2}, \d{4}"),
]
_MONTH_FORMATS = [
    ("%Y-%m-%d", r"\d{4}-(?:0[1-9]|1[0-2])", "{}-01"),
    ("%d %b %Y", r"[A-Za-z]{3} \d{4}", "01 {}"),
    ("%d %B %Y", r"[A-Za-z]{3,9} \d{4}", "01 {}"),
]
_SLASHED = re.compile(r"^\d{1,2}([/.\-])\d{1,2}\1\d{4}")
_TIME = r"[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
_ZONE = r"(?:Z|[+-]\d{2}:?\d{2})"
_MAX_INT = 2**63 - 1


@dataclass
class Converted:
    values: pl.Series
    dtype: str
    invalid: int = 0
    decimals: int | None = None
    examples: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _blank(s: pl.Series, tokens: set[str]) -> pl.Series:
    lowered = s.str.to_lowercase()
    return s.to_frame("v").select(pl.when(lowered.is_in(list(tokens))).then(None).otherwise(pl.col("v"))).to_series()


def _finish(text: pl.Series, values: pl.Series, dtype: str, **extra: Any) -> Converted:
    bad = text.is_not_null() & values.is_null()
    count = int(bad.sum())
    examples = text.filter(bad).unique(maintain_order=True).head(3).to_list() if count else []
    return Converted(values, dtype, count, examples=[e[:40] for e in examples], **extra)


# ---------------------------------------------------------------- numbers


def _number_text(text: pl.Series, decimal_comma: bool) -> pl.Series:
    """Removes currency signs, thousands separators and percent signs: "(1,234.50)" is -1234.50."""
    t = text.str.strip_chars().str.replace_all(r"[\s\u00a0\u202f']", "")
    negative = t.str.contains(r"^\(.*\)$")
    t = t.str.replace_all(r"[()]", "").str.replace(r"\u2212", "-")
    t = t.str.replace(r"^([+-]?)(?:US\$|[$€£¥₴₹]|USD|EUR|GBP|UAH)", "$1", literal=False)
    t = t.str.replace(r"(?:[€£¥₴₹$]|USD|EUR|GBP|UAH)$", "")
    if decimal_comma:
        grouped = r"^[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?%?$"
        plain = r"^[+-]?\d+(?:,\d+)?%?$"
        ok = t.str.contains(grouped) | t.str.contains(plain)
        t = t.str.replace_all(".", "", literal=True).str.replace(",", ".", literal=True)
    else:
        grouped = r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?%?$"
        plain = r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d{1,3})?%?$"
        ok = t.str.contains(grouped) | t.str.contains(plain)
        t = t.str.replace_all(",", "", literal=True)
    frame = pl.DataFrame({"t": t, "ok": ok, "neg": negative})
    return frame.select(
        pl.when(pl.col("ok"))
        .then(pl.when(pl.col("neg")).then("-" + pl.col("t").str.strip_chars_start("+-")).otherwise(pl.col("t")))
        .otherwise(None)
        .alias("t")
    ).to_series()


def _numbers(text: pl.Series) -> Converted | None:
    """Tries both decimal conventions and keeps the one that fits more values."""
    filled = text.drop_nulls()
    best: pl.Series | None = None
    best_count, comma_used = 0, False
    for decimal_comma in (False, True):
        candidate = _number_text(text, decimal_comma)
        count = candidate.len() - candidate.null_count()
        if count > best_count:
            best, best_count, comma_used = candidate, count, decimal_comma
    if best is None or not filled.len():
        return None
    notes = []
    if comma_used:
        notes.append("a comma was read as the decimal separator")
    percent = best.str.ends_with("%")
    percent_count = int(percent.sum() or 0)
    if percent_count:
        # 12% and 12 in one column would mean different things, so only a uniform column is converted.
        if percent_count < best_count:
            return None
        notes.append("percent values are stored as percentage points (12% is 12)")
        best = best.str.strip_chars_end("%")
    cleaned = best.str.strip_chars_start("+")
    fraction = cleaned.str.extract(r"\.(\d*?)0*$", 1).str.len_chars()
    exponent = bool(cleaned.str.contains(r"[eE]").any())
    decimals = int(fraction.max() or 0)  # type: ignore[arg-type]
    if not exponent and not decimals:
        whole = cleaned.str.replace(r"\.0*$", "")
        integers = whole.cast(pl.Int64, strict=False)
        if integers.null_count() == best.null_count():
            return _finish(text, integers, "integer", decimals=0, notes=notes)
        notes.append("some whole numbers are too long to keep every digit and were rounded")
    floats = cleaned.cast(pl.Float64, strict=False)
    floats = floats.to_frame("v").select(pl.when(pl.col("v").is_finite()).then(pl.col("v"))).to_series()
    # Sums are exact when every value fits a whole number of 10^-decimals units below 2^53.
    largest = floats.abs().max() or 0
    exact = not exponent and decimals <= 6 and float(largest) * 10**decimals < 2**53  # type: ignore[arg-type]
    return _finish(text, floats, "decimal", decimals=decimals if exact else None, notes=notes)


# ---------------------------------------------------------------- dates


def _order(text: pl.Series) -> tuple[str, bool]:
    """Day or month first? Returns the order and whether the values prove it."""
    parts = text.str.extract_groups(r"^(?<a>\d{1,2})[/.\-](?<b>\d{1,2})[/.\-]\d{4}")
    first = parts.struct.field("a").cast(pl.Int32, strict=False).max()
    second = parts.struct.field("b").cast(pl.Int32, strict=False).max()
    if first is not None and int(first) > 12:  # type: ignore[arg-type]
        return "dmy", True
    if second is not None and int(second) > 12:  # type: ignore[arg-type]
        return "mdy", True
    dotted = bool(text.str.contains(r"^\d{1,2}\.").any())
    return ("dmy" if dotted else "mdy"), False


def _dates(text: pl.Series, order: str | None) -> Converted | None:
    filled = text.drop_nulls()
    if not filled.len():
        return None
    formats = [(f, rx, "{}") for f, rx in _DATE_FORMATS] + _MONTH_FORMATS
    notes: list[str] = []
    slashed = [v for v in filled.head(200).to_list() if _SLASHED.match(v)]
    if slashed:
        found, proven = _order(filled)
        used = order or found
        if not proven and not order:
            shown = "month/day" if used == "mdy" else "day.month"
            notes.append(f"dates such as {slashed[0][:10]} are ambiguous and were read as {shown}")
        for separator in "/.-":
            fmt = f"%m{separator}%d{separator}%Y" if used == "mdy" else f"%d{separator}%m{separator}%Y"
            formats.append((fmt, rf"\d{{1,2}}{re.escape(separator)}\d{{1,2}}{re.escape(separator)}\d{{4}}", "{}"))

    frame = pl.DataFrame({"v": text})
    has_time = bool(filled.str.contains(_TIME).any())
    if not has_time:
        parsed = [
            pl.when(pl.col("v").str.contains(f"^{rx}$")).then(
                pl.format(wrap, pl.col("v")).str.to_date(fmt, strict=False)
            )
            for fmt, rx, wrap in formats
        ]
        values = frame.select(pl.coalesce(parsed).alias("d")).to_series()
        values = _plausible(values)
        return _finish(text, values, "date", notes=notes) if values.len() > values.null_count() else None

    zoned = int(filled.str.contains(f"{_TIME}{_ZONE}$").sum())
    if zoned:
        notes.append("times with a time zone were converted to UTC")
        if zoned < filled.len():
            notes.append("times without a time zone were taken as UTC")
    split = frame.select(
        pl.col("v").str.replace(rf"{_TIME}(?:{_ZONE})?$", "").alias("day"),
        pl.col("v").str.extract(rf"[ T](\d{{1,2}}:\d{{2}}(?::\d{{2}})?)(?:\.\d+)?(?:{_ZONE})?$", 1).alias("time"),
        pl.col("v").str.extract(r"([+-]\d{2}:?\d{2})$", 1).str.replace(":", "").alias("zone"),
    ).with_columns(pl.col("time").str.split(":").alias("hms"))
    day = pl.coalesce(
        [
            pl.when(pl.col("day").str.contains(f"^{rx}$")).then(
                pl.format(wrap, pl.col("day")).str.to_date(fmt, strict=False)
            )
            for fmt, rx, wrap in formats
        ]
    )

    def part(index: int) -> pl.Expr:
        return pl.col("hms").list.get(index, null_on_oob=True).cast(pl.Int32, strict=False)

    hours, minutes, seconds = part(0).fill_null(0), part(1).fill_null(0), part(2).fill_null(0)
    valid = (hours <= 23) & (minutes <= 59) & (seconds <= 59)
    zone_text = pl.when(pl.col("time").is_not_null()).then(pl.col("zone"))
    offset = (
        zone_text.str.slice(1, 2).cast(pl.Int32, strict=False) * 60
        + zone_text.str.slice(3, 2).cast(pl.Int32, strict=False)
    ) * pl.when(zone_text.str.starts_with("-")).then(-1).otherwise(1)
    values = split.select(
        pl.when(valid).then(
            day.cast(pl.Datetime("us"))
            + pl.duration(hours=hours, minutes=minutes, seconds=seconds)
            - pl.duration(minutes=offset.fill_null(0))
        )
    ).to_series()
    values = _plausible(values)
    return _finish(text, values, "datetime", notes=notes) if values.len() > values.null_count() else None


def _plausible(values: pl.Series) -> pl.Series:
    """Years outside 1000-2999 are typing errors such as 0205."""
    return (
        values.to_frame("d").select(pl.when(pl.col("d").dt.year().is_between(1000, 2999)).then(pl.col("d"))).to_series()
    )


# ---------------------------------------------------------------- choice


def _booleans(text: pl.Series) -> Converted:
    low = text.str.to_lowercase()
    values = pl.DataFrame({"v": low}).select(
        pl.when(pl.col("v").is_in(list(_TRUE | {"1"})))
        .then(True)
        .when(pl.col("v").is_in(list(_FALSE | {"0"})))
        .then(False)
    )
    return _finish(text, values.to_series(), "boolean")


def convert(raw: pl.Series, override: str | None = None, date_order: str | None = None) -> Converted:
    """Detects the type, or applies the one the user chose."""
    stripped = raw.str.strip_chars()
    as_text = _blank(stripped, _EMPTY)
    if override == "text":
        return Converted(as_text, "text")
    typed = _blank(stripped, _EMPTY_TYPED)
    filled = typed.drop_nulls()
    total = filled.len()

    if override in ("integer", "decimal"):
        numbers = _numbers(typed)
        if numbers is None:
            return _finish(typed, pl.Series([None] * raw.len(), dtype=pl.Float64), "decimal")
        if override == "decimal" and numbers.dtype == "integer":
            numbers.values, numbers.dtype = numbers.values.cast(pl.Float64), "decimal"
        return numbers
    if override == "boolean":
        return _booleans(typed)
    if override in ("date", "datetime"):
        years = (
            typed.to_frame("v")
            .select(pl.when(pl.col("v").str.contains(r"^\d{4}$")).then(pl.col("v") + "-01-01").otherwise(pl.col("v")))
            .to_series()
        )
        dates = _dates(years, date_order)
        if dates is None:
            return _finish(typed, pl.Series([None] * raw.len(), dtype=pl.Date), "date")
        if override == "date" and dates.dtype == "datetime":
            dates.values, dates.dtype = dates.values.dt.date(), "date"
        return dates

    if not total:
        return Converted(as_text, "text")
    sample = filled.head(1000)

    # "00123" is a code, not the number 123.
    if bool(filled.str.contains(r"^0\d+$").any()):
        eight = filled.str.contains(r"^\d{8}$").all()
        if not eight:
            return Converted(as_text, "text")
    if sample.str.contains(r"\d").mean() or 0:
        dates = _dates(typed, date_order)
        if dates is not None and dates.invalid <= total * (1 - THRESHOLD):
            return dates
        numbers = _numbers(typed)
        if numbers is not None and numbers.invalid <= total * (1 - THRESHOLD):
            return numbers
    if filled.str.to_lowercase().is_in(list(_TRUE | _FALSE)).all():
        return _booleans(typed)
    return Converted(as_text, "text")
