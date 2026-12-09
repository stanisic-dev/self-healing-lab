# INC-20261209-008: data_service_down on postgres

| | |
|---|---|
| Outcome | **escalated** |
| First seen | 2026-12-09 12:41:50 UTC |
| Time to recover | n/a |
| SLO probe failing | 2.0 s (worst 34.2 ms) |
| Runbooks | db-primary-down |
| Actions | 1 |

## Summary

`postgres` showed `data_service_down` (postgres is exited). Escalated to a human: runbook hands this to a human

## What the operator saw

- postgres is exited

## Diagnosis

A stopped database might be stopped on purpose (maintenance, a restore in progress) or because its storage is in trouble. Restarting it, or promoting a read replica, can turn a short outage into data loss. The operator reports and steps back.

## Timeline

| t | state | event |
|---|---|---|
| +  -0.0s | detected | data_service_down on postgres: postgres is exited |
| +   2.0s | detected | A stopped database might be stopped on purpose (maintenance, a restore in progress) or because its storage is in trouble. Restarting it, or promoting a read replica, can turn a short outage into data loss. The operator reports and steps back. |
| +   2.0s | diagnosed | diagnosis data_service_down, runbook db-primary-down |
| +   4.0s | mitigating | attempt 1/1 of db-primary-down |
| +   4.0s | mitigating | The primary database is down. The operator does not act on data services. Suggested: `docker compose -p shl start postgres` |
| +   4.0s | escalated | runbook hands this to a human |

## Actions

- `flag` on `postgres` (ok): The primary database is down. The operator does not act on data services. Suggested: `docker compose -p shl start postgres`

## Verification

Not verified: the incident was handed to a human.

## Follow-ups

- [ ] Check the database logs and the volume before starting it.
- [ ] If a replica exists, decide by hand whether to promote it.
