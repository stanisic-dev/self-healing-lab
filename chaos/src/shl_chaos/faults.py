"""The faults. Each takes a `Backend` so the logic is testable without Docker.

| fault       | what it does                                                         |
|-------------|----------------------------------------------------------------------|
| kill        | SIGKILL a container (default: worker)                                |
| leak        | make the API allocate memory every second and never free it          |
| disk-fill   | fill the worker's capped scratch volume to ~95 %                     |
| slow-db     | hold an exclusive lock on the orders table in a long transaction      |
| bad-deploy  | ship a release whose config points at a database host that is wrong  |
| dep-down    | stop a dependency container (default: redis)                         |
| load-burst  | push a few thousand jobs onto the queue                              |
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

PROTECTED = frozenset({"postgres"})  # chaos may stop it, but never removes data


class Backend(Protocol):
    def kill(self, service: str) -> None: ...
    def stop(self, service: str) -> None: ...
    def restart(self, service: str) -> None: ...
    def exec(self, service: str, cmd: list[str]) -> tuple[int, str]: ...
    def api_post(self, path: str) -> int: ...
    def hold_lock(self, table: str, seconds: int) -> int: ...
    def push_jobs(self, n: int) -> int: ...


@dataclass(frozen=True)
class Outcome:
    fault: str
    target: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"fault": self.fault, "target": self.target, "detail": self.detail}


SERVICES = ("api", "worker", "web", "redis", "postgres")


def kill(b: Backend, target: str = "worker") -> Outcome:
    _known(target)
    b.kill(target)
    return Outcome("kill", target, f"sent SIGKILL to {target}")


def leak(b: Backend, mb_per_s: int = 8) -> Outcome:
    code = b.api_post(f"/_chaos/leak?mb_per_s={int(mb_per_s)}")
    if code != 200:
        raise RuntimeError(f"api refused the leak hook ({code}); is CHAOS_TOKEN set?")
    return Outcome("leak", "api", f"api now leaks {mb_per_s} MB/s")


def disk_fill(b: Backend, ratio: float = 0.95) -> Outcome:
    script = (
        "set -e; mkdir -p /scratch/tmp; "
        "total=$(df -k /scratch | awk 'NR==2{print $2}'); "
        "used=$(df -k /scratch | awk 'NR==2{print $3}'); "
        f"want=$(( total * {int(ratio * 100)} / 100 - used )); "
        "[ $want -gt 0 ] && dd if=/dev/zero of=/scratch/tmp/chaos-fill.bin bs=1k "
        "count=$want 2>/dev/null || true; df -k /scratch | awk 'NR==2{print $5}'"
    )
    code, out = b.exec("worker", ["sh", "-c", script])
    if code != 0:
        raise RuntimeError(f"disk fill failed: {out.strip()[:200]}")
    return Outcome("disk-fill", "worker", f"scratch now {out.strip()} used")


def slow_db(b: Backend, seconds: int = 300) -> Outcome:
    pid = b.hold_lock("orders", seconds)
    return Outcome("slow-db", "postgres", f"session {pid} holds ACCESS EXCLUSIVE on orders")


def bad_deploy(releases: Path, b: Backend, tag: str = "1.1.0") -> Outcome:
    current = json.loads((releases / "current.json").read_text())
    bad = {**current, "tag": tag, "db_host": "postgres-primary"}  # a host that does not exist
    (releases / f"{tag}.json").write_text(json.dumps(bad, indent=2))
    tmp = releases / ".current.tmp"
    tmp.write_text(json.dumps(bad, indent=2))
    tmp.chmod(0o644)
    tmp.replace(releases / "current.json")
    b.restart("api")
    return Outcome("bad-deploy", "api", f"deployed {tag} with db_host=postgres-primary")


def dep_down(b: Backend, target: str = "redis") -> Outcome:
    _known(target)
    b.stop(target)
    return Outcome("dep-down", target, f"stopped {target}")


def load_burst(b: Backend, n: int = 3000) -> Outcome:
    pushed = b.push_jobs(int(n))
    return Outcome("load-burst", "worker", f"pushed {pushed} jobs")


def _known(target: str) -> None:
    if target not in SERVICES:
        raise ValueError(f"unknown service {target!r}, expected one of {', '.join(SERVICES)}")


NAMES = ("kill", "leak", "disk-fill", "slow-db", "bad-deploy", "dep-down", "load-burst")
