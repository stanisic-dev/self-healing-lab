"""Plain data the rest of the operator passes around. No I/O in here."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ContainerInfo:
    service: str
    name: str
    status: str  # running | exited | created | restarting | paused | missing
    restart_count: int = 0
    image: str = ""
    volumes: tuple[str, ...] = ()

    @property
    def running(self) -> bool:
        return self.status == "running"


@dataclass
class Snapshot:
    """Everything the operator knows about the world at one instant."""

    t: float
    containers: dict[str, ContainerInfo] = field(default_factory=dict)
    ready_code: int | None = None  # HTTP status of api /readyz, None = no answer
    ready: dict[str, Any] = field(default_factory=dict)
    ready_ms: float | None = None
    api_rss_mb: float | None = None
    scratch_ratio: float | None = None
    queue_depth: int | None = None
    worker_heartbeat_age_s: float | None = None
    db_blockers: list[dict[str, Any]] = field(default_factory=list)
    release_tag: str | None = None
    good_releases: list[str] = field(default_factory=list)
    worker_replicas: int = 1

    def slo_ok(self, max_ms: float) -> bool:
        """The SLO probe: the API answers ready within the latency budget."""
        return self.ready_code == 200 and self.ready_ms is not None and self.ready_ms <= max_ms

    def summary(self) -> dict[str, Any]:
        """Compact form used by the recorder and the replay page."""
        return {
            "t": round(self.t, 2),
            "services": {k: c.status for k, c in sorted(self.containers.items())},
            "ready_code": self.ready_code,
            "ready_ms": None if self.ready_ms is None else round(self.ready_ms, 1),
            "api_rss_mb": None if self.api_rss_mb is None else round(self.api_rss_mb, 1),
            "scratch_ratio": None if self.scratch_ratio is None else round(self.scratch_ratio, 3),
            "queue_depth": self.queue_depth,
            "db_blockers": len(self.db_blockers),
            "release": self.release_tag,
            "workers": self.worker_replicas,
        }


@dataclass(frozen=True)
class Finding:
    """A symptom with a diagnosis attached. `key` identifies one incident."""

    code: str
    target: str
    evidence: str
    priority: int = 50

    @property
    def key(self) -> str:
        return f"{self.code}:{self.target}"
