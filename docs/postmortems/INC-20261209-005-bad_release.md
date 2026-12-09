# INC-20261209-005: bad_release on api

| | |
|---|---|
| Outcome | **resolved** |
| First seen | 2026-12-09 12:39:02 UTC |
| Time to recover | 16.0 s |
| SLO probe failing | 4.0 s (worst 21.3 ms) |
| Runbooks | bad-release |
| Actions | 1 |

## Summary

`api` showed `bad_release` (release 1.1.0 never passed readiness (db=None, redis=None)). The operator ran bad-release: rolled back 1.1.0 -> 1.0.0 and restarted. Recovery was verified 16 s after the first signal.

## What the operator saw

- release 1.1.0 never passed readiness (db=None, redis=None)

## Diagnosis

The API is running but not ready, and its release has never passed readiness. The last release that did is known, so rolling back is a small, reversible step.

## Timeline

| t | state | event |
|---|---|---|
| +  -0.0s | detected | bad_release on api: release 1.1.0 never passed readiness (db=None, redis=None) |
| +   2.0s | detected | The API is running but not ready, and its release has never passed readiness. The last release that did is known, so rolling back is a small, reversible step. |
| +   2.0s | diagnosed | diagnosis bad_release, runbook bad-release |
| +   4.0s | mitigating | attempt 1/2 of bad-release |
| +   4.0s | mitigating | rolled back 1.1.0 -> 1.0.0 and restarted |
| +   4.0s | verifying | verifying |
| +  16.0s | resolved | verified: cleared and SLO held for 8s |

## Actions

- `rollback_release` on `api` (ok): rolled back 1.1.0 -> 1.0.0 and restarted

## Verification

The finding that opened the incident stopped appearing and the SLO probe (`/readyz` 200 within budget) held for the runbook's stability window.

## Follow-ups

- [ ] Diff the bad release config against the last good one.
- [ ] Add a pre-deploy readiness check so the bad config never becomes current.
