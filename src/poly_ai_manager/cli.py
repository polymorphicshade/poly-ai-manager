"""Command line: run the hub, or ask a running one for status and to free memory."""

from __future__ import annotations

import argparse
import os
import sys

import httpx

from . import __version__
from .apps import APPS


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="poly-ai-manager", description="One place to run, test and free the memory of the poly-* AI apps.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the web UI and API.")
    serve.add_argument("--host", default="127.0.0.1", help="Address to listen on (0.0.0.0 for every interface).")
    serve.add_argument("--port", type=int, default=8080)

    url = argparse.ArgumentParser(add_help=False)
    url.add_argument("--url", default=os.environ.get("MANAGER_URL", "http://127.0.0.1:8080"), help="The running hub (env MANAGER_URL).")
    sub.add_parser("status", parents=[url], help="Show GPU memory and what each app has loaded.")
    unload = sub.add_parser("unload", parents=[url], help="Free the memory of one app, or of all of them.")
    unload.add_argument("app", nargs="?", choices=[a.id for a in APPS], help="Default: every app.")
    unload.add_argument("--wait", action="store_true", help="Let running jobs finish first.")
    return parser


def _client(args) -> httpx.Client:
    auth = os.environ.get("MANAGER_AUTH", "").strip()
    return httpx.Client(base_url=args.url, timeout=httpx.Timeout(None, connect=5.0), trust_env=False,
                        auth=tuple(auth.split(":", 1)) if ":" in auth else None)


def _status(args) -> int:
    with _client(args) as client:
        body = client.get("/api/status").raise_for_status().json()
    for gpu in body["gpus"]:
        print(f"{gpu['name']}: {gpu['used_gb']:.1f} of {gpu['total_gb']:.1f} GB used")
    for app in body["apps"]:
        loaded = app["error"] or (", ".join(app["loaded"]) if app["loaded"] else "nothing loaded" if app["loaded"] is not None
                                  else f"{app['vram_gb']} GB of VRAM" if app["vram_gb"] is not None else "")
        print(f"  {app['id']:<12} {app['state']:<8} {loaded}")
    return 0


def _unload(args) -> int:
    with _client(args) as client:
        params = {"wait": str(args.wait).lower()}
        if args.app:
            r = client.post(f"/api/apps/{args.app}/unload", params=params)
            if r.is_error:
                print(r.json().get("detail", r.text), file=sys.stderr)
                return 1
            rows = [r.json()]
        else:
            rows = client.post("/api/unload", params=params).raise_for_status().json()["apps"]
    for row in rows:
        print(f"{row['id']}: {row.get('error') or row.get('skipped') or ', '.join(row['unloaded']) or 'nothing was loaded'}")
    return 1 if any(row.get("error") for row in rows) else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "serve":
        import uvicorn

        from .api import create_app

        print(f"AI Manager on http://{args.host}:{args.port}  (API docs: /docs)", file=sys.stderr)
        uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")
        return 0
    try:
        return (_status if args.command == "status" else _unload)(args)
    except httpx.HTTPStatusError as e:
        print(f"The hub answered {e.response.status_code}", file=sys.stderr)
    except httpx.HTTPError as e:
        print(f"Could not reach the hub at {args.url}: {e}", file=sys.stderr)
    return 1
