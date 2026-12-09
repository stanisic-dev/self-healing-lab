# INC-20261209-004: db_blocked on postgres

| | |
|---|---|
| Outcome | **resolved** |
| First seen | 2026-12-09 12:38:36 UTC |
| Time to recover | 12.0 s |
| SLO probe failing | 2.0 s (worst 922.5 ms) |
| Runbooks | db-lock |
| Actions | 1 |

## Summary

`postgres` showed `db_blocked` (1 session(s) hold an exclusive table lock, oldest 4s). The operator ran db-lock: ended 1 blocking session(s): [993]. Recovery was verified 12 s after the first signal.

## What the operator saw

- 1 session(s) hold an exclusive table lock, oldest 4s

## Diagnosis

Queries on the table wait behind one session that took an exclusive lock and kept its transaction open. Ending that session rolls back its uncommitted work only; committed data is untouched. Sessions named like migrations or dumps are never ended.

## Timeline

| t | state | event |
|---|---|---|
| +   0.0s | detected | db_blocked on postgres: 1 session(s) hold an exclusive table lock, oldest 4s |
| +   2.0s | detected | Queries on the table wait behind one session that took an exclusive lock and kept its transaction open. Ending that session rolls back its uncommitted work only; committed data is untouched. Sessions named like migrations or dumps are never ended. |
| +   2.0s | diagnosed | diagnosis db_blocked, runbook db-lock |
| +   4.0s | mitigating | attempt 1/2 of db-lock |
| +   4.0s | mitigating | ended 1 blocking session(s): [993] |
| +   4.0s | verifying | verifying |
| +  12.0s | resolved | verified: cleared and SLO held for 6s |

## Actions

- `terminate_db_blockers` on `postgres` (ok): ended 1 blocking session(s): [993]

## Verification

The finding that opened the incident stopped appearing and the SLO probe (`/readyz` 200 within budget) held for the runbook's stability window.

## Follow-ups

- [ ] Find the code path that opened the long transaction.
- [ ] Consider lock_timeout and idle_in_transaction_session_timeout on the role.
