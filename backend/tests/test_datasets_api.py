"""Uploading, previewing, changing and exporting datasets through the API."""

import csv
import io
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app import storage
from app.config import get_settings
from app.db import session_factory
from app.jobs import queue, worker
from app.jobs.handlers import run_job
from app.models import Dataset, Job, StoredChunk, StoredFile
from tests.conftest import Api, run_jobs
from tests.helpers import SAMPLES

CSV = "day,region,sales\n2025-01-05,North,10.10\n2025-01-06,South,20.20\n2025-02-01,North,30.30\n2025-02-02,,1\n"


def test_upload_preview_and_details(api: Api) -> None:
    dataset = api.upload(CSV, "%D0%9F%D1%80%D0%BE%D0%B4%D0%B0%D0%B6%D1%96%202025.csv")
    assert (dataset["name"], dataset["status"]) == ("Продажі 2025", "ready")
    assert (dataset["row_count"], dataset["column_count"], dataset["missing_cells"]) == (4, 3, 1)
    assert [c["dtype"] for c in dataset["columns"]] == ["date", "text", "decimal"]
    rows = api.post(f"/datasets/{dataset['id']}/rows", {"sort": "sales", "descending": True, "page_size": 2})
    assert rows["rows"] == [["2025-02-01", "North", 30.3], ["2025-01-06", "South", 20.2]]
    found = api.post(
        f"/datasets/{dataset['id']}/rows", {"filters": [{"column": "region", "op": "eq", "values": ["North"]}]}
    )
    assert found["total"] == 2
    values = api.get(f"/datasets/{dataset['id']}/values", params={"column": "region", "search": "OU"})
    assert values == {"values": ["South"], "more": False}
    api.patch(f"/datasets/{dataset['id']}", {"name": " Better name ", "description": "For tests"})
    assert api.get("/datasets", params={"search": "better"})["items"][0]["name"] == "Better name"
    assert api.get("/datasets", params={"search": "%"})["total"] == 0


@pytest.mark.parametrize(
    ("name", "content", "status", "reason"),
    [
        ("virus.exe", b"MZ", 415, "not supported"),
        ("", b"a,b\n1,2\n", 422, "no name"),
        ("data.csv", b"", 422, "empty"),
        ("fake.xlsx", b"a,b\n1,2\n", 422, "not a valid XLSX"),
        ("fake.csv", b"PK\x03\x04", 422, "another file type"),
    ],
)
def test_refused_uploads_leave_nothing_behind(api: Api, name, content, status, reason) -> None:  # type: ignore[no-untyped-def]
    assert reason in api.upload(content, name, status)["message"]
    assert api.get("/datasets")["total"] == 0
    assert not list(storage.temp_dir().iterdir())


def test_names_cannot_escape_the_storage_folder(api: Api) -> None:
    dataset = api.upload(CSV, "..%2F..%2F..%5CWindows%5Cevil%00.csv")
    assert dataset["original_filename"] == "evil.csv"
    root = get_settings().data_dir / "files" / api.workspace
    assert sorted(p.suffix for p in root.rglob("*") if p.is_file()) == [".csv", ".parquet"]
    download = api.call("GET", f"/datasets/{dataset['id']}/file")
    assert download.content == CSV.encode()
    assert download.headers["content-disposition"].startswith('attachment; filename="evil.csv"')
    assert download.headers["content-type"] == "application/octet-stream"
    for key in ("../../secret.csv", "a/b/c.csv", f"{api.workspace}/{dataset['id']}/../x.csv"):
        with pytest.raises(ValueError, match="invalid storage key"):
            storage.local_path(key)


def test_size_limits(api: Api, settings) -> None:  # type: ignore[no-untyped-def]
    settings(max_upload_mb=1)
    big = b"a,b\n" + b"1,2\n" * 300_000
    assert "larger than 1 MB" in api.upload(big, status=413)["message"]
    # Without a Content-Length header the size is counted while it arrives.
    chunks = (big[i : i + 65_536] for i in range(0, len(big), 65_536))
    response = api.call("POST", "/datasets/upload", content=chunks, headers={"x-file-name": "big.csv"})
    assert response.status_code == 413
    assert not list(storage.temp_dir().iterdir())
    settings(max_datasets=1)
    api.upload(CSV)
    assert "1 datasets" in api.upload(CSV, status=409)["message"]
    settings(max_datasets=10, max_workspace_mb=0)
    assert "is full" in api.upload(CSV, status=409)["message"]


def test_a_failed_file_explains_why_and_can_be_deleted(api: Api) -> None:
    dataset = api.upload("only,a,header\n")
    assert (dataset["status"], dataset["error"]) == ("failed", "The file has column names but no data rows.")
    assert "could not be processed" in api.post(f"/datasets/{dataset['id']}/rows", {}, 409)["message"]
    api.delete(f"/datasets/{dataset['id']}")
    assert not (get_settings().data_dir / "files" / api.workspace).exists()


