# ADR 0004: Verify every action against the SLO probe

- Status: accepted
- Date: 2026-11-07

## Context

"The restart command returned 0" is not recovery. A container can start and crash again, a
rollback can land on another broken config, a cleared disk can fill again in seconds. Early
versions closed incidents as soon as the action succeeded and reported recoveries that had
not happened.

## Decision

An incident is resolved only when, for the runbook's `stable_s` window (6–8 s here):

1. the finding that opened it is no longer detected (or, for backlogs, the queue is
   measurably draining), **and**
2. the SLO probe passes: `GET /readyz` answers 200 within the latency budget (1000 ms).

If that does not happen within `within_s`, the attempt failed: the next attempt runs after its
back-off, then the fallback runbook, then a human. The time the probe was failing and the
worst latency seen are recorded per incident and printed in the postmortem.

## Consequences

- Recovery numbers in the postmortems are honest: first signal to verified recovery.
- Verification costs time (the stability window), which is the price of not flapping.
- The integration test asserts recovery within 60 s of the fault using the same definition.
