"""The hub's web server: its own API under /api, the apps' APIs under /apps/<app>/, and the web UI.

Requests through /apps/<app>/ are passed on unchanged, except that one that needs the GPU first waits
for the other apps to finish and frees their memory (turn that off with ``X-Free-GPU: 0``).
"""

from __future__ import annotations

import asyncio
import base64
import os
import secrets
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Optional

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from . import __version__
from .apps import App, describe, load_apps
from .hub import AppError, Hub

WEB_DIR = Path(__file__).parent / "web"
# Uploads are held until it's the app's turn: in memory up to this size, then in a temporary file.
SPOOL_BYTES = 16 * 1024 * 1024
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection", "te",
              "trailer", "transfer-encoding", "upgrade"}
# Cookies and Origin belong to the hub's address, not the app's; content-length is set from the spooled body.
NOT_FORWARDED = HOP_BY_HOP | {"host", "cookie", "origin", "referer", "content-length", "expect", "x-free-gpu"}
OFF = {"0", "false", "no", "off"}


class ClientGone(Exception):
    """The browser closed the connection while its request was waiting or running."""


class PasswordMiddleware:
    """HTTP basic auth for everything but the health check.

    Plain ASGI on purpose: under an ``@app.middleware("http")`` function, ``request.is_disconnected()``
    never notices that the client has gone.
    """

    def __init__(self, app, password: str):
        self.app = app
        self.expected = b"Basic " + base64.b64encode(password.encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] != "/api/health":
            given = dict(scope["headers"]).get(b"authorization", b"")
            if not secrets.compare_digest(given, self.expected):
                refusal = Response("Username and password needed", 401, {"WWW-Authenticate": 'Basic realm="AI Manager", charset="UTF-8"'})
                return await refusal(scope, receive, send)
        await self.app(scope, receive, send)


async def _while_connected(request: Request, work: Awaitable[Any]) -> Any:
    """Awaits ``work``, but gives up when the client disconnects, so a cancelled request leaves the queue."""
    task = asyncio.ensure_future(work)
    try:
        while not (await asyncio.wait({task}, timeout=0.5))[0]:
            if await request.is_disconnected():
                raise ClientGone
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.wait({task})


def _header_text(text: str) -> str:
    return " ".join(text.split()).encode("ascii", "replace").decode()[:500]


def _free_results(apps: dict[str, App], results: Optional[list[dict[str, Any]]]) -> dict[str, str]:
    """Tells the caller what was freed, and warns about apps that kept their memory."""
    headers = {}
    freed = [apps[r["id"]].name for r in results or [] if r["unloaded"]]
    failed = [f"{apps[r['id']].name}: {r['error']}" for r in results or [] if r.get("error")]
    if freed:
        headers["X-GPU-Freed"] = _header_text(", ".join(freed))
    if failed:
        headers["X-GPU-Warning"] = _header_text("Could not free " + "; ".join(failed))
    return headers


