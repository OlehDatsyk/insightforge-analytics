"""Reads an uploaded file, detects its columns and writes a typed Parquet file for analysis."""

import itertools
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from app.datasets import infer, profile, readers
from app.errors import DataError

_BATCH = 20_000


@dataclass
class Limits:
    rows: int
    columns: int
    unpacked_bytes: int


@dataclass
class Result:
    rows: int
    duplicate_rows: int
    missing_cells: int
    columns: list[dict[str, Any]]
    info: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def _header(rows: Any, warnings: list[str], limit: int) -> tuple[list[str], Any]:
    first: list[str] | None = next((r for r in rows if any(c.strip() for c in r)), None)
    if first is None:
        raise DataError("The file contains no data.")
    while len(first) > 1 and not first[-1].strip():
        first.pop()
    if len(first) > limit:
        raise DataError(f"The file has {len(first):,} columns. The limit is {limit:,}.")
    cells = [" ".join(c.split())[:120] for c in first]
    numbers = [c for c in cells if c and c.replace(",", "").replace(".", "").replace("-", "").isdigit()]
    if numbers and len(numbers) == len([c for c in cells if c]):
        warnings.append("The first row contains only numbers, so it was treated as data, not as column names.")
        return [f"Column {i + 1}" for i in range(len(cells))], itertools.chain([first], rows)
    names: list[str] = []
    seen: Counter[str] = Counter()
    renamed, unnamed = [], 0
    for position, cell in enumerate(cells, start=1):
        if not cell:
            unnamed += 1
        name = base = cell or f"Column {position}"
        while name.casefold() in seen:
            seen[base.casefold()] += 1
            name = f"{base} ({seen[base.casefold()]})"
        if name != base:
            renamed.append(name)
        seen[name.casefold()] += 1
        names.append(name)
    if renamed:
        warnings.append(f"Repeated column names were numbered: {', '.join(renamed[:5])}.")
    if unnamed:
        warnings.append(f"{unnamed} columns had no name and were numbered.")
    return names, rows


def _load(source: readers.Source, limits: Limits) -> tuple[list[str], pl.DataFrame]:
    warnings = source.warnings
    names, rows = _header(source.rows, warnings, limits.columns)
    width = len(names)
    keys = [f"c{i}" for i in range(width)]
    schema = dict.fromkeys(keys, pl.String)
    frames: list[pl.DataFrame] = []
    total = short = long = cut = 0
    while batch := list(itertools.islice(rows, _BATCH)):
        good: list[list[str]] = []
        for row in batch:
            if not any(cell and not cell.isspace() for cell in row):
                continue
            size = len(row)
            if size < width:
                short += 1
                row = row + [""] * (width - size)
            elif size > width:
                if any(cell.strip() for cell in row[width:]):
                    long += 1
                row = row[:width]
            if any(len(cell) > readers.MAX_CELL_CHARS for cell in row):
                cut += 1
                row = [cell[: readers.MAX_CELL_CHARS] for cell in row]
            good.append(row)
        total += len(good)
        if total > limits.rows:
            raise DataError(f"The file has more than {limits.rows:,} rows, which is the limit.", 413)
        if good:
            frames.append(pl.DataFrame(good, schema=schema, orient="row"))
    if not total:
        raise DataError("The file has column names but no data rows.")
    if short:
        warnings.append(f"{short:,} rows had fewer cells than the header; the rest was left empty.")
    if long:
        warnings.append(f"{long:,} rows had more cells than the header; the extra cells were ignored.")
    if cut:
        warnings.append(f"{cut:,} rows had very long texts, which were shortened.")
    return names, pl.concat(frames, rechunk=True)


def ingest(path: Path, kind: str, target: Path, options: dict[str, Any], limits: Limits) -> Result:
    source = readers.open_source(path, kind, options.get("sheet"), options.get("encoding"), limits.unpacked_bytes)
    names, frame = _load(source, limits)
    warnings = source.warnings
    overrides: dict[str, dict[str, str]] = options.get("columns", {})

    columns: list[dict[str, Any]] = []
    for position, name in enumerate(names):
        key = f"c{position}"
        chosen = overrides.get(name, {})
        converted = infer.convert(frame[key], chosen.get("type"), chosen.get("date_order"))
        values = converted.values.alias(key)
        frame = frame.with_columns(values)
        filled = values.len() - values.null_count()
        distinct = values.drop_nulls().n_unique()
        if converted.invalid:
            shown = ", ".join(f"“{e}”" for e in converted.examples)
            warnings.append(
                f"{name}: {converted.invalid:,} values are not a valid {converted.dtype} and count as missing "
                f"(for example {shown})."
            )
        if converted.notes:
            warnings.append(f"{name}: {'; '.join(converted.notes)}.")
        columns.append(
            {
                "position": position,
                "name": name,
                "dtype": converted.dtype,
                "role": profile.role_of(name, converted.dtype, distinct, filled),
                "decimals": converted.decimals,
                "missing": values.null_count(),
                "invalid": converted.invalid,
                "distinct": distinct,
                "profile": profile.column_profile(values, converted.dtype, converted.decimals),
            }
        )
    frame.write_parquet(target, compression="zstd", row_group_size=100_000)
    return Result(
        rows=frame.height,
        duplicate_rows=frame.height - frame.n_unique(),
        missing_cells=sum(c["missing"] for c in columns),
        columns=columns,
        info=source.info,
        warnings=warnings[:100],
    )
