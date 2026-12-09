"""One incident: what was found, what was done, and a timeline that proves it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import state
from .models import Finding
from .state import State


@dataclass
class Incident:
    id: str
    finding: Finding
    opened_at: float
    first_seen_at: float
    state: State = State.DETECTED
    runbook: str | None = None
    attempt: int = 0
    tried: list[str] = field(default_factory=list)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)
    next_action_at: float = 0.0
    verify_started: float | None = None
    stable_since: float | None = None
    queue_baseline: int | None = None
    closed_at: float | None = None
    outcome: str = ""
    slo_bad_s: float = 0.0
    worst_ms: float | None = None
    llm_summary: str | None = None
    last_tick: float | None = None

    @property
    def key(self) -> str:
        return self.finding.key

    @property
    def open(self) -> bool:
        return not self.state.terminal

    def note(self, t: float, kind: str, msg: str, **data: Any) -> None:
        self.timeline.append(
            {"t": round(t, 3), "kind": kind, "state": self.state.value, "msg": msg, **data}
        )

    def move(self, new: State, t: float, msg: str, **data: Any) -> None:
        state.check(self.state, new)
        self.state = new
        self.note(t, "state", msg, **data)
        if new.terminal:
            self.closed_at = t
            self.outcome = new.value

    @property
    def time_to_recover_s(self) -> float | None:
        if self.state is not State.RESOLVED or self.closed_at is None:
            return None
        return self.closed_at - self.first_seen_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "key": self.key,
            "diagnosis": self.finding.code,
            "target": self.finding.target,
            "evidence": self.finding.evidence,
            "state": self.state.value,
            "runbook": self.runbook,
            "runbooks_tried": list(self.tried),
            "attempt": self.attempt,
            "first_seen_at": round(self.first_seen_at, 3),
            "opened_at": round(self.opened_at, 3),
            "closed_at": None if self.closed_at is None else round(self.closed_at, 3),
            "time_to_recover_s": None
            if self.time_to_recover_s is None
            else round(self.time_to_recover_s, 1),
            "slo_bad_s": round(self.slo_bad_s, 1),
            "worst_probe_ms": self.worst_ms,
            "related": list(self.related),
            "actions": list(self.actions),
            "timeline": list(self.timeline),
            "llm_summary": self.llm_summary,
        }
