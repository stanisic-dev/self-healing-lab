# ADR 0005: Blast-radius limits, dry-run and an audit log

- Status: accepted
- Date: 2026-11-08

## Context

An automated healer that misdiagnoses can do more damage than the original fault: a restart
loop hides the real error and hammers dependencies; a scaling rule run on every tick exhausts
the host. I have been paged by my own watcher more than once.

## Decision

- **Global limit:** at most `SHL_MAX_ACTIONS_PER_HOUR` (default 20) actions in a sliding hour.
- **Per-incident-key limit:** at most 6 actions per key per hour. A fault that keeps coming
  back is a design problem, and a human gets it with that sentence.
- **Per-runbook limits:** max attempts, growing back-off, caps inside actions (at most three
  workers).
- **Dry-run:** `SHL_DRY_RUN=true` runs detection and diagnosis, records the plan in the
  timeline and closes the incident as `observed`. Nothing is touched. This is how a new
  runbook meets a real system.
- **Audit log:** every guard decision and every action result is appended to
  `/reports/audit.jsonl`.

## Consequences

- When the limit trips, incidents escalate instead of silently waiting.
- Notifications do not count against the limit; a human can always be told.
