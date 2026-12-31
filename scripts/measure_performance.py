"""Measures import time, memory and response times with files near the size limits.

Starts the app on a temporary data folder, so no existing data is touched:
    backend/.venv/Scripts/python scripts/measure_performance.py   (Windows)
    backend/.venv/bin/python scripts/measure_performance.py       (macOS, Linux)
"""

import datetime as dt
import io
import os
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx2
import psutil

ROOT = Path(__file__).resolve().parent.parent
PORT = 8123
MB = 1024 * 1024


def csv_file(rows: int) -> bytes:
    rng = random.Random(7)  # noqa: S311 - generated example data
    start, out = dt.date(2021, 1, 1), io.StringIO()
    out.write("order_id,date,region,store,product,units,price,amount\n")
    for i in range(rows):
        units, price = rng.randint(1, 9), rng.randint(100, 50000)
        out.write(
            f"{i},{start + dt.timedelta(days=rng.randrange(1800))},{rng.choice('NESW')},S{rng.randrange(300)},"
            f"P{rng.randrange(2000)},{units},{price / 100:.2f},{units * price / 100:.2f}\n"
        )
    return out.getvalue().encode()


def xlsx_file(rows: int) -> bytes:
    from openpyxl import Workbook

    book = Workbook(write_only=True)
    sheet = book.create_sheet("Orders")
    for line in csv_file(rows).decode().splitlines():
        sheet.append([float(v) if v.replace(".", "", 1).isdigit() else v for v in line.split(",")])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class Memory(threading.Thread):
    """Highest memory of the server and of its child processes (the imports), sampled every 50 ms."""

    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.root, self.server, self.child, self.total = psutil.Process(pid), 0, 0, 0

    def run(self) -> None:
        while True:
            sizes = []
            for process in [self.root, *self.root.children(recursive=True)]:
                try:
                    sizes.append((process.memory_info().rss, "app.jobs.run" in " ".join(process.cmdline())))
                except psutil.Error:
                    continue
            self.server = max([self.server, *(s for s, job in sizes if not job)])
            self.child = max([self.child, *(s for s, job in sizes if job)])
            self.total = max(self.total, sum(s for s, _ in sizes))
            time.sleep(0.05)


def main() -> None:
    folder = tempfile.mkdtemp(prefix="insightforge-measure-")
    env = os.environ | {"PORT": str(PORT), "DATA_DIR": folder, "DATABASE_URL": "", "RATE_LIMITS_ENABLED": "false"}
    with Path(folder, "server.log").open("w") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "app.cli", "serve", "--host", "127.0.0.1"], cwd=ROOT / "backend", env=env,
            stdout=log, stderr=log,
        )  # fmt: skip
        try:
            measure(server.pid)
        finally:
            for process in [*psutil.Process(server.pid).children(recursive=True), server]:
                process.terminate()
            server.wait(20)


def measure(pid: int) -> None:
    http = httpx2.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=120)
    for _ in range(100):
        try:
            http.get("/api/health").raise_for_status()
            break
        except httpx2.HTTPError:
            time.sleep(0.2)
    memory = Memory(pid)
    memory.start()
    session = http.post(
        "/api/auth/register", json={"name": "Speed", "email": "speed@example.com", "password": "four random words"}
    ).json()
    http.headers["x-csrf-token"] = session["csrf_token"]
    base = f"/api/workspaces/{session['workspaces'][0]['id']}/datasets"
    print(f"server at rest: {memory.server / MB:.0f} MB")

    big = ""
    for name, content in (("orders.csv", csv_file(460_000)), ("orders.xlsx", xlsx_file(100_000))):
        time.sleep(2)  # the process of the previous import has ended
        memory.child = memory.total = 0
        started = time.perf_counter()
        made = http.post(f"{base}/upload", content=content, headers={"X-File-Name": name})
        made.raise_for_status()
        uploaded = time.perf_counter() - started
        while (state := http.get(f"{base}/{made.json()['id']}").json())["status"] in ("queued", "processing"):
            time.sleep(0.2)
        assert state["status"] == "ready", state
        print(
            f"{name}: {len(content) / MB:.1f} MB, {state['row_count']:,} rows. Upload {uploaded:.1f} s, ready after "
            f"{time.perf_counter() - started:.1f} s, import process {memory.child / MB:.0f} MB, "
            f"all together {memory.total / MB:.0f} MB"
        )
        big = big or made.json()["id"]

    amount = {"agg": "sum", "column": "amount"}
    timed = {"date_column": "date", "grain": "month", "metric": amount}
    calls = {
        "overview": ("analyze", {"op": "summary"}),
        "group by 2,000 products": ("analyze", {"op": "aggregate", "metrics": [amount], "group_by": ["product"]}),
        "correlation": ("analyze", {"op": "correlation", "columns": []}),
        "forecast": ("analyze", {"op": "forecast", "horizon": 6} | timed),
        "unusual periods": ("analyze", {"op": "anomalies"} | timed),
        "data quality": ("analyze", {"op": "quality"}),
        "line chart": ("chart-data", {"type": "line", "x": "date", "grain": "month", "metrics": [amount]}),
        "page of rows, sorted": ("rows", {"sort": "amount", "descending": True, "page": 20, "page_size": 50}),
    }
    for label, (path, body) in calls.items():
        times = []
        for _ in range(5):
            started = time.perf_counter()
            answer = http.post(f"{base}/{big}/{path}", json={"step": body} if path == "analyze" else body)
            times.append((time.perf_counter() - started) * 1000)
            assert answer.status_code == 200, (label, answer.text[:300])
        print(f"{label}: first {times[0]:.0f} ms, then {statistics.median(times[1:]):.0f} ms")

    chart = {"type": "bar", "x": "store", "metrics": [amount]}

    def one(i: int) -> float:
        started = time.perf_counter()
        filters = [{"column": "units", "op": "gte", "values": [1 + i % 9]}]
        http.post(f"{base}/{big}/chart-data", json=chart | {"filters": filters}).raise_for_status()
        return (time.perf_counter() - started) * 1000

    with ThreadPoolExecutor(20) as pool:
        started = time.perf_counter()
        times = sorted(pool.map(one, range(200)))
        seconds = time.perf_counter() - started
    print(f"200 charts, 20 at a time: {200 / seconds:.0f} per second, median {times[100]:.0f} ms, 95% under "
          f"{times[190]:.0f} ms")  # fmt: skip
    print(f"server at most: {memory.server / MB:.0f} MB")


if __name__ == "__main__":
    main()
