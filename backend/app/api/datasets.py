"""Uploading, reading, analysing and exporting datasets."""

import hashlib
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote

import polars as pl
from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app import security, storage
from app.analytics.charts import chart_csv, run_chart
from app.analytics.engine import run_step
from app.analytics.specs import ChartSpec
from app.analytics.table import Table, category_label, collect
from app.api import schemas as sc
from app.audit import record
from app.config import ROOT, get_settings
from app.datasets.profile import clean
from app.datasets.readers import check_kind
from app.db import session_factory
from app.deps import Analyst, Db, Member, Viewer, analysis_slot, open_table
from app.errors import AppError, DataError
from app.exports import attachment, csv_response
from app.jobs import queue
from app.models import AnalysisSession, Chart, Dataset

router = APIRouter(prefix="/api/workspaces/{workspace_id}/datasets", tags=["datasets"])
DEMO_FILE = ROOT / "sample-data" / "demo-retail-sales.csv"
KEEP_ANALYSES = 200


def _limits(db: Session, workspace_id: uuid.UUID, extra: int) -> None:
    settings = get_settings()
    count, used = db.execute(
        select(func.count(), func.coalesce(func.sum(Dataset.size_bytes), 0)).where(Dataset.workspace_id == workspace_id)
    ).one()
    if count >= settings.max_datasets:
        raise AppError(f"A workspace can hold {settings.max_datasets} datasets. Delete one first.", 409)
    if used + extra > settings.max_workspace_mb * 1024 * 1024:
        raise AppError(f"The workspace storage of {settings.max_workspace_mb} MB is full. Delete a dataset first.", 409)


def _register(me: Member, path: Path, filename: str, sha256: str, demo: bool = False) -> sc.DatasetOut:
    """Checks a finished upload, stores it and queues the processing."""
    kind = check_kind(path, filename)
    size = path.stat().st_size
    dataset = Dataset(
        id=uuid.uuid4(), workspace_id=me.workspace_id, created_by=me.user.id, is_demo=demo,
        name=Path(filename).stem[:200] or "Dataset", original_filename=filename[:255], file_kind=kind,
        size_bytes=size, sha256=sha256, source_key="",
    )  # fmt: skip
    if demo:
        dataset.name = "Demo: retail sales (synthetic)"
        dataset.description = "Generated example data. No real company or customer is behind it."
    dataset.source_key = storage.new_key(me.workspace_id, dataset.id, kind)
    with session_factory()() as db:
        _limits(db, me.workspace_id, size)
    storage.save(path, dataset.source_key)
    try:
        with session_factory()() as db:
            db.add(dataset)
            db.flush()
            queue.enqueue(db, me.workspace_id, "ingest", dataset.id)
            record(db, "dataset.uploaded", me.workspace_id, me.user.id, dataset.name)
            db.commit()
    except Exception:
        storage.delete_files(dataset.source_key)
        raise
    return sc.DatasetOut.model_validate(dataset)


def _file_name(request: Request) -> str:
    """The name is only shown and used for the extension. Files are stored under generated names."""
    name = unquote(request.headers.get("x-file-name", "")).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable()).strip()
    if not name:
        raise DataError("The file has no name.")
    return name[-255:]


