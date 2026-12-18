import asyncio
import subprocess

from poly_ai_manager import gpu
from poly_ai_manager.gpu import GpuGate


def play(*steps):
    """Runs (start delay, app, duration, free others) requests through one gate and returns what happened when."""
    events = []

    async def request(gate, delay, app, duration, exclusive=True):
        await asyncio.sleep(delay)

        async def free():
            events.append(f"free for {app}")

        async with gate.use(app, free if exclusive else None):
            events.append(f"start {app}")
            await asyncio.sleep(duration)
            events.append(f"end {app}")

    async def run():
        gate = GpuGate()
        await asyncio.wait_for(asyncio.gather(*(request(gate, *s) for s in steps)), 5)
        assert not any(gate.active.values()) and not any(gate.waiting.values())

    asyncio.run(run())
    return events


def test_apps_take_turns():
    assert play((0, "a", 0.1), (0.02, "b", 0.01)) == ["free for a", "start a", "end a", "free for b", "start b", "end b"]


def test_requests_for_one_app_run_together():
    assert play((0, "a", 0.1), (0.02, "a", 0.01)) == ["free for a", "start a", "free for a", "start a", "end a", "end a"]


def test_turns_are_first_come_first_served():
    # The second "a" arrives while "b" waits, so it goes after "b" rather than keeping it waiting.
    got = play((0, "a", 0.15), (0.03, "b", 0.03), (0.06, "a", 0.01))
    assert [e for e in got if e.startswith("start")] == ["start a", "start b", "start a"]


def test_non_exclusive_requests_start_at_once():
    assert play((0, "a", 0.1), (0.02, "b", 0.01, False)) == ["free for a", "start a", "start b", "end b", "end a"]


def test_giving_up_while_waiting_lets_the_next_one_in():
    async def run():
        gate, order = GpuGate(), []

        async def free():
            pass

        async def use(app, duration):
            async with gate.use(app, free):
                order.append(app)
                await asyncio.sleep(duration)

        first = asyncio.create_task(use("a", 0.1))
        await asyncio.sleep(0.01)
        quitter = asyncio.create_task(use("b", 0.1))
        await asyncio.sleep(0.01)
        last = asyncio.create_task(use("c", 0))
        await asyncio.sleep(0.01)
        quitter.cancel()
        await asyncio.wait_for(asyncio.gather(first, last), 5)
        assert order == ["a", "c"] and not any(gate.waiting.values())

    asyncio.run(run())


def test_read_gpus(monkeypatch):
    def fake(out):
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out))

    fake("0, NVIDIA GeForce RTX 3090, 6144, 24576, 12\n1, Odd, [N/A], [N/A], [N/A]\n")
    assert gpu.read_gpus() == [{"index": 0, "name": "NVIDIA GeForce RTX 3090", "used_gb": 6.0, "total_gb": 24.0, "load_percent": 12.0}]
    fake("")
    assert gpu.read_gpus() == []

    def missing(*a, **k):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", missing)
    assert gpu.read_gpus() == []
