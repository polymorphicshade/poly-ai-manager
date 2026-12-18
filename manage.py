#!/usr/bin/env python3
"""Runs the hub and the apps' own docker-compose.yml files, from the repos next to this one.

    python3 manage.py up                    # build and start the hub and every app
    python3 manage.py up chatterbox webui   # the hub and only these
    python3 manage.py stop framepack
    python3 manage.py logs qwen-image
    python3 manage.py ps
    python3 manage.py down                  # remove every container; models and outputs stay

Each app keeps its own project, .env and volumes, exactly as if it were started from its own repo.
This only changes what they need to run side by side: the host port, and a network shared with the hub.
Needs only Python and Docker Compose, no packages.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from poly_ai_manager.apps import APPS  # noqa: E402

HUB = "manager"
COMMANDS = {
    "up": ("Build and start (also after changing a .env). The hub is always included.", ["up", "-d", "--build"]),
    "stop": ("Stop, keeping the containers.", ["stop"]),
    "restart": ("Restart, without reading a changed .env.", ["restart"]),
    "down": ("Stop and remove the containers. Volumes (models, outputs, ...) are kept.", ["down"]),
    "ps": ("List the containers.", ["ps"]),
    "logs": ("Follow the logs of one app.", ["logs", "-f", "--tail", "200"]),
}


def read_env(path):
    """The settings in a .env file, without quotes and comments. Empty if there is no file."""
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*)", line)
            if match:
                name, value = match.groups()
                quoted = re.match(r"""(["'])(.*?)\1""", value)
                values[name] = quoted[2] if quoted else re.sub(r"(^|\s+)#.*", "", value).strip()
    return values


def plan(settings, root=ROOT):
    """(name, folder, compose files, environment) for the hub and each app whose repo is there."""
    https = settings.get("HTTPS", "").lower() in ("1", "true", "yes", "on")
    # With HTTPS, nginx is the way in, and the plain HTTP ports only answer on this machine.
    local = "127.0.0.1:" if https else ""

    files = ["docker-compose.yml"] + (["docker-compose.https.yml"] if https else [])
    stacks = [(HUB, root, files, {"PORT": f"{local}{settings.get('PORT') or 8080}"})]
    ports = {stacks[0][3]["PORT"]: HUB}
    for app in APPS:
        folder = root.parent / app.repo
        if not (folder / "docker-compose.yml").is_file():
            continue
        port = f"{local}{settings.get(f'{app.env}_PORT') or app.default_port}"
        if port in ports:
            raise SystemExit(f"{app.id} and {ports[port]} both use port {port}. Change one in .env.")
        ports[port] = app.id
        files = ["docker-compose.yml", str(root / "docker" / "app.yml")]
        extra = root / "docker" / f"{app.id}.yml"
        if extra.is_file():
            files.append(str(extra))
        stacks.append((app.id, folder, files, {"PORT": port, "HUB_ALIAS": app.id}))
    return stacks


def run(command, names, stacks):
    """Runs one compose command per stack. One that fails doesn't stop the others."""
    chosen = [s for s in stacks if not names or s[0] in names or (command == "up" and s[0] == HUB)]
    if command in ("down", "stop"):
        chosen.reverse()  # the hub's network can only go once the apps have left it
    failed = []
    for name, folder, files, env in chosen:
        print(f"== {name}: docker compose {' '.join(COMMANDS[command][1])}", flush=True)
        arguments = [part for file in files for part in ("-f", file)]
        done = subprocess.run(["docker", "compose", *arguments, *COMMANDS[command][1]], cwd=folder, env={**os.environ, **env})
        if done.returncode:
            failed.append(name)
            if command == "up" and name == HUB:
                break  # the apps join the network it creates
    if failed:
        print(f"Failed: {', '.join(failed)}", file=sys.stderr)
    return 1 if failed else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the hub and the apps' own docker-compose.yml files together.")
    sub = parser.add_subparsers(dest="command", required=True)
    names = [HUB, *(a.id for a in APPS)]
    for command, (text, _) in COMMANDS.items():
        p = sub.add_parser(command, help=text, description=text)
        if command == "logs":
            p.add_argument("apps", nargs=1, choices=names, metavar="app", help=", ".join(names))
        else:
            p.add_argument("apps", nargs="*", metavar="app", help=f"Default: all. {', '.join(names)}")
    args = parser.parse_args(argv)
    unknown = [a for a in args.apps if a not in names]
    if unknown:
        parser.error(f"unknown app: {', '.join(unknown)}. Choose from {', '.join(names)}")

    stacks = plan(read_env(ROOT / ".env"))
    missing = [a for a in APPS if a.id not in {s[0] for s in stacks} and (not args.apps or a.id in args.apps)]
    for app in missing:
        print(f"{app.id}: no docker-compose.yml in {ROOT.parent / app.repo}, skipped", file=sys.stderr)
    try:
        code = run(args.command, args.apps, stacks)
    except FileNotFoundError:
        print("docker was not found. Is Docker installed?", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # the way to leave `logs`
        return 130
    return 1 if args.apps and missing else code


if __name__ == "__main__":
    sys.exit(main())
