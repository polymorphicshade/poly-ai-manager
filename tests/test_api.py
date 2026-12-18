import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient


def rows(response):
    return {row["id"]: row for row in response.json()["apps"]}


def test_status(world, client):
    world.fakes["chatterbox"].loaded = ["turbo", "vc"]
    world.fakes["webui"].loaded = ["sd15"]
    world.fakes["qwen-tts"].status = 500
    world.stop("qwen-image")
    r = client.get("/api/status")
    apps = rows(r)
    assert r.json()["gpus"][0]["total_gb"] == 24.0
    assert apps["chatterbox"]["state"] == "online" and apps["chatterbox"]["loaded"] == ["turbo", "vc"]
    assert apps["webui"]["loaded"] is None and apps["webui"]["vram_gb"] == 2.0
    assert apps["framepack"]["loaded"] == [] and apps["framepack"]["vram_gb"] == 3.5
    assert apps["qwen-image"]["state"] == "offline"
    assert apps["qwen-tts"]["state"] == "error" and "500" in apps["qwen-tts"]["error"]


def test_the_password_stays_in_the_hub(client):
    assert "changeme" not in client.get("/api/apps").text
    assert "changeme" not in client.get("/api/status").text


def test_unload_one(world, client):
    world.fakes["chatterbox"].loaded = ["turbo"]
    r = client.post("/api/apps/chatterbox/unload")
    assert r.json()["unloaded"] == ["turbo"] and r.json()["vram"]["free_gb"] == 20.0
    assert client.post("/api/apps/webui/unload").status_code == 200  # with its password

    world.fakes["chatterbox"].busy = True
    r = client.post("/api/apps/chatterbox/unload")
    assert r.status_code == 409 and r.json()["detail"] == "A request is running"

    world.stop("framepack")
    assert client.post("/api/apps/framepack/unload").status_code == 503
    assert client.post("/api/apps/nope/unload").status_code == 404


def test_unload_all_reports_each_app(world, client):
    world.fakes["chatterbox"].loaded = ["turbo"]
    world.fakes["qwen-tts"].busy = True
    world.stop("framepack")
    got = rows(client.post("/api/unload"))
    assert got["chatterbox"]["unloaded"] == ["turbo"]
    assert got["qwen-tts"]["busy"] and got["qwen-tts"]["error"]
    assert "not running" in got["framepack"]["skipped"] and "error" not in got["framepack"]
    assert "chatterbox" not in rows(client.post("/api/unload?keep=chatterbox"))
    assert client.post("/api/unload?keep=nope").status_code == 404


def test_gpu_requests_free_the_others_first(world, client):
    world.fakes["qwen-image"].loaded = ["gguf-q4_k_m"]
    world.stop("framepack")  # an app that isn't running doesn't get in the way
    r = client.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"}, files={"ref_audio": ("a.wav", b"sound", "audio/wav")})
    assert r.status_code == 200 and r.content == b"sound" and r.headers["content-type"] == "audio/wav"
    assert r.headers["x-tts-metadata"].startswith("%7B")
    assert r.headers["x-gpu-freed"] == "Qwen Image" and "x-gpu-warning" not in r.headers
    assert world.log[-1] == "run chatterbox" and "unload chatterbox" not in world.log
    assert sorted(world.log[:-1]) == ["unload qwen-chat", "unload qwen-image", "unload qwen-tts", "unload webui"]
    assert world.fakes["chatterbox"].loaded == ["turbo"] and world.fakes["qwen-image"].loaded == []


def test_freeing_can_be_turned_off(world, client, make_world):
    client.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"}, headers={"X-Free-GPU": "0"})
    assert world.log == ["run chatterbox"]
    other = make_world(free_gpu=False)
    with TestClient(other.app) as c:
        c.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"})
        assert other.log == ["run chatterbox"]
        c.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"}, headers={"X-Free-GPU": "1"})
        assert "unload webui" in other.log


def test_requests_that_need_no_gpu_free_nothing(world, client):
    client.get("/apps/chatterbox/api/info")
    client.post("/apps/chatterbox/api/unload")
    assert world.log == ["unload chatterbox"]


