"""manage.py and the compose files agree with each other and with the apps' own repos. No Docker needed."""

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from poly_ai_manager.apps import APPS

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location("manage", ROOT / "manage.py")
manage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manage)


def load(path):
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


@pytest.fixture()
def repos(tmp_path, monkeypatch):
    """A folder of repos with compose files, and a docker that only writes down what it is asked."""
    root = tmp_path / "poly-ai-manager"
    (root / "docker").mkdir(parents=True)
    for name in ("app.yml", "webui.yml"):
        (root / "docker" / name).write_text("")
    for repo in [a.repo for a in APPS] + ["poly-wan"]:
        (tmp_path / repo).mkdir()
        (tmp_path / repo / "docker-compose.yml").write_text("")
    calls, broken = [], set()

    def fake(command, cwd, env):
        calls.append((Path(cwd).name, command, env))
        return subprocess.CompletedProcess(command, 1 if Path(cwd).name in broken else 0)

    monkeypatch.setattr(manage, "ROOT", root)
    monkeypatch.setattr(manage, "plan", lambda settings, plan=manage.plan: plan(settings, root))
    monkeypatch.setattr(manage.subprocess, "run", fake)
    return root, calls, broken


def test_up_runs_each_repos_own_compose_file(repos):
    root, calls, _ = repos
    assert manage.main(["up"]) == 0
    assert [c[0] for c in calls] == ["poly-ai-manager", *(a.repo for a in APPS)]  # the hub's network first, and no poly-wan
    ports = [env["PORT"] for _, _, env in calls]
    assert len(set(ports)) == 6 and ports[0] == "8080"
    _, command, env = calls[-1]
    assert command == ["docker", "compose", "-f", "docker-compose.yml", "-f", str(root / "docker/app.yml"),
                       "-f", str(root / "docker/webui.yml"), "up", "-d", "--build"]
    assert env["HUB_ALIAS"] == "webui" and env["PORT"] == "7860" and "PATH" in {k.upper() for k in env}


def test_choosing_apps_and_order(repos):
    _, calls, _ = repos
    manage.main(["up", "qwen-tts"])
    assert [c[0] for c in calls] == ["poly-ai-manager", "poly-qwen-tts"]
    calls.clear()
    manage.main(["stop", "qwen-tts"])
    assert [c[0] for c in calls] == ["poly-qwen-tts"]
    calls.clear()
    manage.main(["down"])
    assert calls[-1][0] == "poly-ai-manager" and len(calls) == 6 and calls[-1][1][-1] == "down"
    for bad in (["up", "poly-wan"], ["logs"], ["logs", "nope"]):
        with pytest.raises(SystemExit):
            manage.main(bad)


def test_settings(repos):
    root, calls, _ = repos
    (root / ".env").write_text("PORT=9000  # mine\nCHATTERBOX_PORT='9001'\nWEBUI_PORT=\nHTTPS=1\n")
    manage.main(["up"])
    ports = {folder: env["PORT"] for folder, _, env in calls}
    assert ports["poly-ai-manager"] == "127.0.0.1:9000" and ports["poly-chatterbox"] == "127.0.0.1:9001"
    assert ports["poly-stable-diffusion-webui"] == "127.0.0.1:7860"
    assert calls[0][1][2:6] == ["-f", "docker-compose.yml", "-f", "docker-compose.https.yml"]
    (root / ".env").write_text("CHATTERBOX_PORT=7860\n")
    with pytest.raises(SystemExit, match="both use port 7860"):
        manage.main(["up"])


def test_failures_and_missing_repos(repos, capsys):
    root, calls, broken = repos
    broken.add("poly-chatterbox")
    (root.parent / "poly-qwen-tts" / "docker-compose.yml").unlink()
    assert manage.main(["up"]) == 1
    assert calls[-1][0] == "poly-stable-diffusion-webui"  # the others still start
    err = capsys.readouterr().err
    assert "Failed: chatterbox" in err and "qwen-tts: no docker-compose.yml" in err
    calls.clear()
    broken.add("poly-ai-manager")
    assert manage.main(["up"]) == 1 and len(calls) == 1


def test_hub_compose_files():
    hub, https, app = load("docker-compose.yml"), load("docker-compose.https.yml"), load("docker/app.yml")
    assert hub["networks"]["hub"]["name"] == app["networks"]["hub"]["name"]
    nginx = (ROOT / "docker/nginx/nginx.conf").read_text(encoding="utf-8")
    upstreams = dict(re.findall(r"^    (\d+) ([\w-]+:\d+);", nginx, re.M))
    assert set(re.findall(r"listen (\d+) ssl", nginx)) == set(upstreams)
    published = {inside: (name, default) for name, default, inside in
                 (re.fullmatch(r"\$\{(\w+):-(\d+)\}:(\d+)", p).groups() for p in https["services"]["nginx"]["ports"])}
    expected = {f"{a.id}:{a.inner_port}": (f"{a.env}_HTTPS_PORT", str(a.https_port)) for a in APPS} | {"manager:8080": ("HTTPS_PORT", "8443")}
    assert {upstreams[inside]: what for inside, what in published.items()} == expected


def test_env_example_has_the_defaults():
    example = manage.read_env(ROOT / ".env.example")
    ports = {f"{a.env}_PORT": str(a.default_port) for a in APPS} | {f"{a.env}_HTTPS_PORT": str(a.https_port) for a in APPS}
    assert ports.items() <= example.items()
    used = {}
    for path in ("docker-compose.yml", "docker-compose.https.yml"):
        used |= dict(re.findall(r"\$\{(\w+):-([^}]*)\}", (ROOT / path).read_text(encoding="utf-8")))
    assert used.items() <= example.items()
    assert set(example) == set(used) | set(ports) | {"HTTPS", "MANAGER_AUTH", "MANAGER_FREE_GPU"}


@pytest.mark.parametrize("app", APPS, ids=lambda a: a.id)
def test_the_apps_compose_file_fits(app):
    """What manage.py relies on: a service called app, whose host port is PORT."""
    path = ROOT.parent / app.repo / "docker-compose.yml"
    if not path.exists():
        pytest.skip(f"{app.repo} is not checked out next to this repo")
    service = yaml.safe_load(path.read_text(encoding="utf-8"))["services"]["app"]
    (port,) = service["ports"]
    assert re.fullmatch(r"\$\{PORT:-\d+\}:" + str(app.inner_port), port)
    if app.id == "webui":
        assert service["environment"]["COMMANDLINE_ARGS"] == "${COMMANDLINE_ARGS:-}"
