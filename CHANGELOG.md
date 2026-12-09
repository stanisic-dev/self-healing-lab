# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-09

### Added
- Three postmortems from a real recorded session in `docs/postmortems/`.
- Replay page with the recorded session (timeline, status lights, sparklines, operator
  decisions, postmortems), dark and light theme, Playwright e2e test.
- Hero clip and Grafana screenshot taken during an incident.
- Release workflow: tag → build images → push to GHCR → GitHub Release with these notes.

## [0.9.0] - 2026-12-09

### Added
- `tools/chaos_session.py`: scripted session that injects all faults one after another and keeps
  the operator's reports.
- Six ADRs, architecture with diagrams, roadmap, contributing and security notes.

### Fixed
- The session recorder waits for each fault to surface before waiting for recovery.
- Grafana stat panels show the value only.

## [0.5.0] - 2026-12-09

### Added
- Integration test: brings up the compose stack, kills the worker, ships a bad release, locks
  the orders table, fills the scratch disk, stops Postgres; asserts verified recovery within 60 s
  (or escalation for the database) and that postmortems exist.
- `settle_s` on runbooks: a backlog that is draining is not reopened as a new incident.

### Fixed
- A one-second-old lock was diagnosed as a generic not-ready API and restarted the API. Generic
  symptoms now wait one tick longer, and lock holders are listed from one second of age.

## [0.4.0] - 2026-12-09

### Added
- Unit tests for the state machine, detection, runbooks, guard, actions, engine scenarios on a
  fake clock, reports, notifiers, collector, service and chaos (coverage gate 85 %).

### Fixed
- An escalated incident whose finding persisted reopened every tick. Escalated keys are now held
  until the finding clears.

## [0.3.0] - 2026-12-09

### Added
- Eight runbooks: crashed container, database down (flag only), memory leak, bad release, API
  not ready with fallback to rollback, disk fill, queue backlog, stuck worker, lock holder.
- `chaos`: kill, leak, disk-fill, slow-db, bad-deploy, dep-down, load-burst as CLI and HTTP.
- Compose stack with resource limits, Prometheus, Grafana with one provisioned dashboard.

## [0.2.0] - 2026-12-09

### Added
- Operator: snapshot model, incident state machine, detection, runbook loader, actions, guard
  (limits, protected volumes, path allow-list, dry-run, audit log), control loop with
  verification and fallbacks, notifiers (stdout, webhook), postmortems, optional BYOK summary,
  Docker platform, signal collector, status API and metrics.

## [0.1.0] - 2026-12-09

### Added
- Workspace scaffold, Makefile, shared ruff/mypy/pytest config.
- Order API, queue worker and static shop page.

[Unreleased]: https://github.com/stanisic-dev/self-healing-lab/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/stanisic-dev/self-healing-lab/compare/v0.9.0...v1.0.0
[0.9.0]: https://github.com/stanisic-dev/self-healing-lab/compare/v0.5.0...v0.9.0
[0.5.0]: https://github.com/stanisic-dev/self-healing-lab/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/stanisic-dev/self-healing-lab/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/stanisic-dev/self-healing-lab/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/stanisic-dev/self-healing-lab/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/stanisic-dev/self-healing-lab/releases/tag/v0.1.0
