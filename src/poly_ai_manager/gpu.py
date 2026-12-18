"""The GPU: how full it is, and whose turn it is to use it."""

from __future__ import annotations

import asyncio
import subprocess
from collections import Counter
from contextlib import asynccontextmanager
from typing import Any, Awaitable, Callable, Optional

QUERY = ["nvidia-smi", "--query-gpu=index,name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"]


def _number(text: str) -> Optional[float]:
    try:
        return float(text)
    except ValueError:  # "[N/A]"
        return None


def read_gpus() -> list[dict[str, Any]]:
    """Each GPU's memory in GB, for every process on the machine. Empty without nvidia-smi.

    nvidia-smi rather than torch, which would take a few hundred MB of VRAM itself just to ask.
    """
    try:
        out = subprocess.run(QUERY, capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in out.strip().splitlines():
        index, name, used, total, load = (part.strip() for part in line.split(","))
        used, total = _number(used), _number(total)
        if used is None or not total:
            continue
        gpus.append({"index": int(index), "name": name, "used_gb": round(used / 1024, 2),
                     "total_gb": round(total / 1024, 2), "load_percent": _number(load)})
    return gpus


class GpuGate:
    """Lets one app's requests use the GPU at a time.

    Requests for the same app run together. A request for another app waits until they have finished,
    frees their memory, and only then starts. Turns are first come, first served.
    """

    def __init__(self) -> None:
        self.active: Counter[str] = Counter()
        self.waiting: Counter[str] = Counter()
        self._turn = asyncio.Lock()
        self._left = asyncio.Event()

    def _others_active(self, app_id: str) -> bool:
        return any(n for other, n in self.active.items() if other != app_id)

    @asynccontextmanager
    async def use(self, app_id: str, free_others: Optional[Callable[[], Awaitable[Any]]]):
        """Hold the GPU for ``app_id``. ``free_others`` None: start right away, next to whatever is running."""
        freed = None
        if free_others is not None:
            self.waiting[app_id] += 1
            try:
                async with self._turn:
                    while self._others_active(app_id):
                        self._left.clear()
                        await self._left.wait()
                    freed = await free_others()
                    self.active[app_id] += 1
            finally:
                self.waiting[app_id] -= 1
        else:
            self.active[app_id] += 1
        try:
            yield freed
        finally:
            self.active[app_id] -= 1
            self._left.set()
