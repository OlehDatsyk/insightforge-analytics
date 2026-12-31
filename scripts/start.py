"""Prepares and starts InsightForge AI on this computer. Used by "Start App.bat" and "Start App (Mac).command".

The first start installs the components and takes a few minutes. Later starts only repeat a step if its
input has changed. Needs only Python; everything it installs stays inside this folder.
"""

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
VENV = BACKEND / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
NODE_HELP = "Install Node.js 24 LTS from https://nodejs.org, then start this file again."


def stop(message: str) -> None:
    print(f"\n{message}", flush=True)
    raise SystemExit(1)


def fingerprint(*paths: Path) -> str:
    """Changes when a file is changed, added or removed."""
    digest = hashlib.sha256()
    for path in paths:
        for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if file.is_file():
                digest.update(file.relative_to(ROOT).as_posix().encode() + b"\0" + file.read_bytes())
    return digest.hexdigest()


def step(stamp: Path, wanted: str, message: str, *commands: list[str], cwd: Path) -> None:
    if stamp.is_file() and stamp.read_text() == wanted:
        return
    print(message, flush=True)
    for command in commands:
        if subprocess.run(command, cwd=cwd).returncode:  # noqa: S603 - fixed commands
            stop("This step failed. Check the internet connection and the messages above, then try again.")
    stamp.write_text(wanted)


def prepare_backend() -> None:
    works = PYTHON.is_file() and not subprocess.run([PYTHON, "-c", ""], capture_output=True).returncode  # noqa: S603
    if not works:
        print("Creating the Python environment...", flush=True)
        if subprocess.run([sys.executable, "-m", "venv", "--clear", VENV]).returncode:  # noqa: S603
            stop("The Python environment could not be created. Reinstall Python from https://www.python.org.")
    lock = BACKEND / "requirements.txt"
    install = [str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "--require-hashes", "-r"]
    step(VENV / ".installed", fingerprint(lock), "Installing the server components (a few minutes the first time)...",
         [*install, str(lock)], cwd=BACKEND)  # fmt: skip


def prepare_frontend() -> None:
    lock = FRONTEND / "package-lock.json"
    parts = [FRONTEND / n for n in ("src", "public", "index.html", "vite.config.ts", "tsconfig.json")]
    installed, built = fingerprint(lock), fingerprint(lock, *parts)
    modules = FRONTEND / "node_modules"
    if (FRONTEND / "dist/index.html").is_file() and _is(modules / ".built", built):
        return
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        stop(f"Node.js is not installed. {NODE_HELP}")
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()  # noqa: S603
    major, minor = (int(n) for n in re.findall(r"\d+", version)[:2])
    if (major, minor) < (22, 19):
        stop(f"This app needs Node.js 22.19 or newer, but {version} is installed. {NODE_HELP}")
    step(modules / ".installed", installed, "Installing the web components (a few minutes the first time)...",
         [npm, "ci", "--no-audit", "--no-fund", "--loglevel=error"], cwd=FRONTEND)  # fmt: skip
    step(modules / ".built", built, "Building the web interface...",
         [npm, "run", "build", "--silent", "--", "--logLevel", "warn"], cwd=FRONTEND)  # fmt: skip


def _is(stamp: Path, wanted: str) -> bool:
    return stamp.is_file() and stamp.read_text() == wanted


def health(port: int) -> bool:
    """Whether this app (and not another program) answers on the port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
            return {"status", "version", "worker"} <= json.loads(response.read()).keys()
    except (OSError, ValueError, AttributeError):
        return False


def free(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def open_when_ready(port: int, server: "subprocess.Popen[bytes]") -> None:
    for _ in range(240):
        if server.poll() is not None:
            return
        if health(port):
            address = f"http://localhost:{port}"
            print(
                f"\nInsightForge AI is running: {address}\nKeep this window open. Press Ctrl+C to stop.\n", flush=True
            )
            if not os.environ.get("NO_BROWSER"):
                webbrowser.open(address)
            return
        time.sleep(0.5)


def main() -> None:
    if sys.version_info < (3, 12):  # noqa: UP036 - the start files run this with any Python they find
        stop("This app needs Python 3.12 or newer. Get it from https://www.python.org/downloads/.")
    prepare_backend()
    prepare_frontend()
    ask = "from app.config import get_settings; print(get_settings().port)"
    answer = subprocess.run([PYTHON, "-c", ask], cwd=BACKEND, capture_output=True, text=True)  # noqa: S603
    if answer.returncode:
        stop(f"The settings in .env are not valid:\n{answer.stderr.strip()[-800:]}")
    wanted = int(answer.stdout)
    if health(wanted):
        print(f"InsightForge AI is already running: http://localhost:{wanted}")
        if not os.environ.get("NO_BROWSER"):
            webbrowser.open(f"http://localhost:{wanted}")
        return
    port = next((p for p in range(wanted, wanted + 20) if free(p)), None)
    if port is None:
        stop(f"The ports {wanted} to {wanted + 19} are all in use. Set another PORT in the file .env.")
    if port != wanted:
        print(f"Port {wanted} is used by another program, so the app uses {port}.")
    command = [str(PYTHON), "-m", "app.cli", "serve", "--host", "localhost", "--port", str(port)]
    server = subprocess.Popen(command, cwd=BACKEND, env=os.environ | {"PORT": str(port), "PYTHONUTF8": "1"})  # noqa: S603
    threading.Thread(target=open_when_ready, args=(port, server), daemon=True).start()
    while True:
        try:
            code = server.wait()
            break
        except KeyboardInterrupt:  # the server receives Ctrl+C too and finishes its work first
            continue
    if code not in (0, 130, 0xC000013A):
        stop("InsightForge AI has stopped because of a problem. The messages above say why.")
    print("InsightForge AI was stopped.")


if __name__ == "__main__":
    main()
