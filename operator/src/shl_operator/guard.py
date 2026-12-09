"""Guardrails. Every action asks here first, and every answer is written to the audit log.

Rules, in order:
1. dry-run: nothing runs, the plan is recorded.
2. Data volumes: no container, scratch or scaling action on a service that mounts a
   protected volume. Ending a database *session* is allowed; touching its storage is not.
3. Paths: file actions only inside the allow-listed paths.
4. Blast radius: at most N actions per hour overall, and M per incident key.
"""

from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

CONTAINER_KINDS = frozenset({"container", "scratch", "scale", "config"})


@dataclass(frozen=True)
class Intent:
    action: str
    kind: str  # container | config | scratch | scale | db_session | notify
    service: str
    key: str  # incident key, used for per-key limits
    paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    dry_run: bool = False


@dataclass
class GuardConfig:
    dry_run: bool = False
    max_actions_per_hour: int = 20
    max_actions_per_key_per_hour: int = 6
    protected_volumes: frozenset[str] = frozenset({"pgdata"})
    allowed_paths: tuple[str, ...] = ("/scratch/tmp", "/scratch/worker.log")
    window_s: float = 3600.0


@dataclass
class Guard:
    config: GuardConfig
    audit_path: Path | None = None
    volumes: dict[str, tuple[str, ...]] = field(default_factory=dict)
    _times: deque[tuple[float, str]] = field(default_factory=deque)

    def data_services(self) -> frozenset[str]:
        return frozenset(
            svc
            for svc, vols in self.volumes.items()
            if any(
                v in self.config.protected_volumes or _vol_name(v) in self.config.protected_volumes
                for v in vols
            )
        )

    def actions_last_hour(self, now: float) -> int:
        self._expire(now)
        return len(self._times)

    def _expire(self, now: float) -> None:
        while self._times and now - self._times[0][0] > self.config.window_s:
            self._times.popleft()

    def check(self, intent: Intent, now: float) -> Decision:
        decision = self._decide(intent, now)
        self.audit("decision", now, intent=asdict(intent), decision=asdict(decision))
        return decision

    def _decide(self, intent: Intent, now: float) -> Decision:
        if intent.kind == "notify":
            return Decision(True, "notifications are always allowed")
        if intent.kind in CONTAINER_KINDS and intent.service in self.data_services():
            return Decision(False, f"{intent.service} mounts a protected data volume")
        for path in intent.paths:
            if not any(_within(path, root) for root in self.config.allowed_paths):
                return Decision(False, f"path {path} is outside the allow-list")
        self._expire(now)
        if len(self._times) >= self.config.max_actions_per_hour:
            return Decision(False, f"hourly limit of {self.config.max_actions_per_hour} reached")
        per_key = sum(1 for _, k in self._times if k == intent.key)
        if per_key >= self.config.max_actions_per_key_per_hour:
            return Decision(
                False,
                f"{intent.key}: {per_key} actions in the last hour, "
                "a human should look at why it keeps coming back",
            )
        if self.config.dry_run:
            return Decision(False, "dry-run: would run", dry_run=True)
        return Decision(True, "within limits")

    def record(self, intent: Intent, now: float, result: dict[str, Any]) -> None:
        if intent.kind != "notify":
            self._times.append((now, intent.key))
        self.audit("action", now, intent=asdict(intent), result=result)

    def audit(self, event: str, now: float, **data: Any) -> None:
        if self.audit_path is None:
            return
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        line = {"ts": round(now, 3), "wall": time.time(), "event": event, **data}
        with self.audit_path.open("a") as fh:
            fh.write(json.dumps(line, default=str) + "\n")


def _vol_name(v: str) -> str:
    # Compose prefixes named volumes with the project ("shl_pgdata").
    return v.split("_", 1)[1] if "_" in v else v


def _within(path: str, root: str) -> bool:
    p = Path(path)
    r = Path(root)
    if ".." in p.parts:
        return False
    return p == r or r in p.parents