def test_types_can_be_corrected(api: Api) -> None:
    dataset = api.upload("code,day\n1,01/02/2025\n2,03/04/2025\n")
    assert any("day" in w.lower() for w in dataset["warnings"]), "an ambiguous date order must be pointed out"
    options = {"columns": {"code": {"type": "text"}, "day": {"type": "date", "date_order": "mdy"}}}
    assert api.put(f"/datasets/{dataset['id']}/options", options)["status"] == "queued"
    api.put(f"/datasets/{dataset['id']}/options", options, 409)
    run_jobs()
    after = api.get(f"/datasets/{dataset['id']}")
    assert [c["dtype"] for c in after["columns"]] == ["text", "date"]
    assert api.post(f"/datasets/{dataset['id']}/rows", {})["rows"] == [["1", "2025-01-02"], ["2", "2025-03-04"]]


def test_the_sheet_can_be_changed(api: Api) -> None:
    dataset = api.upload((SAMPLES / "demo-retail-sales-2025.xlsx").read_bytes(), "book.xlsx")
    assert dataset["source_info"]["sheets"] == ["Orders 2025", "About"]
    api.put(f"/datasets/{dataset['id']}/options", {"sheet": "Nope"}, 422)
    api.put(f"/datasets/{dataset['id']}/options", {"sheet": "About"})
    run_jobs()
    assert api.get(f"/datasets/{dataset['id']}")["source_info"]["sheet"] == "About"


def test_exports_are_complete_and_safe_in_excel(api: Api) -> None:
    dangerous = ['=HYPERLINK("http://evil")', "+1+cmd|' /C calc'!A0", "-2+3", "@SUM(A1)", "\tx", "-5", "+38 044 1"]
    out = io.StringIO()
    csv.writer(out).writerows([["note", "=evil()", "n"], *[[d, d, i] for i, d in enumerate(dangerous)]])
    dataset = api.upload(out.getvalue())
    response = api.call("GET", f"/datasets/{dataset['id']}/export.csv")
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == len(dangerous) + 1
    for row in rows:
        for cell in row[:2]:
            assert cell[:1] not in "=+-@\t" or cell == "-5", cell


def test_export_of_a_large_table_keeps_every_row(shop: Api) -> None:
    response = shop.call("GET", f"/datasets/{shop.sales['id']}/export.csv")  # type: ignore[attr-defined]
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    original = list(csv.reader(io.StringIO((SAMPLES / "demo-retail-sales.csv").read_text("utf-8-sig"))))
    assert len(rows) == len(original) == 5417
    assert rows[0] == original[0]


def test_hostile_text_stays_text(api: Api) -> None:
    text = "<script>alert(1)</script>"
    injection = "'; DROP TABLE users; --"
    dataset = api.upload(f'name,{text}\n"{injection}",1\n"{text}",2\n')
    base = f"/datasets/{dataset['id']}"
    response = api.call("POST", f"{base}/rows", json={})
    assert response.headers["content-type"] == "application/json"
    assert response.json()["rows"][0][0] == injection
    found = api.post(f"{base}/rows", {"filters": [{"column": "name", "op": "eq", "values": [injection]}]})
    assert found["total"] == 1
    found = api.post(f"{base}/rows", {"filters": [{"column": "name", "op": "contains", "values": [".*"]}]})
    assert found["total"] == 0, "a search text is not a pattern"
    api.post(f"{base}/rows", {"sort": "name; drop table users"}, 422)
    api.post(f"{base}/rows", {"filters": [{"column": "missing", "op": "eq", "values": [1]}]}, 422)
    api.post(f"{base}/rows", {"page_size": 100_000}, 422)
    assert api.get("/datasets", params={"search": injection})["total"] == 0


def test_large_integers_reach_the_browser_exactly(api: Api) -> None:
    dataset = api.upload("id,n\n9007199254740993,1\n9007199254740995,2\n")
    assert api.post(f"/datasets/{dataset['id']}/rows", {})["rows"][0][0] == "9007199254740993"


# ---------------------------------------------------------------- jobs and storage


def test_the_real_worker_processes_files_in_another_process(api: Api) -> None:
    ids = [api.upload(CSV, run=False)["id"] for _ in range(2)]
    thread = worker.Worker()
    thread.start()
    try:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if all(api.get(f"/datasets/{i}")["status"] == "ready" for i in ids):
                break
            time.sleep(0.2)
        assert [api.get(f"/datasets/{i}")["status"] for i in ids] == ["ready", "ready"]
        assert api.get("/overview")["worker_running"]
    finally:
        thread.stop()
        thread.join(10)
    assert not thread.is_alive()


