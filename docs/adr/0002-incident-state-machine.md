# ADR 0002: An explicit incident state machine

- Status: accepted
- Date: 2026-11-03

## Context

Watchers I wrote before tracked incidents with a couple of booleans (`alerted`, `fixing`).
That allowed impossible histories: an incident marked fixed without anyone checking, a late
"restart done" event reopening something already closed, two remedies running at once.

## Decision

Every incident moves through one table of allowed transitions:

```
DETECTED → DIAGNOSED → MITIGATING → VERIFYING → RESOLVED
VERIFYING → MITIGATING                      (next attempt, with back-off)
any non-terminal → ESCALATED                (no runbook, guard refusal, exhausted)
DIAGNOSED/MITIGATING → OBSERVED             (dry-run)
DETECTED → RESOLVED                         (cleared before any action)
```

`Incident.move()` refuses anything else and writes a timeline entry for every move. The engine
is a pure function of snapshots plus a fake-able platform, so every path is unit-tested with a
fake clock.

## Consequences

- "Resolved" always means "verified": there is no edge from MITIGATING to RESOLVED.
- The timeline is the audit trail and the raw material for the postmortem and the replay page.
- Terminal states are final; a recurring fault opens a new incident. To stop that from
  becoming a page storm, an escalated key is *held* until the finding clears, and a resolved
  key can have a settle window (`settle_s`).
