# ADR 0003: No automatic action on data

- Status: accepted
- Date: 2026-11-05

## Context

Most self-healing actions are cheap to undo: a restarted stateless container comes back the
same. Actions on stateful services are not. Restarting a database whose volume is in trouble,
promoting a replica that is behind, or "cleaning up" the wrong directory can turn a short
outage into data loss, and an automated system does it at machine speed.

## Decision

- The guard derives the set of **data services** from the containers' mounted volumes: any
  service that mounts a volume listed in `protected_volumes` (here `pgdata`).
- Container, scratch, scaling and config actions on a data service are **refused**, even if a
  runbook asks for them. A database that is down gets the `db-primary-down` runbook, which only
  flags it with a suggested command. Read-replica failover is in the same category: flagged,
  never automatic.
- File actions are limited to an allow-list of paths (`/scratch/tmp`, `/scratch/worker.log`);
  `..` is refused outright.
- One narrow exception, written down here so it is not a loophole: ending a database
  **session** that holds an exclusive lock (`terminate_db_blockers`). It rolls back that
  session's uncommitted work and nothing else. Sessions named like migrations or dumps are
  never ended.

## Consequences

- Some incidents wait for a human. The integration test asserts that a stopped Postgres is
  escalated and left exactly as it was.
- The rule is enforced in one place (the guard) and logged in the audit file, so a new runbook
  cannot bypass it by accident.
