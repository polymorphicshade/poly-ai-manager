import httpx
import pytest
from fastapi.testclient import TestClient

from poly_ai_manager import cli


@pytest.fixture()
def run(world, monkeypatch, capsys):
    async def stay_open():  # each command ends the test client's session, and the hub with it
        pass

    monkeypatch.setattr(world.hub, "close", stay_open)

    def go(*argv):
        monkeypatch.setattr(cli, "_client", lambda args: TestClient(world.app))
        code = cli.main(list(argv))
        out = capsys.readouterr()
        return code, out.out + out.err

    return go


def test_status_and_unload(world, run):
    world.fakes["chatterbox"].loaded = ["turbo"]
    world.stop("qwen-tts")
    code, out = run("status")
    assert code == 0 and "6.0 of 24.0 GB" in out and "turbo" in out and "offline" in out
    assert run("unload", "chatterbox") == (0, "chatterbox: turbo\n")


def test_unload_reports_a_busy_app(world, run):
    world.fakes["webui"].busy = True
    code, out = run("unload")
    assert code == 1 and "webui: A request is running" in out
    assert run("unload", "webui")[0] == 1


def test_hub_not_running(monkeypatch, capsys):
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(cli, "_client", lambda args: httpx.Client(base_url=args.url, transport=httpx.MockTransport(refuse)))
    assert cli.main(["status"]) == 1
    assert "Could not reach the hub" in capsys.readouterr().err