def test_a_failed_unload_warns_but_does_not_block(world, client):
    world.hub.apps["webui"] = type(world.hub.apps["webui"])(**{**vars(world.hub.apps["webui"]), "auth": ("admin", "wrong")})
    r = client.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"})
    assert r.status_code == 200 and "Stable Diffusion WebUI: Incorrect username" in r.headers["x-gpu-warning"]


def test_forwarding_is_transparent(world, client):
    r = client.put("/apps/qwen-tts/api/echo/a%2Fb%20c?x=1&x=2", content="body", headers={
        "X-Custom": "kept", "Cookie": "session=1", "Origin": "http://hub", "Authorization": "Bearer theirs"})
    got = r.json()
    assert got["method"] == "PUT" and got["path"] == "/api/echo/a%2Fb%20c" and got["query"] == "x=1&x=2" and got["body"] == "body"
    assert got["headers"]["x-custom"] == "kept" and got["headers"]["authorization"] == "Bearer theirs"
    assert "cookie" not in got["headers"] and "origin" not in got["headers"]
    assert got["headers"]["host"].endswith(str(world.ports["qwen-tts"]))
    # The app's own errors come back as they are.
    r = client.post("/apps/chatterbox/api/tts/turbo", data={})
    assert r.status_code == 422 and r.json()["detail"][0]["loc"] == ["body", "text"]


def test_forwarding_errors(world, client):
    world.stop("qwen-tts")
    r = client.get("/apps/qwen-tts/api/info")
    assert r.status_code == 503 and "Qwen3-TTS is not running" in r.json()["detail"]
    assert client.get("/apps/nope/x").status_code == 404


def test_the_hub_signs_in_to_the_webui(world, client):
    assert client.get("/apps/webui/sdapi/v1/memory").status_code == 200
    world.hub.apps["webui"] = type(world.hub.apps["webui"])(**{**vars(world.hub.apps["webui"]), "auth": None})
    r = client.get("/apps/webui/sdapi/v1/memory")
    assert r.status_code == 401 and "www-authenticate" not in r.headers  # no pointless password prompt
    assert "rejected the username" in rows(client.get("/api/status"))["webui"]["error"]


def test_password(make_world):
    world = make_world(auth="me:secret")
    with TestClient(world.app) as c:
        assert c.get("/api/health").status_code == 200
        for path in ("/", "/api/status", "/static/app.js", "/apps/chatterbox/api/info"):
            assert c.get(path).status_code == 401
        assert c.get("/api/status", auth=("me", "wrong")).status_code == 401
        assert c.get("/api/apps", auth=("me", "secret")).json()["auth"] is True
        # The hub's password is not handed to the apps; the webui still gets its own.
        assert "authorization" not in c.get("/apps/qwen-tts/api/echo/x", auth=("me", "secret")).json()["headers"]
        assert c.get("/apps/webui/sdapi/v1/memory", auth=("me", "secret")).status_code == 200
        assert c.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"}, auth=("me", "secret")).status_code == 200
    with pytest.raises(ValueError):
        make_world(auth="no-colon")


def test_web_ui_is_served(client):
    assert "AI Manager" in client.get("/").text
    assert client.get("/static/styles.css").status_code == 200


@pytest.mark.parametrize("auth", ["", "me:pw"])
def test_a_client_that_leaves_gives_up_its_place_in_the_queue(make_world, auth):
    world = make_world(auth=auth)  # over a real connection, since TestClient can't hang up
    server = uvicorn.Server(uvicorn.Config(world.app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    waiting = world.hub.gate.waiting
    world.fakes["qwen-image"].busy = True  # so the request has to wait for it
    try:
        port = server.servers[0].sockets[0].getsockname()[1]
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, auth=tuple(auth.split(":")) if auth else None) as client:
            with pytest.raises(httpx.ReadTimeout):
                client.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"}, timeout=0.5)
            assert waiting["chatterbox"] == 1
            deadline = time.time() + 5
            while waiting["chatterbox"] and time.time() < deadline:
                time.sleep(0.05)
            assert not waiting["chatterbox"] and "run chatterbox" not in world.log
            world.fakes["qwen-image"].busy = False
            assert client.post("/apps/chatterbox/api/tts/turbo", data={"text": "hi"}, timeout=5).status_code == 200
    finally:
        world.fakes["qwen-image"].busy = False
        server.should_exit = True
        thread.join(5)
