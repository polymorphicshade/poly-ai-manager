"""The managed apps: where each one listens, and how to read its status."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional


@dataclass(frozen=True)
class Status:
    """What an app has in GPU memory. ``loaded`` is None when the app can't name its models."""

    loaded: Optional[list[str]] = None
    vram_gb: Optional[float] = None


def _info_status(body: dict) -> Status:
    return Status(loaded=[str(m) for m in body["backend"].get("loaded") or []])


def _one_model_status(body: dict) -> Status:
    return Status(loaded=[body["loaded"]] if body.get("loaded") else [])


def _framepack_status(body: dict) -> Status:
    return Status(loaded=[body["loaded"]] if body.get("loaded") else [],
                  vram_gb=(body.get("memory") or {}).get("vram_reserved_gb"))


def _webui_status(body: dict) -> Status:
    reserved = ((body.get("cuda") or {}).get("reserved") or {}).get("current")
    return Status(vram_gb=None if reserved is None else round(reserved / 1024**3, 2))


@dataclass(frozen=True)
class App:
    id: str
    name: str
    description: str
    repo: str
    env: str                    # prefix of its settings: <env>_URL, <env>_PORT, <env>_HTTPS_PORT
    default_port: int           # on the host; inner_port is the one inside its container
    inner_port: int
    https_port: int
    status_path: str            # a cheap GET whose body says what is loaded
    read_status: Callable[[dict], Status]
    openapi_path: Optional[str] = "/openapi.json"   # None: only the hand-written examples are shown
    api_prefix: str = ""        # what to put before the paths in its OpenAPI document
    docs_path: str = "/docs"
    # POST paths that don't touch the GPU, so they never free the other apps' memory.
    light: str = r"/api/unload"
    # Filled in by load_apps()
    url: str = ""
    port: int = 0
    auth: Optional[tuple[str, str]] = field(default=None, repr=False)

    def needs_gpu(self, method: str, path: str) -> bool:
        return method == "POST" and not re.fullmatch(self.light, path)


APPS = [
    App(
        id="chatterbox", name="Chatterbox", repo="poly-chatterbox", env="CHATTERBOX", default_port=8000, inner_port=8000, https_port=8444,
        description="Text to speech, voice cloning and voice conversion",
        status_path="/api/info", read_status=_info_status, light=r"/api/(unload|prompts)",
    ),
    App(
        id="qwen-tts", name="Qwen3-TTS", repo="poly-qwen-tts", env="QWEN_TTS", default_port=8001, inner_port=8000, https_port=8445,
        description="Voice design, emotion control and voice cloning",
        status_path="/api/info", read_status=_info_status,
    ),
    App(
        id="qwen-image", name="Qwen Image", repo="poly-qwen-image", env="QWEN_IMAGE", default_port=7862, inner_port=7860, https_port=8448,
        description="Image generation, editing and composition",
        status_path="/api/health", read_status=_one_model_status,
        light=r"/api/(unload|(.+/)?download|controlnet/pose/render)",
    ),
    App(
        id="framepack", name="FramePack Studio", repo="poly-framepack-studio", env="FRAMEPACK", default_port=7861, inner_port=7860, https_port=8447,
        description="Image to video, video extension and post-processing",
        status_path="/api/health", read_status=_framepack_status,
        openapi_path="/api/openapi.json", api_prefix="/api", docs_path="/api/docs",
        light=r"/api/(unload|analyze|filters|loop|export|join)",
    ),
    App(
        id="qwen-chat", name="Qwen Chat", repo="poly-qwen-chat", env="QWEN_CHAT", default_port=8002, inner_port=8000, https_port=8449,
        description="Chat with Qwen4 about text, images and video",
        status_path="/api/health", read_status=_one_model_status,
        # A reply is streamed, so it outlasts its turn here; the app refuses to unload until it is done.
        light=r"/api/(unload|files|presets|settings/test-search|chats|chats/[^/]+/(stop|version))",
    ),
    App(
        id="webui", name="Stable Diffusion WebUI", repo="poly-stable-diffusion-webui", env="WEBUI", default_port=7860, inner_port=7860, https_port=8446,
        description="Stable Diffusion text to image and image to image, with ControlNet",
        status_path="/sdapi/v1/memory", read_status=_webui_status, openapi_path=None,
        light=r"/(api/unload|sdapi/v1/(unload-.+|interrupt|skip|png-info|refresh-.+|server-.+))",
    ),
]


def _api_auth(flags: str) -> Optional[tuple[str, str]]:
    """The first user:password of --api-auth in the webui's flags."""
    try:
        words = shlex.split(flags)
    except ValueError:
        words = flags.split()
    value = None
    for i, word in enumerate(words):
        if word == "--api-auth" and i + 1 < len(words):
            value = words[i + 1]
        elif word.startswith("--api-auth="):
            value = word.split("=", 1)[1]
    if not value or ":" not in value:
        return None
    user, password = value.split(",")[0].strip().split(":", 1)
    return user, password


def load_apps(env: Mapping[str, str] = os.environ) -> dict[str, App]:
    """The apps with their addresses from the environment. Blank variables count as unset.

    In Docker (MANAGER_IN_DOCKER) the hub reaches each app by its id, on the network manage.py puts
    them on; otherwise on this machine. <env>_URL overrides either.
    """
    from dataclasses import replace

    def get(name: str) -> str:
        return (env.get(name) or "").strip()

    in_docker = bool(get("MANAGER_IN_DOCKER"))
    apps = {}
    for app in APPS:
        port = int(get(f"{app.env}_PORT") or app.default_port)
        address = f"http://{app.id}:{app.inner_port}" if in_docker else f"http://127.0.0.1:{port}"
        apps[app.id] = replace(
            app, port=port, https_port=int(get(f"{app.env}_HTTPS_PORT") or app.https_port),
            url=(get(f"{app.env}_URL") or address).rstrip("/"),
            auth=_api_auth(get("COMMANDLINE_ARGS")) if app.id == "webui" else None,
        )
    return apps


def describe(app: App) -> dict[str, Any]:
    """What the UI needs to know about an app (never its password)."""
    return {"id": app.id, "name": app.name, "description": app.description, "repo": app.repo,
            "port": app.port, "https_port": app.https_port, "docs_path": app.docs_path}