def create_app(hub: Optional[Hub] = None, auth: Optional[str] = None, free_gpu: Optional[bool] = None) -> FastAPI:
    """``auth``: "user:password" to ask for (default: MANAGER_AUTH). ``free_gpu``: whether GPU requests free
    the other apps by default (default: MANAGER_FREE_GPU, on)."""
    hub = hub or Hub(load_apps())
    auth = os.environ.get("MANAGER_AUTH", "").strip() if auth is None else auth
    if auth and ":" not in auth:
        raise ValueError("MANAGER_AUTH must be user:password")
    if free_gpu is None:
        free_gpu = os.environ.get("MANAGER_FREE_GPU", "1").strip().lower() not in OFF

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await hub.close()

    app = FastAPI(title="AI Manager", version=__version__, lifespan=lifespan,
                  description="Status, memory and one API for the poly-* AI apps. Every app's own API is under `/apps/<app>/`, "
                              "e.g. `POST /apps/chatterbox/api/tts/turbo`.")
    app.state.hub = hub

    if auth:
        app.add_middleware(PasswordMiddleware, password=auth)

    def find(app_id: str) -> App:
        if app_id not in hub.apps:
            raise HTTPException(404, f"No such app: {app_id}. The apps are {', '.join(hub.apps)}.")
        return hub.apps[app_id]

    # ------------------------------------------------------------------ the hub's own API

    @app.get("/api/health", tags=["hub"], summary="Whether the hub itself is up")
    def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/apps", tags=["hub"], summary="The managed apps")
    def apps():
        return {"apps": [describe(a) for a in hub.apps.values()], "free_gpu": free_gpu, "auth": bool(auth)}

    @app.get("/api/status", tags=["hub"], summary="GPU memory, and what each app has loaded")
    async def status():
        return await hub.status()

    @app.get("/api/apps/{app_id}/catalog", tags=["hub"], summary="An app's endpoints, with parameters and example requests")
    async def catalog(app_id: str):
        return await hub.catalog(find(app_id))

    @app.post("/api/apps/{app_id}/unload", tags=["memory"], summary="Free one app's models and their VRAM")
    async def unload(app_id: str, wait: bool = Query(False, description="Let its running jobs finish first instead of answering 409")):
        try:
            return await hub.unload(find(app_id), wait)
        except AppError as e:
            raise HTTPException(e.status, str(e)) from e

    @app.post("/api/unload", tags=["memory"], summary="Free the models of every app, or of every app but one")
    async def unload_all(keep: Optional[str] = Query(None, description="An app to leave alone"),
                         wait: bool = Query(False, description="Let running jobs finish first instead of skipping busy apps")):
        if keep:
            find(keep)
        return {"apps": await hub.unload_many([a for a in hub.apps.values() if a.id != keep], wait)}

    # ------------------------------------------------------------------ the apps' APIs

    async def forward(request: Request, target: App, path: str) -> Response:
        headers = [(k, v) for k, v in request.headers.items() if k not in NOT_FORWARDED]
        if auth or target.auth:  # it is the hub's password, or the app's own is filled in below
            headers = [(k, v) for k, v in headers if k != "authorization"]
        want = request.headers.get("x-free-gpu")
        exclusive = free_gpu if want is None else want.strip().lower() not in OFF
        query = f"?{request.url.query}" if request.url.query else ""

        with tempfile.SpooledTemporaryFile(max_size=SPOOL_BYTES) as body:
            async for chunk in request.stream():
                body.write(chunk)
            size = body.tell()

            async def content() -> AsyncIterator[bytes]:
                body.seek(0)
                while chunk := body.read(1024 * 1024):
                    yield chunk

            if size:
                headers.append(("content-length", str(size)))
            upstream = hub.client.build_request(request.method, f"{target.url}{path}{query}", headers=headers,
                                                content=content() if size else None)

            async def send() -> tuple[httpx.Response, Any]:
                if not target.needs_gpu(request.method, path):
                    return await hub.client.send(upstream, stream=True, auth=target.auth), None
                free = (lambda: hub.free_others(target)) if exclusive else None
                # Headers arrive once the work is done (or queued in the app, which then counts as busy).
                async with hub.gate.use(target.id, free) as freed:
                    return await hub.client.send(upstream, stream=True, auth=target.auth), freed

            try:
                response, freed = await _while_connected(request, send())
            except ClientGone:
                return Response(status_code=499)
            except httpx.ConnectError as e:
                raise HTTPException(503, f"{target.name} is not running (nothing answers at {target.url})") from e
            except httpx.HTTPError as e:
                raise HTTPException(502, f"{target.name} stopped answering: {e or type(e).__name__}") from e

        out = StreamingResponse(response.aiter_raw(), status_code=response.status_code, background=BackgroundTask(response.aclose))
        out.raw_headers = [(k.lower(), v) for k, v in response.headers.raw if k.lower().decode("latin-1") not in HOP_BY_HOP]
        if response.status_code == 401:  # or the browser would ask for a password the hub should have sent
            out.raw_headers = [(k, v) for k, v in out.raw_headers if k != b"www-authenticate"]
        for name, value in _free_results(hub.apps, freed).items():
            out.headers[name] = value
        return out

    @app.api_route("/apps/{app_id}/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def proxy(app_id: str, path: str, request: Request):
        target = find(app_id)
        # The raw path, so that escaped characters reach the app as they were sent.
        raw = request.scope.get("raw_path") or request.url.path.encode()
        return await forward(request, target, "/" + raw.decode("latin-1").split("?")[0].split("/", 3)[3])

    # ------------------------------------------------------------------ web UI

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
