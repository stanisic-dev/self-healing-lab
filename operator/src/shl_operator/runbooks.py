"""Runbooks as code: YAML describes *what* to do, Python actions describe *how*.

A runbook matches finding codes, lists steps (each one a registered action), says how to
verify the fix, how many attempts it gets with which back-off, and where to go when it runs
out: another runbook or a human.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class RunbookError(ValueError):
    pass


@dataclass(frozen=True)
class Step:
    action: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Verify:
    condition: str = "cleared"  # cleared | queue_draining
    slo: bool = True
    within_s: float = 45.0
    stable_s: float = 6.0


@dataclass(frozen=True)
class Runbook:
    name: str
    description: str
    match: tuple[str, ...]
    steps: tuple[Step, ...]
    verify: Verify
    max_attempts: int = 3
    backoff_s: tuple[float, ...] = (0.0, 10.0, 30.0)
    on_failure: str = "escalate"
    explain: str = ""
    follow_up: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()  # empty = any target
    settle_s: float = 0.0  # after a verified fix, give the system this long before reopening

    def matches(self, code: str, target: str) -> bool:
        return code in self.match and (not self.targets or target in self.targets)

    def backoff(self, attempt: int) -> float:
        """Wait before attempt N (1-based). The last value repeats."""
        if not self.backoff_s:
            return 0.0
        return self.backoff_s[min(attempt - 1, len(self.backoff_s) - 1)]


def parse(doc: dict[str, Any], known_actions: Iterable[str]) -> Runbook:
    known = set(known_actions)
    try:
        name = str(doc["name"])
        match = doc["match"]
        steps_raw = doc["steps"]
    except KeyError as exc:
        raise RunbookError(f"runbook missing field {exc}") from exc
    codes = (match,) if isinstance(match, str) else tuple(match)
    if not codes:
        raise RunbookError(f"{name}: match is empty")
    steps = []
    for raw in steps_raw or []:
        action = str(raw.get("action", ""))
        if action not in known:
            raise RunbookError(f"{name}: unknown action {action!r}")
        steps.append(Step(action, {k: v for k, v in raw.items() if k != "action"}))
    if not steps:
        raise RunbookError(f"{name}: no steps")
    v = doc.get("verify") or {}
    verify = Verify(
        condition=str(v.get("condition", "cleared")),
        slo=bool(v.get("slo", True)),
        within_s=float(v.get("within_s", 45)),
        stable_s=float(v.get("stable_s", 6)),
    )
    if verify.condition not in {"cleared", "queue_draining"}:
        raise RunbookError(f"{name}: unknown verify condition {verify.condition!r}")
    attempts = int(doc.get("max_attempts", 3))
    if not 1 <= attempts <= 10:
        raise RunbookError(f"{name}: max_attempts must be 1..10")
    return Runbook(
        name=name,
        description=str(doc.get("description", "")),
        match=codes,
        steps=tuple(steps),
        verify=verify,
        max_attempts=attempts,
        backoff_s=tuple(float(x) for x in doc.get("backoff_s", [0, 10, 30])),
        on_failure=str(doc.get("on_failure", "escalate")),
        explain=str(doc.get("explain", "")).strip(),
        follow_up=tuple(str(x) for x in doc.get("follow_up", [])),
        targets=tuple(str(x) for x in doc.get("targets", [])),
        settle_s=float(doc.get("settle_s", 0)),
    )


class Library:
    def __init__(self, runbooks: Iterable[Runbook]):
        self.by_name: dict[str, Runbook] = {}
        for rb in runbooks:
            if rb.name in self.by_name:
                raise RunbookError(f"duplicate runbook {rb.name}")
            self.by_name[rb.name] = rb
        for rb in self.by_name.values():
            if rb.on_failure != "escalate" and rb.on_failure not in self.by_name:
                raise RunbookError(f"{rb.name}: on_failure points at unknown {rb.on_failure!r}")

    def find(self, code: str, target: str) -> Runbook | None:
        for rb in self.by_name.values():
            if rb.matches(code, target):
                return rb
        return None

    def get(self, name: str) -> Runbook:
        return self.by_name[name]

    @classmethod
    def load_dir(cls, path: Path, known_actions: Iterable[str]) -> Library:
        known = list(known_actions)
        books: list[Runbook] = []
        for file in sorted(path.glob("*.y*ml")):
            data = yaml.safe_load(file.read_text())
            docs = data if isinstance(data, list) else [data]
            books.extend(parse(d, known) for d in docs)
        if not books:
            raise RunbookError(f"no runbooks in {path}")
        return cls(books)
