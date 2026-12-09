"""The incident state machine.

    DETECTED ──► DIAGNOSED ──► MITIGATING ──► VERIFYING ──► RESOLVED
        │            │             │              │
        │            │             │              └─► MITIGATING (next attempt)
        └────────────┴─────────────┴──────────────┴─► ESCALATED
    DIAGNOSED/MITIGATING ──► OBSERVED   (dry-run: the plan is recorded, nothing runs)
    DETECTED ──► RESOLVED               (cleared before anyone touched it)

Every move goes through `transition`, which refuses anything not in the table. That is the
point: an incident cannot be "resolved" without having been verified, and a closed incident
cannot be reopened by a late event.
"""

from __future__ import annotations

from enum import StrEnum


class State(StrEnum):
    DETECTED = "detected"
    DIAGNOSED = "diagnosed"
    MITIGATING = "mitigating"
    VERIFYING = "verifying"
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    OBSERVED = "observed"

    @property
    def terminal(self) -> bool:
        return self in TERMINAL


TERMINAL = frozenset({State.RESOLVED, State.ESCALATED, State.OBSERVED})

ALLOWED: dict[State, frozenset[State]] = {
    State.DETECTED: frozenset({State.DIAGNOSED, State.ESCALATED, State.RESOLVED}),
    State.DIAGNOSED: frozenset({State.MITIGATING, State.ESCALATED, State.OBSERVED}),
    State.MITIGATING: frozenset({State.VERIFYING, State.ESCALATED, State.OBSERVED}),
    State.VERIFYING: frozenset({State.RESOLVED, State.MITIGATING, State.ESCALATED}),
    State.RESOLVED: frozenset(),
    State.ESCALATED: frozenset(),
    State.OBSERVED: frozenset(),
}


class IllegalTransition(Exception):
    pass


def check(current: State, new: State) -> None:
    if new not in ALLOWED[current]:
        raise IllegalTransition(f"{current.value} -> {new.value} is not allowed")