def test_jobs_that_take_too_long_or_too_much_memory_are_stopped(api: Api, monkeypatch, settings) -> None:  # type: ignore[no-untyped-def]
    class Endless:
        pid, returncode = 1, None

        def poll(self) -> int | None:
            return self.returncode

        def kill(self) -> None:
            self.returncode = -9

        def wait(self, _seconds: float) -> None: ...

    monkeypatch.setattr(worker.subprocess, "Popen", lambda *a, **k: Endless())
    for memory, limit, reason in ((10, 1, "too long"), (9_999, 60, "more memory")):
        settings(job_timeout_seconds=limit)
        monkeypatch.setattr(worker, "_memory_mb", lambda _pid, m=memory: m)
        dataset = api.upload(CSV, run=False)
        with session_factory()() as db:
            job = queue.claim(db)
        assert job is not None
        worker.Worker()._execute(job)
        after = api.get(f"/datasets/{dataset['id']}")
        assert after["status"] == "failed"
        assert reason in after["error"]


def test_a_job_is_repeated_once_after_a_crash(api: Api) -> None:
    run_jobs()  # jobs that other tests left waiting
    dataset = api.upload(CSV, run=False)
    from datetime import timedelta

    from sqlalchemy import update

    from app.db import now

    for attempt in range(1, 4):
        with session_factory()() as db:
            job = queue.claim(db)
            assert (job.attempts if job else None) == (attempt if attempt < 3 else None)
            assert queue.claim(db) is None, "a running job is not given to a second worker"
            db.execute(update(Job).values(locked_until=now() - timedelta(seconds=1)))
            db.commit()
    assert "interrupted twice" in api.get(f"/datasets/{dataset['id']}")["error"]


def test_two_workers_never_take_the_same_job(api: Api) -> None:
    for _ in range(12):
        api.upload("a,b\n1,2\n", run=False)

    def take(_: int) -> list[str]:
        taken = []
        while True:
            with session_factory()() as db:
                job = queue.claim(db)
            if job is None:
                return taken
            taken.append(str(job.id))
            run_job(job.id)

    with ThreadPoolExecutor(4) as pool:
        taken = [job for jobs in pool.map(take, range(4)) for job in jobs]
    assert len(taken) == len(set(taken)) == 12
    assert {d["status"] for d in api.get("/datasets")["items"]} == {"ready"}


def test_errors_in_logs_do_not_contain_data(api: Api, monkeypatch, caplog) -> None:  # type: ignore[no-untyped-def]
    def broken(*_args: object) -> None:
        raise RuntimeError("cell value: SECRET-CUSTOMER")

    monkeypatch.setattr("app.jobs.handlers.ingest", broken)
    dataset = api.upload(CSV)
    assert "Something went wrong" in dataset["error"]
    assert "RuntimeError in broken" in caplog.text
    assert "SECRET-CUSTOMER" not in caplog.text + json.dumps(dataset)


def test_files_can_be_stored_in_the_database(api: Api, settings) -> None:  # type: ignore[no-untyped-def]
    settings(storage_backend="database")
    content = b"id,text\n" + b"".join(b"%d,%s\n" % (i, bytes(str(i * 7919) * 4, "ascii")) for i in range(60_000))
    assert len(content) > 1_300_000
    dataset = api.upload(content)
    cache = get_settings().data_dir / "cache" / api.workspace
    for path in list(cache.rglob("*.*")):
        path.unlink()  # a restart without a disk loses the cache
    assert api.call("GET", f"/datasets/{dataset['id']}/file").content == content
    assert api.post(f"/datasets/{dataset['id']}/rows", {})["total"] == 60_000
    with session_factory()() as db:
        assert (db.scalar(select(func.count()).select_from(StoredChunk)) or 0) >= 3
    api.delete(f"/datasets/{dataset['id']}")
    with session_factory()() as db:
        assert db.scalar(select(func.count()).select_from(StoredFile)) == 0
        assert db.scalar(select(func.count()).select_from(StoredChunk)) == 0


def test_orphaned_files_are_removed(api: Api) -> None:
    from datetime import timedelta

    dataset = api.upload(CSV)
    root = get_settings().data_dir / "files" / api.workspace / dataset["id"]
    orphan = root / f"{'0' * 32}.csv"
    orphan.write_text("left over")
    with session_factory()() as db:
        used = {key for row in db.execute(select(Dataset.source_key, Dataset.data_key)) for key in row if key}
    storage.remove_orphans(used, {api.workspace}, timedelta(hours=1))
    assert orphan.exists(), "a file of a running upload is not touched"
    storage.remove_orphans(set(), {str(uuid.uuid4())}, timedelta(seconds=-5))
    assert orphan.exists(), "files of workspaces from another database are not touched"
    storage.remove_orphans(used, {api.workspace}, timedelta(seconds=-5))
    assert not orphan.exists()
    assert len(list(Path(root).iterdir())) == 2


def test_the_worker_survives_unexpected_errors(monkeypatch, caplog):
    thread = worker.Worker()
    calls = []

    def broken():
        calls.append(1)
        if len(calls) == 3:
            thread.stop()
        raise OSError("no more processes")

    monkeypatch.setattr(thread, "_beat", broken)
    monkeypatch.setattr(thread.wake, "wait", lambda _seconds: None)
    thread.run()
    assert len(calls) == 3
    assert "unexpected OSError in the worker" in caplog.text
