# Roadmap

## Done (1.0.0)

- App, worker, web, Postgres, Redis in one compose project with resource limits
- Seven chaos faults behind a CLI and an HTTP endpoint
- Operator: snapshot → detection with cause-over-symptom → state machine → runbooks → guard → verify
- Eight runbooks, including flag-only handling for the database
- Postmortems (JSON + markdown), audit log, session recording
- Prometheus + one provisioned Grafana dashboard
- Optional BYOK model summary, off by default
- Unit tests (fake platform, fake clock), integration test on the real stack in CI
- Replay page of a recorded session on GitHub Pages

## Next

- Scale-in runbook: remove operator-added workers after the backlog has been empty for a while
- Loki for logs, with the incident id stamped on operator log lines
- Per-runbook SLO targets (latency budget per endpoint, not one global probe)
- `shl-operator replay recordings/session.jsonl` to re-run the engine offline against a recording
- A real read replica with a promotion runbook that stays behind a manual approval

## Later

- Kubernetes platform adapter behind the same `Platform` interface
- Approval flow for risky actions (chat button, expiring token)
- Learning which runbook usually works for a finding and ordering fallbacks by it
