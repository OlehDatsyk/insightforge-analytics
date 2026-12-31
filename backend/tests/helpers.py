"""Builds tables for tests through the real ingestion code."""

import csv
import io
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from app.analytics.engine import run_step
from app.analytics.specs import ChartSpec, Step
from app.analytics.table import Column, Table
from app.datasets.ingest import Limits, Result, ingest

LIMITS = Limits(rows=100_000, columns=50, unpacked_bytes=50_000_000)
STEP: TypeAdapter[Any] = TypeAdapter(Step)
SAMPLES = Path(__file__).resolve().parents[2] / "sample-data"


def csv_text(header: list[str], rows: list[list[Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows([["" if v is None else v for v in row] for row in rows])
    return out.getvalue()


def load(tmp: Path, content: str | bytes, name: str = "data.csv", **options: Any) -> tuple[Table, Result]:
    source = tmp / name
    source.write_bytes(content.encode() if isinstance(content, str) else content)
    return load_file(tmp, source, **options)


def load_file(tmp: Path, source: Path, **options: Any) -> tuple[Table, Result]:
    from app.datasets.readers import check_kind

    target = tmp / f"{source.stem}.parquet"
    result = ingest(source, check_kind(source, source.name), target, options, LIMITS)
    columns = [Column(key=f"c{c.pop('position')}", **c) for c in [dict(c) for c in result.columns]]
    return Table("Test data", target, result.rows, columns, result.duplicate_rows), result


def step(table: Table, op: str, **fields: Any) -> dict[str, Any]:
    return run_step(table, STEP.validate_python({"op": op, **fields}))


def chart(table: Table, **fields: Any) -> dict[str, Any]:
    from app.analytics.charts import run_chart

    return run_chart(table, ChartSpec.model_validate(fields))


def facts(result: dict[str, Any]) -> dict[str, Any]:
    return {f["label"]: f["value"] for f in result["facts"]}
