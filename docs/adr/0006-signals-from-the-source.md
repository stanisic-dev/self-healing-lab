# ADR 0006: The operator reads signals directly, Prometheus is for people

- Status: accepted
- Date: 2026-11-10

## Context

The operator could query Prometheus for everything. That would add a scrape interval of lag
to every decision and make the healer depend on the monitoring stack being up.

## Decision

The operator builds its snapshot directly: the Docker API for container state, the API's
readiness endpoint as the SLO probe, the app's `/metrics` text for memory, scratch and queue,
and `pg_locks` for lock holders. Prometheus and Grafana scrape the same endpoints plus the
operator's own metrics, for humans and for the dashboard.

## Consequences

- Killing Prometheus does not blind the operator.
- Two readers of the same metrics; the metric names are the contract and are kept stable.