@router.post("/upload", status_code=201)
async def upload(request: Request, me: Analyst, db: Db) -> sc.DatasetOut:
    """The request body is the file itself; its name is in the X-File-Name header (URL-encoded)."""
    settings = get_settings()
    # A slow upload must not hold one of the few database connections.
    db.expunge_all()
    await run_in_threadpool(db.rollback)
    await run_in_threadpool(security.check_rate, "upload", str(me.user.id), 60, 3600)
    filename = _file_name(request)
    if Path(filename).suffix.lower() not in (".csv", ".xlsx", ".xls"):
        raise DataError("This file type is not supported. Upload a CSV, XLSX or XLS file.", 415)
    too_big = DataError(f"The file is larger than {settings.max_upload_mb} MB, which is the limit.", 413)
    if int(request.headers.get("content-length") or 0) > settings.max_upload_bytes:
        raise too_big
    path = storage.temp_dir() / f"{uuid.uuid4().hex}.upload"
    digest, size = hashlib.sha256(), 0
    try:
        with path.open("wb") as file:
            async for data in request.stream():
                size += len(data)
                if size > settings.max_upload_bytes:
                    raise too_big
                digest.update(data)
                await run_in_threadpool(file.write, data)
        result = await run_in_threadpool(_register, me, path, filename, digest.hexdigest())
    finally:
        path.unlink(missing_ok=True)
    _wake(request)
    return result


def _wake(request: Request) -> None:
    worker = getattr(request.app.state, "worker", None)
    if worker:
        worker.wake.set()


@router.post("/demo", status_code=201)
def add_demo(request: Request, me: Analyst) -> sc.DatasetOut:
    security.check_rate("upload", str(me.user.id), 60, 3600)
    data = DEMO_FILE.read_bytes()
    path = storage.temp_dir() / f"{uuid.uuid4().hex}.upload"
    try:
        path.write_bytes(data)
        result = _register(me, path, DEMO_FILE.name, hashlib.sha256(data).hexdigest(), demo=True)
    finally:
        path.unlink(missing_ok=True)
    _wake(request)
    return result


