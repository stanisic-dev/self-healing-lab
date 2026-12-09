"""Bring the whole compose stack up once for the integration tests and tear it down after.

Set SHL_STACK_RUNNING=1 to use a stack that is already up (it is then left running).
Ports follow the same SHL_*_PORT variables as stack/docker-compose.yml.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "-p", "shl", "-f", str(ROOT / "stack" / "docker-compose.yml")]


def port(name: str, default: int) -> int:
    return int(os.environ.get(f"SHL_{name}_PORT", default))


class Stack:
    api = f"http://127.0.0.1:{port('API', 8000)}"
    chaos = f"http://127.0.0.1:{port('CHAOS', 8090)}"
    operator = f"http://127.0.0.1:{port('OPERATOR', 9200)}"

    def __init__(self) -> None:
        self.http = httpx.Client(timeout=10)

    def inject(self, fault: str, **params: object) -> dict:
        r = self.http.post(f"{self.chaos}/faults/{fault}", params=params)
        r.raise_for_status()
        return r.json()

    def status(self) -> dict:
        return self.http.get(f"{self.operator}/status").json()

    def wait_until(self, pred, timeout: float, every: float = 1.0):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            try:
                last = pred()
                if last:
                    return last
            except httpx.HTTPError:
                pass
            time.sleep(every)
        return last

    def healthy(self) -> bool:
        st = self.status()
        snap = st.get("snapshot") or {}
        return (
            snap.get("ready_code") == 200
            and not st["findings"]
            and not [i for i in st["incidents"] if i["state"] not in {"resolved", "escalated"}]
        )

    def compose(self, *args: str) -> str:
        return subprocess.run(
            [*COMPOSE, *args], check=True, capture_output=True, text=True
        ).stdout


@pytest.fixture(scope="session")
def stack() -> Iterator[Stack]:
    reuse = os.environ.get("SHL_STACK_RUNNING") == "1"
    s = Stack()
    if not reuse:
        subprocess.run([*COMPOSE, "up", "-d", "--build", "--wait"], check=True)
    try:
        assert s.wait_until(s.healthy, 120), "stack never became healthy"
        yield s
    finally:
        if not reuse:
            subprocess.run([*COMPOSE, "down", "-v", "--remove-orphans"], check=False)
