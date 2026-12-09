# Postmortems

Written by the operator during the recorded session that the [replay page](https://stanisic-dev.github.io/self-healing-lab/) shows (2026-12-09, eight faults, one after another). Three are kept here in full, as JSON and markdown, exactly as the operator wrote them:

- [INC-20261209-004 · db_blocked](INC-20261209-004-db_blocked.md): a long transaction locked the orders table; the operator ended that one session.
- [INC-20261209-005 · bad_release](INC-20261209-005-bad_release.md): a release with a wrong database host; rolled back to the last good one.
- [INC-20261209-008 · data_service_down](INC-20261209-008-data_service_down.md): the database stopped; flagged for a human and left untouched.

All eight from the session:

| incident | diagnosis | outcome | time to recover | SLO probe failing |
|---|---|---|---|---|
| INC-20261209-001 | `container_down` | resolved | 12.0 s | 0.0 s |
| INC-20261209-002 | `memory_high` | resolved | 14.1 s | 2.1 s |
| INC-20261209-003 | `disk_high` | resolved | 12.0 s | 0.0 s |
| INC-20261209-004 | `db_blocked` | resolved | 12.0 s | 2.0 s |
| INC-20261209-005 | `bad_release` | resolved | 16.0 s | 4.0 s |
| INC-20261209-006 | `container_down` | resolved | 13.4 s | 2.2 s |
| INC-20261209-007 | `queue_backlog` | resolved | 37.0 s | 0.0 s |
| INC-20261209-008 | `data_service_down` | escalated | — | 2.0 s |