@router.get("")
def list_datasets(
    me: Viewer,
    db: Db,
    search: Annotated[str, Query(max_length=100)] = "",
    status: Annotated[str, Query(pattern="^(|queued|processing|ready|failed)$")] = "",
    sort: Annotated[str, Query(pattern="^(newest|name|size|rows)$")] = "newest",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> sc.DatasetPage:
    mine = Dataset.workspace_id == me.workspace_id
    query = select(Dataset).where(mine)
    if search:
        query = query.where(Dataset.name.icontains(search, autoescape=True))
    if status:
        query = query.where(Dataset.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = {
        "newest": Dataset.created_at.desc(), "name": func.lower(Dataset.name), "size": Dataset.size_bytes.desc(),
        "rows": func.coalesce(Dataset.row_count, 0).desc(),
    }[sort]  # fmt: skip
    rows = db.scalars(query.order_by(order, Dataset.id).offset((page - 1) * page_size).limit(page_size))
    used = db.scalar(select(func.coalesce(func.sum(Dataset.size_bytes), 0)).where(mine)) or 0
    return sc.DatasetPage(
        items=[sc.DatasetOut.model_validate(row) for row in rows], total=total, used_bytes=int(used),
        limit_bytes=get_settings().max_workspace_mb * 1024 * 1024,
    )  # fmt: skip


def _load(me: Member, db: Session, dataset_id: uuid.UUID) -> Dataset:
    return me.get(db, Dataset, dataset_id, "The dataset")


def table_of(me: Member, db: Session, dataset_id: uuid.UUID) -> Table:
    """Authorises the dataset, then gives the database connection back before calculating."""
    table = open_table(_load(me, db, dataset_id))
    db.rollback()
    return table


@router.get("/{dataset_id}")
def get_dataset(dataset_id: uuid.UUID, me: Viewer, db: Db) -> sc.DatasetDetail:
    dataset = _load(me, db, dataset_id)
    charts = db.scalar(select(func.count()).where(Chart.dataset_id == dataset.id)) or 0
    return sc.DatasetDetail(
        **sc.DatasetOut.model_validate(dataset).model_dump(), source_info=dataset.source_info,
        warnings=dataset.warnings, options=dataset.options, chart_count=charts,
        columns=[sc.ColumnOut.model_validate(c) for c in dataset.columns],
    )  # fmt: skip


@router.patch("/{dataset_id}")
def update_dataset(dataset_id: uuid.UUID, body: sc.DatasetPatch, me: Analyst, db: Db) -> sc.DatasetOut:
    dataset = _load(me, db, dataset_id)
    if body.name is not None:
        dataset.name = body.name
    if body.description is not None:
        dataset.description = body.description
    db.commit()
    return sc.DatasetOut.model_validate(dataset)


@router.put("/{dataset_id}/options")
def change_options(
    dataset_id: uuid.UUID, body: sc.DatasetOptions, request: Request, me: Analyst, db: Db
) -> sc.DatasetOut:
    dataset = _load(me, db, dataset_id)
    if dataset.status in ("queued", "processing"):
        raise AppError("The dataset is still being processed. Try again in a moment.", 409)
    if body.sheet is not None and body.sheet not in dataset.source_info.get("sheets", []):
        raise DataError(f"The workbook has no sheet named “{body.sheet}”.")
    dataset.options = body.model_dump(exclude_none=True)
    dataset.status, dataset.error = "queued", None
    queue.enqueue(db, me.workspace_id, "ingest", dataset.id)
    record(db, "dataset.reprocessed", me.workspace_id, me.user.id, dataset.name)
    db.commit()
    _wake(request)
    return sc.DatasetOut.model_validate(dataset)


@router.delete("/{dataset_id}")
def delete_dataset(dataset_id: uuid.UUID, me: Analyst, db: Db) -> sc.Ok:
    dataset = _load(me, db, dataset_id)
    keys = (dataset.source_key, dataset.data_key)
    record(db, "dataset.deleted", me.workspace_id, me.user.id, dataset.name)
    db.execute(delete(Dataset).where(Dataset.id == dataset.id, Dataset.workspace_id == me.workspace_id))
    db.commit()
    storage.delete_files(*keys)
    return sc.Ok()


@router.get("/{dataset_id}/file")
def original_file(dataset_id: uuid.UUID, me: Viewer, db: Db) -> FileResponse:
    dataset = _load(me, db, dataset_id)
    try:
        path = storage.local_path(dataset.source_key)
    except FileNotFoundError:
        raise AppError("The original file is no longer on the server.", 410) from None
    headers = attachment(Path(dataset.original_filename).stem, dataset.file_kind)
    return FileResponse(path, media_type="application/octet-stream", headers=headers)


# ---------------------------------------------------------------- rows


def _cell(value: Any, dtype: str) -> Any:
    if value is None:
        return None
    if dtype == "boolean":
        return category_label(value)
    # JavaScript cannot hold integers above 2^53 exactly, so they are sent as text.
    return str(value) if isinstance(value, int) and abs(value) > 2**53 else clean(value)


@router.post("/{dataset_id}/rows")
def rows(dataset_id: uuid.UUID, body: sc.PreviewIn, me: Viewer, db: Db) -> sc.PreviewOut:
    table = table_of(me, db, dataset_id)
    with analysis_slot():
        frame = table.filtered(body.filters)
        total = int(collect(frame.select(pl.len())).item()) if body.filters else table.rows
        if body.sort:
            frame = frame.sort(
                table.col(body.sort).key, descending=body.descending, nulls_last=True, maintain_order=True
            )
        data = collect(frame.slice((body.page - 1) * body.page_size, body.page_size))
    kinds = [c.dtype for c in table.columns]
    return sc.PreviewOut(
        columns=[{"name": c.name, "dtype": c.dtype} for c in table.columns],
        rows=[[_cell(v, kind) for v, kind in zip(row, kinds, strict=True)] for row in data.iter_rows()],
        total=total, page=body.page, page_size=body.page_size,
    )  # fmt: skip


@router.get("/{dataset_id}/values")
def column_values(
    dataset_id: uuid.UUID,
    me: Viewer,
    db: Db,
    column: Annotated[str, Query(max_length=200)],
    search: Annotated[str, Query(max_length=100)] = "",
) -> sc.ValuesOut:
    """The most frequent values of a column, for filter menus."""
    table = table_of(me, db, dataset_id)
    key = table.col(column).key
    with analysis_slot():
        frame = table.scan().filter(pl.col(key).is_not_null())
        if search:
            text = pl.col(key).cast(pl.String).str.to_lowercase()
            frame = frame.filter(text.str.contains(search.lower(), literal=True))
        data = collect(
            frame.group_by(key).agg(pl.len().alias("n")).sort(["n", key], descending=[True, False]).head(101)
        )
    values = [clean(v) for v in data[key].to_list()]
    return sc.ValuesOut(values=values[:100], more=len(values) > 100)


@router.get("/{dataset_id}/export.csv")
def export_rows(dataset_id: uuid.UUID, me: Viewer, db: Db) -> StreamingResponse:
    """All rows with the detected types, read in portions."""
    table = table_of(me, db, dataset_id)

    def lines() -> Iterator[list[Any]]:
        for offset in range(0, table.rows, 20_000):
            for row in collect(table.scan().slice(offset, 20_000)).iter_rows():
                yield [clean(v) for v in row]

    return csv_response(table.name, [c.name for c in table.columns], lines())


# ---------------------------------------------------------------- analysis


def save_analysis(
    db: Session, me: Member, dataset_id: uuid.UUID, kind: str, title: str, request: dict[str, Any]
) -> None:
    db.add(
        AnalysisSession(
            workspace_id=me.workspace_id, dataset_id=dataset_id, user_id=me.user.id, kind=kind, title=title[:300],
            request=request,
        )
    )  # fmt: skip
    db.flush()
    old = (
        select(AnalysisSession.id)
        .where(AnalysisSession.workspace_id == me.workspace_id)
        .order_by(AnalysisSession.created_at.desc())
        .offset(KEEP_ANALYSES)
    )
    db.execute(delete(AnalysisSession).where(AnalysisSession.id.in_(list(db.scalars(old)))))


@router.post("/{dataset_id}/analyze")
def analyze(dataset_id: uuid.UUID, body: sc.AnalyzeIn, me: Viewer, db: Db) -> dict[str, Any]:
    security.check_rate("analysis", str(me.user.id), 600, 300)
    table = table_of(me, db, dataset_id)
    with analysis_slot():
        result = run_step(table, body.step)
    if body.save:
        save_analysis(db, me, dataset_id, body.step.op, result["title"], body.step.model_dump(mode="json"))
        db.commit()
    return result


@router.post("/{dataset_id}/analyze.csv")
def analyze_csv(dataset_id: uuid.UUID, body: sc.AnalyzeIn, me: Viewer, db: Db) -> StreamingResponse:
    security.check_rate("analysis", str(me.user.id), 600, 300)
    table = table_of(me, db, dataset_id)
    with analysis_slot():
        result = run_step(table, body.step)
    return csv_response(result["title"], *analysis_table(result))


def analysis_table(result: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    if result["table"]:
        columns = result["table"]["columns"]
        return [c["label"] for c in columns], [[r.get(c["key"]) for c in columns] for r in result["table"]["rows"]]
    return ["Metric", "Value"], [[f["label"], f["value"]] for f in result["facts"]]


@router.post("/{dataset_id}/chart-data")
def chart_data(dataset_id: uuid.UUID, body: ChartSpec, me: Viewer, db: Db) -> dict[str, Any]:
    security.check_rate("analysis", str(me.user.id), 600, 300)
    table = table_of(me, db, dataset_id)
    with analysis_slot():
        return run_chart(table, body)


@router.post("/{dataset_id}/chart-data.csv")
def chart_data_csv(dataset_id: uuid.UUID, body: ChartSpec, me: Viewer, db: Db) -> StreamingResponse:
    security.check_rate("analysis", str(me.user.id), 600, 300)
    table = table_of(me, db, dataset_id)
    with analysis_slot():
        result = run_chart(table, body)
    return csv_response(f"{table.name} chart data", *chart_csv(result))
