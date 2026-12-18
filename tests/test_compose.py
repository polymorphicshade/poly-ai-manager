"""docker-compose.yml, .env.example and nginx.conf agree with each other and with the apps' own repos."""

import importlib.util
import re
from pathlib import Path

import pytest
import yaml

from poly_ai_manager.apps import APPS

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
COMPOSE = yaml.safe_load(TEXT)
APP_SERVICES = {a.id: a for a in APPS}

spec = importlib.util.spec_from_file_location("combine_env", ROOT / "combine-env.py")
combine_env = importlib.util.module_from_spec(spec)
spec.loader.exec_module(combine_env)

VARIABLE = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")
EXAMPLE = combine_env.read_env(ROOT / ".env.example")


def test_every_app_has_a_service_and_a_free_port():
    assert set(COMPOSE["services"]) == {"manager", "nginx", *APP_SERVICES}
    ports = [p.split(":-")[-1].split("}")[0] for s in COMPOSE["services"].values() for p in s["ports"]]
    assert len(ports) == len(set(ports)) == 12
    hub_env = COMPOSE["services"]["manager"]["environment"]
    for app_id, app in APP_SERVICES.items():
        service = COMPOSE["services"][app_id]
        assert f"{app.env}_PORT:-{app.default_port}" in service["ports"][0]
        inside = service["ports"][0].rsplit(":", 1)[1]
        assert hub_env[f"{app.env}_URL"] == f"http://{app_id}:{inside}"
        assert str(app.default_port) in hub_env[f"{app.env}_PORT"]


def test_env_example_documents_every_variable_with_its_default():
    used = {}
    for name, default in VARIABLE.findall(TEXT):
        assert used.setdefault(name, default) == default, f"{name} has two defaults"
    documented = set(EXAMPLE) | {"COMPOSE_PROFILES"}
    assert set(used) | {"COMPOSE_PROFILES"} == documented
    for name, default in used.items():
        if name != "WEBUI_COMMANDLINE_ARGS":  # passwords belong in .env only
            assert EXAMPLE[name] == default, name


def test_nginx_ports_match():
    nginx = (ROOT / "docker/nginx/nginx.conf").read_text(encoding="utf-8")
    upstreams = dict(re.findall(r"^    (\d+) ([\w-]+:\d+);", nginx, re.M))
    assert set(re.findall(r"listen (\d+) ssl", nginx)) == set(upstreams)
    published = {p.rsplit(":", 1)[1]: p for p in COMPOSE["services"]["nginx"]["ports"]}
    assert set(published) == set(upstreams)
    for inside, target in upstreams.items():
        name, port = target.split(":")
        env = "MANAGER" if name == "manager" else APP_SERVICES[name].env
        assert f"{env}_HTTPS_PORT" in published[inside]
        assert COMPOSE["services"][name]["ports"][0].endswith(f":{port}")


@pytest.mark.parametrize("app", APPS, ids=lambda a: a.id)
def test_service_matches_the_apps_own_compose_file(app):
    path = ROOT.parent / app.repo / "docker-compose.yml"
    if not path.exists():
        pytest.skip(f"{app.repo} is not checked out next to this repo")
    theirs = yaml.safe_load(path.read_text(encoding="utf-8"))
    own, ours = theirs["services"]["app"], COMPOSE["services"][app.id]
    assert ours["image"] == own["image"] and ours["deploy"] == own["deploy"]
    assert set(ours["environment"]) == set(own["environment"])
    if isinstance(own["build"], dict):
        assert set(ours["build"]["args"]) == set(own["build"]["args"])
    assert ours["ports"][0].rsplit(":", 1)[1] == own["ports"][0].rsplit(":", 1)[1]

    def mounts(compose, service, project=None):
        found = {}
        for mount in service["volumes"]:
            source, target = mount.rsplit(":", 1)
            source = VARIABLE.sub(lambda m: m[2], source)
            if source in compose["volumes"]:
                source = f"{project}_{source}" if project else compose["volumes"][source]["name"]
            elif project:  # a folder, relative to the app's repo
                source = f"../{project}/{source.removeprefix('./')}"
            found[target] = source
        return found

    assert mounts(COMPOSE, ours) == mounts(theirs, own, project=app.repo)


def test_combine_env(tmp_path):
    root = tmp_path / "poly-ai-manager"
    root.mkdir()
    (root / ".env.example").write_text((ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    envs = {
        "poly-chatterbox": "PORT=9000\nHF_TOKEN=hf_one\nPOLY_CHATTERBOX_SERVE_ARGS=--preload\nPROMPTS_DIR=prompts\n",
        "poly-stable-diffusion-webui": "COMMANDLINE_ARGS=--xformers --api-auth me:pw # mine\nHF_TOKEN=hf_two\n",
        "poly-framepack-studio": "# a comment\nLORAS_DIR=./loras\nATTENTION=sage\nEXTRA=1\n",
        "poly-qwen-image": "QWEN_IMAGE_VARIANT='gguf-q8_0'\nHF_TOKEN=\n",
    }
    for repo, text in envs.items():
        (tmp_path / repo).mkdir()
        (tmp_path / repo / ".env").write_text(text, encoding="utf-8")
    text, notes = combine_env.combine(root)
    (root / ".env").write_text(text, encoding="utf-8")
    got = combine_env.read_env(root / ".env")
    assert set(got) == set(EXAMPLE)
    assert got["HF_TOKEN"] == "hf_one" and got["CHATTERBOX_PORT"] == "8000"
    assert got["WEBUI_COMMANDLINE_ARGS"] == "--xformers --api-auth me:pw # mine"
    assert got["CHATTERBOX_PROMPTS_DIR"] == "chatterbox-prompts"
    assert got["FRAMEPACK_LORAS_DIR"] == "../poly-framepack-studio/loras" and got["FRAMEPACK_ATTENTION"] == "sage"
    assert got["QWEN_IMAGE_VARIANT"] == "'gguf-q8_0'"
    notes = "\n".join(notes)
    assert "hf_" not in notes and "pw" not in notes  # nothing secret is printed
    assert "HF_TOKEN differs" in notes and "EXTRA is not used" in notes and "poly-qwen-tts: no .env" in notes and "--preload" in notes
    assert combine_env.move_folder("poly-framepack-studio", "/srv/loras") == "/srv/loras"


def test_combine_env_knows_every_setting_of_the_repos():
    for repo, names in combine_env.REPOS.items():
        path = ROOT.parent / repo / ".env.example"
        if path.exists():
            assert set(combine_env.read_env(path)) == set(names) | {"HF_TOKEN", "PORT"}
        assert set(names.values()) <= set(EXAMPLE)
