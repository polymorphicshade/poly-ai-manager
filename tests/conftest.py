"""Stand-ins for the managed apps, reached in-process: no ports, no GPU, no models."""

import asyncio
import base64

import httpx
import pytest
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient

from poly_ai_manager import hub as hub_module
from poly_ai_manager.api import create_app
from poly_ai_manager.apps import load_apps
from poly_ai_manager.hub import Hub

GPU = [{"index": 0, "name": "Fake GPU", "used_gb": 6.0, "total_gb": 24.0, "load_percent": 3.0}]
BASIC = "Basic " + base64.b64encode(b"admin:changeme").decode()


class FakeApp:
    """An app with the endpoints every real one has, plus a few to check what the hub forwards."""

    def __init__(self, app_id: str, log: list):
        self.loaded: list[str] = []
        self.busy = False
        self.status = 200
        self.requests: list[Request] = []
        self.api = api = FastAPI()
        prefix = "/api"

        @api.middleware("http")
        async def record(request: Request, call_next):
            self.requests.append(request)
            if app_id == "webui" and request.headers.get("authorization") != BASIC:
                return JSONResponse({"detail": "Incorrect username or password"}, 401, {"WWW-Authenticate": "Basic"})
            return await call_next(request)

        @api.get("/api/info")
        def info():
            if self.status != 200:
                raise HTTPException(self.status)
            return {"backend": {"loaded": self.loaded}}

        @api.get("/api/health")
        def health():
            return {"ok": True, "loaded": self.loaded[0] if self.loaded else None, "memory": {"vram_reserved_gb": 3.5}}

        @api.get("/sdapi/v1/memory")
        def memory():
            return {"ram": {}, "cuda": {"reserved": {"current": 2 * 1024**3 if self.loaded else 0}}}

        @api.post(prefix + "/unload")
        async def unload(wait: bool = False):
            log.append(f"unload {app_id}")
            while self.busy and wait:
                await asyncio.sleep(0.01)
            if self.busy:
                raise HTTPException(409, "A request is running")
            names, self.loaded = self.loaded, []
            return {"unloaded": names, "vram": {"free_gb": 20.0, "total_gb": 24.0}}

        @api.post("/api/tts/turbo")
        async def turbo(text: str = Form(...), ref_audio: UploadFile = File(None)):
            log.append(f"run {app_id}")
            self.loaded = ["turbo"]
            audio = await ref_audio.read() if ref_audio else b"RIFF"
            return Response(audio, media_type="audio/wav", headers={"X-TTS-Metadata": "%7B%22text%22%3A%22hi%22%7D"})

        @api.api_route("/api/echo/{rest:path}", methods=["GET", "PUT", "DELETE"])
        async def echo(request: Request):
            return {"method": request.method, "path": request.scope["raw_path"].decode(), "query": request.url.query,
                    "headers": dict(request.headers), "body": (await request.body()).decode()}


class Router(httpx.AsyncBaseTransport):
    """Sends each request to the fake app at its port; a stopped app refuses the connection."""

    def __init__(self, fakes: dict[int, FakeApp]):
        self.fakes = fakes
        self.stopped: set[int] = set()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.port in self.stopped:
            raise httpx.ConnectError("refused", request=request)
        return await httpx.ASGITransport(app=self.fakes[request.url.port].api).handle_async_request(request)


class World:
    def __init__(self, **options):
        self.log: list[str] = []
        apps = load_apps({"WEBUI_COMMANDLINE_ARGS": "--xformers --api-auth admin:changeme"})
        self.fakes = {app_id: FakeApp(app_id, self.log) for app_id in apps}
        self.ports = {app_id: app.port for app_id, app in apps.items()}
        self.transport = Router({self.ports[i]: fake for i, fake in self.fakes.items()})
        self.hub = Hub(apps, transport=self.transport)
        self.app = create_app(self.hub, **({"auth": "", "free_gpu": True} | options))

    def stop(self, *app_ids: str) -> None:
        self.transport.stopped |= {self.ports[i] for i in app_ids}


@pytest.fixture()
def make_world(monkeypatch):
    monkeypatch.setattr(hub_module, "read_gpus", lambda: GPU)
    return World


@pytest.fixture()
def world(make_world):
    return make_world()


@pytest.fixture()
def client(world):
    with TestClient(world.app) as c:
        yield c
