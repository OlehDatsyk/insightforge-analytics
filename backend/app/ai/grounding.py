"""Checks AI texts against the calculated results.

Every number in a sentence must appear in the results, allowing for rounding. A sentence with any other
number is removed, so a generated text can never replace or contradict a calculated value.
"""

import math
import re
from typing import Any

_NUMBER = re.compile(
    r"(?<![\w.,])[-−+]?(?:[$€£¥₴]\s?)?\d+(?:[,\u202f\u00a0 ]\d{3})*(?:\.\d+)?"
    r"(?:\s?(?:%|percent\b|per cent\b|thousand\b|million\b|billion\b|bn\b|[kKmMbB]\b))?"
)
_SCALE = {
    "k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9,
}  # fmt: skip
_WORDS = {
    "half": 50, "doubled": 100, "tripled": 200, "halved": 50, "twice": 2, "double": 2, "triple": 3,
}  # fmt: skip


def allowed_numbers(results: list[dict[str, Any]], question: str = "") -> set[float]:
    """All numbers a text may use: values, and numbers inside labels such as "Q1 2025"."""
    found: set[float] = set()

    def visit(value: Any) -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, int | float):
            if math.isfinite(value):
                found.add(float(value))
        elif isinstance(value, str):
            for match in re.finditer(r"\d+(?:,\d{3})*(?:\.\d+)?", value):
                found.add(float(match[0].replace(",", "")))
        elif isinstance(value, dict):
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    for result in results:
        for key in ("title", "facts", "table", "extra_table", "observations", "limitations", "filters", "method"):
            visit(result.get(key))
        visit([result.get("rows_used"), result.get("rows_total")])
    visit(question)
    return found


def _parse(text: str) -> tuple[float, float, bool]:
    """Value, tolerance from its rounding, and whether it carries a unit."""
    clean = re.sub(r"[$€£¥₴\s\u202f\u00a0,+]", "", text).replace("−", "-").lower()
    number = re.match(r"-?\d+(?:\.(\d+))?", clean)
    if not number:
        return math.nan, 0, True
    unit = clean[number.end() :]
    decimals = len(number[1] or "")
    scale = _SCALE.get(unit, 1.0)
    return (
        float(number[0]) * scale,
        0.5 * 10**-decimals * scale * 1.0001,
        bool(unit) or bool(re.search(r"[$€£¥₴]", text)),
    )


def unsupported(text: str, allowed: set[float]) -> list[str]:
    """The numbers in a text that the results do not contain."""
    bad = []
    for match in _NUMBER.finditer(text):
        value, tolerance, unit = _parse(match[0])
        if math.isnan(value):
            bad.append(match[0])
            continue
        small_count = not unit and value.is_integer() and 0 <= value <= 3  # "the first 3 months"
        size = abs(value)
        # The sign is usually put in words ("fell by 12%"), so sizes are compared.
        if not small_count and not any(abs(abs(a) - size) <= tolerance for a in allowed):
            bad.append(match[0].strip())
    for word, number in _WORDS.items():
        if re.search(rf"\b{word}\b", text, re.IGNORECASE) and not any(
            abs(abs(a) - number) <= max(1.0, number * 0.05) for a in allowed
        ):
            bad.append(word)
    return bad


def keep_supported(text: str, allowed: set[float]) -> tuple[str, int]:
    """Removes sentences with unsupported numbers. Returns the rest and how many were removed."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-ÞА-ЯІЇЄҐ0-9“\"'])", text.strip())
    good = [s for s in sentences if s and not unsupported(s, allowed)]
    return " ".join(good), len([s for s in sentences if s]) - len(good)
