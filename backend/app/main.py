"""The web application: API, security headers and the compiled web interface."""

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.exceptions import HTTPException as StarletteError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import __version__, storage
from app.api import assistant, auth, content, datasets, workspaces
from app.config import ROOT, get_settings
from app.db import get_engine
from app.deps import SAFE_METHODS, Db
from app.errors import AppError, place_of
from app.jobs.worker import Worker

log = logging.getLogger("insightforge")
requests = logging.getLogger("insightforge.requests")
WEB = ROOT / "frontend" / "dist"
MAX_JSON_BYTES = 1_000_000
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    storage.temp_dir()
    worker = None
    if settings.worker_mode == "embedded" and settings.app_env != "test":
        worker = Worker()
        worker.start()
    app.state.worker = worker
    yield
    if worker:
        worker.stop()
        worker.join(10)
    get_engine().dispose()


class Guard:
    """Applies to every request: origin check, size limit for JSON, security headers, request log."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path, method = scope["path"], scope["method"]
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        is_api = path.startswith("/api/")
        started = time.perf_counter()

        async def respond(message: Message) -> None:
            if message["type"] == "http.response.start":
                if is_api and path != "/api/health":
                    # Never the query string: it can contain values of a dataset.
                    milliseconds = (time.perf_counter() - started) * 1000
                    requests.info("%s %s %d %.0f ms", method, _printable(path), message["status"], milliseconds)
                extra = {
                    "x-content-type-options": "nosniff",
                    "referrer-policy": "strict-origin-when-cross-origin",
                    "x-frame-options": "DENY",
                    "cross-origin-opener-policy": "same-origin",
                    "cross-origin-resource-policy": "same-origin",
                    "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=()",
                    "content-security-policy": CSP if not is_api else "default-src 'none'; frame-ancestors 'none'",
                }
                if get_settings().secure_cookies:
                    extra["strict-transport-security"] = "max-age=31536000"
                present = {k.lower() for k, _ in message["headers"]}
                if is_api and b"cache-control" not in present:
                    extra["cache-control"] = "no-store"
                message["headers"] = [*message["headers"], *((k.encode(), v.encode()) for k, v in extra.items())]
            await send(message)

        async def refuse(status: int, detail: str) -> None:
            await JSONResponse({"message": detail}, status)(scope, receive, respond)

        if is_api and method not in SAFE_METHODS and not _same_origin(headers):
            await refuse(403, "The request came from another website and was refused.")
            return

        limited = is_api and not path.endswith("/datasets/upload")
        if limited and int(headers.get("content-length") or 0) > MAX_JSON_BYTES:
            await refuse(413, "The request is too large.")
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if limited and received > MAX_JSON_BYTES:
                raise HTTPException(413, "The request is too large.")
            return message

        await self.app(scope, counted, respond)


def _printable(path: str) -> str:
    """A line break in an address must not look like another line of the log."""
    return "".join(c if c.isprintable() else "?" for c in path[:200])


def _same_origin(headers: dict[str, str]) -> bool:
    """Browsers always send Origin with changes. Programs without a browser cannot be tricked into them."""
    if headers.get("sec-fetch-site") in ("cross-site", "same-site"):
        return False
    origin = headers.get("origin")
    if origin is None:
        return True
    return origin == get_settings().app_url or urlsplit(origin).netloc == headers.get("host")


def _problem(status: int, message: str, field: str | None = None) -> JSONResponse:
    return JSONResponse({"message": message, "field": field}, status)


def create_app() -> FastAPI:
    settings = get_settings()
    docs = None if settings.production else "/api/docs"
    app = FastAPI(
        title="InsightForge AI", version=__version__, lifespan=lifespan, docs_url=docs, redoc_url=None,
        openapi_url=None if settings.production else "/api/openapi.json",
    )  # fmt: skip

    @app.exception_handler(AppError)
    async def app_error(_request: Request, error: AppError) -> JSONResponse:
        return _problem(error.status, error.message, error.field)

    @app.exception_handler(StarletteError)
    async def http_error(_request: Request, error: StarletteError) -> JSONResponse:
        return _problem(error.status_code, str(error.detail))

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, error: RequestValidationError) -> JSONResponse:
        """Says what is wrong and where, but does not repeat the submitted value."""
        first = error.errors()[0]
        names = [str(p) for p in first["loc"] if p not in ("body", "query", "path", "header")]
        detail = first["msg"].removeprefix("Value error, ")
        field = names[0] if names else None
        where = f"{names[-1].replace('_', ' ').capitalize()}: " if names and not names[-1].isdigit() else ""
        return _problem(422, f"{where}{detail[:1].lower() if where else detail[:1].upper()}{detail[1:]}.", field)

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(OperationalError)
    async def database_busy(_request: Request, error: Exception) -> JSONResponse:
        log.error("database problem: %s", type(error).__name__)
        return _problem(503, "The database is not reachable at the moment. Try again shortly.")

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        route = request.scope.get("route")
        log.error("unexpected %s in %s at %s", type(error).__name__, getattr(route, "path", "?"), place_of(error))
        return _problem(500, "Something went wrong on the server. Try again.")

    @app.get("/api/health", tags=["system"])
    def health(db: Db) -> JSONResponse:
        """Used by the hosting platform. A stopped worker is reported, but does not restart the server."""
        db.execute(text("select 1"))
        return JSONResponse({"status": "ok", "version": __version__, "worker": workspaces.worker_running(db)})

    for module in (auth, workspaces, datasets, content, assistant):
        app.include_router(module.router)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def unknown(path: str) -> JSONResponse:
        return _problem(404, "This address does not exist.")

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str) -> FileResponse:
        """Files of the web interface. Every other address opens the app, which does its own routing."""
        # Checked as text first: on Windows even looking at "//server/share" would contact that server.
        plain = all(part not in ("", ".", "..") and not set(part) & set("\\:\0") for part in path.split("/"))
        file = WEB / path
        if plain and file.is_file() and file.resolve().is_relative_to(WEB):
            forever = path.startswith("assets/")
            cache = "public, max-age=31536000, immutable" if forever else "public, max-age=3600"
            return FileResponse(file, headers={"Cache-Control": cache})
        if not (WEB / "index.html").is_file():
            raise AppError("The web interface is not built yet. Run “npm run build” in the frontend folder.", 503)
        if path.startswith("assets/"):
            raise AppError("This file does not exist.", 404)
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    app.add_middleware(Guard)
    return app


app = create_app()
