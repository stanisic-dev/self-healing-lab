from __future__ import annotations

from pathlib import Path

import pytest
from shl_operator.actions import REGISTRY
from shl_operator.detect import Thresholds
from shl_operator.engine import Engine, EngineConfig
from shl_operator.guard import Guard, GuardConfig
from shl_operator.models import ContainerInfo, Snapshot
from shl_operator.notify import MemoryNotifier
from shl_operator.platform import FakePlatform, ReleaseStore
from shl_operator.runbooks import Library

ROOT = Path(__file__).resolve().parents[2]
SERVICES = ("api", "worker", "web", "redis", "postgres")


def healthy(t: float, **overrides: object) -> Snapshot:
    containers = {
        s: ContainerInfo(
            s, f"shl-{s}-1", "running", volumes=("shl_pgdata",) if s == "postgres" else ()
        )
        for s in SERVICES
    }
    snap = Snapshot(
        t=t,
        containers=containers,
        ready_code=200,
        ready={"db": "ok", "redis": "ok", "queue_depth": 0},
        ready_ms=12.0,
        api_rss_mb=60.0,
        scratch_ratio=0.1,
        queue_depth=0,
        worker_heartbeat_age_s=0.5,
        release_tag="1.0.0",
        good_releases=["1.0.0"],
    )
    for k, v in overrides.items():
        setattr(snap, k, v)
    return snap


def down(snap: Snapshot, service: str, status: str = "exited") -> Snapshot:
    c = snap.containers[service]
    snap.containers[service] = ContainerInfo(c.service, c.name, status, volumes=c.volumes)
    return snap


class Lab:
    """A tiny world: an engine wired to fakes, plus a clock."""

    def __init__(self, tmp: Path, dry_run: bool = False, max_per_hour: int = 20):
        self.platform = FakePlatform()
        self.releases = ReleaseStore(tmp / "releases")
        self.releases.seed({"tag": "1.0.0", "db_host": "postgres"})
        self.notifier = MemoryNotifier()
        self.guard = Guard(
            GuardConfig(dry_run=dry_run, max_actions_per_hour=max_per_hour),
            audit_path=tmp / "audit.jsonl",
        )
        self.engine = Engine(
            Library.load_dir(ROOT / "runbooks", REGISTRY),
            self.platform,
            self.releases,
            self.guard,
            self.notifier,
            Thresholds(),
            EngineConfig(confirm_ticks=2, good_release_after_s=10),
        )
        self.t = 1000.0

    def tick(self, snap: Snapshot | None = None, dt: float = 2.0) -> Snapshot:
        self.t += dt
        s = snap if snap is not None else healthy(self.t)
        s.t = self.t
        self.engine.tick(s)
        return s

    def run(self, make: object, seconds: float, dt: float = 2.0) -> None:
        end = self.t + seconds
        while self.t < end:
            self.tick(make(self.t + dt), dt)  # type: ignore[operator]


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)
