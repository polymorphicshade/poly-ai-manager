"""Talking to the managed apps: status, freeing memory, and their OpenAPI documents."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Iterable, Optional

import httpx

from .apps import App
from .catalog import build_catalog
from .gpu import GpuGate, read_gpus

SNAPSHOTS = Path(__file__).parent / "openapi"
QUICK = httpx.Timeout(4.0)
# Generations take minutes and first requests download models, so only connecting has a limit.
PATIENT = httpx.Timeout(None, connect=5.0)


class AppError(Exception):
    """An app couldn't be reached, or answered with an error."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if detail:
        return detail if isinstance(detail, str) else json.dumps(detail)
    return f"{response.status_code} {response.reason_phrase}"


class Hub:
    def __init__(self, apps: dict[str, App], transport: Optional[httpx.AsyncBaseTransport] = None):
        self.apps = apps
        self.gate = GpuGate()
        # identity: otherwise httpx asks for compressed answers the browser didn't ask for.
        # trust_env off: a system proxy must not get requests for the local apps.
        self.client = httpx.AsyncClient(
            transport=transport, timeout=PATIENT, headers={"accept-encoding": "identity"}, trust_env=False,
            limits=httpx.Limits(max_connections=None, max_keepalive_connections=20),
        )

    async def close(self) -> None:
        await self.client.aclose()

    # ------------------------------------------------------------------ status

    async def app_status(self, app: App) -> dict[str, Any]:
        row = {"id": app.id, "state": "offline", "loaded": None, "vram_gb": None, "error": None,
               "running": self.gate.active[app.id], "waiting": self.gate.waiting[app.id]}
        try:
            r = await self.client.get(app.url + app.status_path, timeout=QUICK, auth=app.auth)
        except httpx.TimeoutException:
            return row | {"state": "error", "error": "Not answering: it may be starting up or busy loading a model"}
        except httpx.HTTPError:
            return row
        if r.status_code == 401:
            return row | {"state": "error", "error": "It rejected the username and password. "
                                                     "Has --api-auth in its .env changed since it, or the hub, was started?"}
        try:
            r.raise_for_status()
            status = app.read_status(r.json())
        except (httpx.HTTPStatusError, ValueError, KeyError, TypeError, AttributeError):
            return row | {"state": "error", "error": f"Unexpected answer from {app.status_path} ({r.status_code})"}
        return row | {"state": "online", "loaded": status.loaded, "vram_gb": status.vram_gb}

    async def status(self) -> dict[str, Any]:
        gpus, *rows = await asyncio.gather(asyncio.to_thread(read_gpus), *(self.app_status(a) for a in self.apps.values()))
        return {"gpus": gpus, "apps": rows}

    # ------------------------------------------------------------------ memory

    async def unload(self, app: App, wait: bool = False) -> dict[str, Any]:
        """Have an app free its models. ``wait``: let its running jobs finish first, instead of a 409."""
        try:
            r = await self.client.post(f"{app.url}/api/unload", params={"wait": str(wait).lower()}, auth=app.auth)
        except httpx.ConnectError as e:
            raise AppError(503, f"{app.name} is not running") from e
        except httpx.HTTPError as e:
            raise AppError(502, f"{app.name} stopped answering: {e or type(e).__name__}") from e
        if r.status_code != 200:
            raise AppError(409 if r.status_code == 409 else 502, _detail(r))
        try:
            body = r.json()
            return {"id": app.id, "unloaded": body.get("unloaded") or [], "vram": body.get("vram")}
        except (ValueError, AttributeError) as e:
            raise AppError(502, f"{app.name} answered with something other than JSON") from e

    async def unload_many(self, apps: Iterable[App], wait: bool = False) -> list[dict[str, Any]]:
        """Unload several apps at once. An app that fails gets an ``error``; one that isn't running, ``skipped``."""

        async def one(app: App) -> dict[str, Any]:
            try:
                return await self.unload(app, wait)
            except AppError as e:
                key = "skipped" if e.status == 503 else "error"
                return {"id": app.id, "unloaded": [], key: str(e), "busy": e.status == 409}

        return list(await asyncio.gather(*(one(a) for a in apps)))

    async def free_others(self, app: App) -> list[dict[str, Any]]:
        """Make room for ``app``: every other app finishes what it is doing and drops its models."""
        return await self.unload_many([a for a in self.apps.values() if a.id != app.id], wait=True)

    # ------------------------------------------------------------------ catalog

    async def catalog(self, app: App) -> dict[str, Any]:
        """The app's endpoints with examples: from the running app, or the copy shipped with the hub."""
        doc, live = None, False
        if app.openapi_path:
            try:
                r = await self.client.get(app.url + app.openapi_path, timeout=QUICK, auth=app.auth)
                doc = r.raise_for_status().json()
                live = isinstance(doc, dict) and bool(doc.get("paths"))
            except (httpx.HTTPError, ValueError):
                pass
            if not live:
                doc = json.loads((SNAPSHOTS / f"{app.id}.json").read_text(encoding="utf-8"))
        return {"app": app.id, "live": live, "groups": build_catalog(app, doc)}
