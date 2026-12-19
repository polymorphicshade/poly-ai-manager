"""The curated examples against the apps' real API documents."""

import json

import pytest

from poly_ai_manager.apps import APPS, load_apps
from poly_ai_manager.catalog import build_catalog
from poly_ai_manager.examples import GROUPS
from poly_ai_manager.hub import SNAPSHOTS

DOCUMENTED = [a for a in APPS if a.openapi_path]


def catalog(app):
    return build_catalog(app, json.loads((SNAPSHOTS / f"{app.id}.json").read_text(encoding="utf-8")))


@pytest.mark.parametrize("app", DOCUMENTED, ids=lambda a: a.id)
def test_examples_match_the_api(app):
    groups = catalog(app)
    ops = {f"{op['method']} {op['path']}": op for g in groups for op in g["operations"]}
    assert len(ops) == sum(len(g["operations"]) for g in groups)
    for key in [key for group in GROUPS[app.id].values() for key in group]:
        assert key in ops, f"{key} is not in the app's API"
    for key, op in ops.items():
        fields = {f["name"]: f for f in op["fields"]}
        for example in op["examples"]:
            where = f"{key}, example {example['name']!r}"
            if example["name"] == "Defaults":
                continue
            if not fields and op["body"] == "json":
                continue  # a free-form body
            assert not set(example["values"]) - set(fields), where
            missing = [n for n, f in fields.items() if f["required"] and n not in example["values"]]
            assert not missing, f"{where} lacks {missing}"
            for name, value in example["values"].items():
                field = fields[name]
                if field["kind"].startswith("file"):
                    assert value is None, where
                if value is not None and "enum" in field:
                    assert value in field["enum"], where
                nested = {f["name"]: f for f in field.get("fields", [])}
                if nested and value:
                    assert not set(value) - set(nested), where


def test_kinds():
    chatterbox, qwen_tts, qwen_image, framepack, qwen_chat, webui = APPS
    find = lambda app, path: next(op for g in catalog(app) for op in g["operations"] if op["path"] == path and op["method"] == "POST")
    kinds = lambda op: {f["name"]: f["kind"] for f in op["fields"]}
    turbo = find(chatterbox, "/api/tts/turbo")
    assert turbo["body"] == "multipart" and turbo["gpu"] and kinds(turbo)["ref_audio"] == "file" and kinds(turbo)["count"] == "integer"
    assert next(f for f in turbo["fields"] if f["name"] == "voice_id")["suggest"]["path"] == "/api/voices"
    assert find(chatterbox, "/api/translate")["body"] == "form"
    control = find(qwen_tts, "/api/tts/control")
    assert control["body"] == "json"
    assert "emotion" in {f["name"] for f in next(f for f in control["fields"] if f["name"] == "controls")["fields"]}
    assert kinds(find(qwen_image, "/api/combine"))["images"] == "files"
    assert kinds(find(qwen_image, "/api/generate"))["transparent"] == "boolean"
    generate = find(framepack, "/api/generate")  # its document leaves out the /api prefix
    assert kinds(generate)["seconds"] == "number" and generate["gpu"]
    assert not find(framepack, "/api/join")["gpu"]
    gpu = {op["path"]: op["gpu"] for g in catalog(qwen_chat) for op in g["operations"] if op["method"] == "POST"}
    assert gpu == {"/v1/chat/completions": True, "/v1/messages": True, "/v1/messages/count_tokens": True, "/api/load": True, "/api/chats/{chat_id}/messages": True, "/api/chats/{chat_id}/regenerate": True,
                   "/api/unload": False, "/api/files": False, "/api/chats": False, "/api/chats/{chat_id}/stop": False,
                   "/api/chats/{chat_id}/version": False, "/api/presets": False, "/api/settings/test-search": False}


def test_endpoints_without_an_example_are_listed_too():
    app = DOCUMENTED[0]
    doc = {"paths": {"/api/new": {"post": {"summary": "Something new"}}, "/api/health": {"get": {}}}}
    groups = build_catalog(app, doc)
    assert [g["name"] for g in groups] == ["App", "More"]
    assert groups[1]["operations"][0]["title"] == "Something new" and groups[1]["operations"][0]["body"] == "none"


def test_webui_examples():
    (group,) = build_catalog(APPS[-1], None)
    ops = group["operations"]
    assert [op["title"] for op in ops] == ["Text to image", "Image to image", "Text to image + ControlNet", "Image to image + ControlNet"]
    for op in ops:
        assert op["gpu"]
        for example in op["examples"]:
            for image in (i for i in op["inputs"] if i["kind"] == "image"):
                value = example["body"]
                for step in image["path"]:
                    value = value[step]
                assert value == "<image>"
    unit = ops[2]["examples"][0]["body"]["alwayson_scripts"]["controlnet"]["args"][0]
    assert unit["enabled"] and unit["module"] == "canny"


def test_catalog_endpoint(world, client):
    live = client.get("/api/apps/chatterbox/catalog").json()
    assert live["live"] and "/api/echo/{rest}" in [op["path"] for op in live["groups"][-1]["operations"]]
    world.stop("chatterbox", "framepack")
    assert client.get("/api/apps/chatterbox/catalog").json()["live"] is False
    assert client.get("/api/apps/framepack/catalog").json()["groups"][0]["name"] == "Generate"
    assert client.get("/api/apps/webui/catalog").json()["groups"][0]["operations"]


def test_load_apps():
    apps = load_apps({"CHATTERBOX_URL": "http://chatterbox:8000/", "CHATTERBOX_PORT": "9000", "CHATTERBOX_HTTPS_PORT": "9443", "QWEN_TTS_PORT": "",
                      "COMMANDLINE_ARGS": "--gradio-auth a:b --api-auth=me:p:w,other:x"})
    assert apps["chatterbox"].url == "http://chatterbox:8000" and apps["chatterbox"].port == 9000 and apps["chatterbox"].https_port == 9443
    assert apps["qwen-tts"].url == "http://127.0.0.1:8001" and apps["qwen-tts"].https_port == 8445
    assert apps["webui"].auth == ("me", "p:w")
    assert "p:w" not in repr(apps["webui"])
    assert load_apps({"COMMANDLINE_ARGS": "--xformers --api-auth"})["webui"].auth is None


def test_addresses_in_docker():
    apps = load_apps({"MANAGER_IN_DOCKER": "1", "QWEN_TTS_PORT": "9001", "WEBUI_URL": "http://elsewhere:1"})
    assert apps["qwen-tts"].url == "http://qwen-tts:8000" and apps["qwen-tts"].port == 9001
    assert apps["framepack"].url == "http://framepack:7860" and apps["webui"].url == "http://elsewhere:1"
