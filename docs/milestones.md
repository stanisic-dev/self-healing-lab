# Milestones

Each milestone lists its issues as `- [x] #title (labels)`. `tools/gh-bootstrap.json` holds the
same data in machine form for creating real GitHub milestones and issues.

## M1 · App that breaks (v0.1.0)
- [x] Order API with readiness, metrics and release config (area:app, type:feature)
- [x] Queue worker with scratch artefacts (area:app, type:feature)
- [x] Static shop page with live status (area:app, type:feature)

## M2 · Operator core (v0.2.0)
- [x] Incident state machine with a transition table (area:operator, type:feature)
- [x] Detection with cause-over-symptom correlation (area:operator, type:feature)
- [x] Runbook loader with validation (area:runbooks, type:feature)
- [x] Guard: limits, protected volumes, path allow-list, dry-run, audit (area:operator, type:feature)
- [x] Postmortems in JSON and markdown (area:operator, type:feature)

## M3 · Chaos and observability (v0.3.0)
- [x] Seven faults behind a CLI and an HTTP endpoint (area:chaos, type:feature)
- [x] Compose stack with resource limits (area:stack, type:feature)
- [x] Prometheus + provisioned Grafana dashboard (area:observability, type:feature)

## M4 · Tested (v0.4.0, v0.5.0)
- [x] Unit tests on a fake platform and fake clock, coverage gate (area:operator, type:test)
- [x] A persisting escalated fault must page once (area:operator, type:bug)
- [x] Specific causes must win over the generic not-ready symptom (area:operator, type:bug)
- [x] Integration test: real faults, recovery within the SLO (area:stack, type:test)

## M5 · Show it (v0.9.0, v1.0.0)
- [x] Recorded chaos session and three sample postmortems (area:docs, type:docs)
- [x] Replay page on GitHub Pages with an e2e test (area:site, type:feature)
- [x] ADRs, architecture, roadmap (area:docs, type:docs)
- [x] Release workflow: tag → images → GitHub Release (area:ci, type:chore)

## M6 · Next (open)
- [ ] Scale-in runbook after the backlog is gone (area:runbooks, type:feature)
- [ ] Loki with incident ids on operator log lines (area:observability, type:feature)
- [ ] Offline replay of a recording through the engine (area:operator, type:feature)
- [ ] Read replica with an approval-gated promotion runbook (area:runbooks, type:feature)
