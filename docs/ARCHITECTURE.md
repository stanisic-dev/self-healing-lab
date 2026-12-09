# Architecture

The lab is three groups of containers in one compose project (`shl`):

- **the app that breaks:** `api` (FastAPI), `worker` (queue consumer), `web` (static page behind
  nginx), `postgres`, `redis`;
- **the observability stack:** `prometheus` scrapes the app and the operator, `grafana` shows one
  provisioned dashboard; logs are structured JSON on stdout;
- **the two outsiders:** `chaos` injects faults, `operator` heals them.

```mermaid
flowchart LR
  subgraph app[App]
    web[web<br/>nginx] --> api[api<br/>FastAPI]
    api --> pg[(postgres<br/>pgdata volume)]
    api --> rd[(redis<br/>queue)]
    worker[worker] --> rd
    worker --> pg
    worker --- scratch[/scratch<br/>64 MB tmpfs/]
  end
  subgraph obs[Observability]
    prom[prometheus] --> graf[grafana]
  end
  chaos[chaos<br/>CLI + HTTP] -. kill / leak / fill / lock / deploy / stop / burst .-> app
  op[operator] -- snapshot: docker API, /readyz, /metrics, pg_locks --> app
  op -- restart / rollback / clear / scale / end session --> app
  op --> reports[(reports volume<br/>postmortems, audit, recording)]
  op --> notify[notifiers<br/>stdout / webhook]
  prom -. scrape .-> api & worker & op
  rel[(releases volume)] --- api
  op --- rel
  chaos --- rel
```

## The operator loop

```mermaid
flowchart TD
  S[collect snapshot] --> D[detect findings<br/>thresholds + cause-over-symptom]
  D --> C{confirmed for N ticks?}
  C -- no --> S
  C -- yes --> O{open incident<br/>for this key?}
  O -- no --> N[open incident: DETECTED] --> R[match runbook: DIAGNOSED]
  O -- yes --> A
  R --> A[MITIGATING: for each step<br/>guard.check → action.run → audit]
  A --> V[VERIFYING: finding gone<br/>AND SLO probe ok for stable_s]
  V -- ok --> OK[RESOLVED → postmortem + notify]
  V -- timeout --> T{attempts left?}
  T -- yes --> A
  T -- no --> F{fallback runbook?}
  F -- yes --> A
  F -- no --> E[ESCALATED → postmortem + notify]
```

One tick every 2 seconds. `Engine.tick(snapshot)` does no I/O of its own: every side effect goes
through the `Platform` interface (Docker + Postgres in production, a fake in tests), the
`Guard` (limits, dry-run, audit) and a `Notifier`.

## Faults and what heals them

| fault (`shl-chaos …`) | finding | runbook | action | verified by |
|---|---|---|---|---|
| `kill --target worker` | `container_down:worker` | restart-crashed-container | start the container, back-off 0/10/30 s | container running + SLO |
| `leak` | `memory_high:api` | memory-leak | restart api | RSS under threshold + SLO |
| `disk-fill` | `disk_high:worker` | disk-fill | delete `/scratch/tmp/*`, keep the log tail | scratch < 85 % + SLO |
| `slow-db` | `db_blocked:postgres` | db-lock | end the lock-holding session | readiness answers + SLO |
| `bad-deploy` | `bad_release:api` | bad-release | point `current.json` at the last good release, restart | readiness + SLO |
| `dep-down --target redis` | `container_down:redis` | restart-crashed-container | start redis | container running + SLO |
| `load-burst` | `queue_backlog:worker` | queue-backlog | add a worker (max 3) | queue draining + SLO |
| `dep-down --target postgres` | `data_service_down:postgres` | db-primary-down | **flag only** | escalated to a human |

## Detection: one fault, one incident

A stopped Redis also makes the API not ready and the queue unreadable. `detect.py` keeps a
short table of symptoms and the causes that explain them (`EXPLAINED_BY`); when a cause is
present in the same snapshot the symptom is dropped. Generic symptoms (`api_not_ready`) need
one more confirming tick than specific ones, so a one-second-old lock is diagnosed as a lock,
not as "restart the API". While an incident is mitigating a service, new findings on that
service attach to it as `related` (a restart looks like a crash for a few seconds).

## Releases

A release is an image tag plus a config document in the `releases` volume:
`<tag>.json`, `current.json` (active) and `good.json` (tags that held readiness for 15 s). A
deploy writes a new `current.json` and restarts the API. Rollback copies the newest good
release that is not the current one over `current.json` and restarts. In the lab the bad
release ships the same image with a wrong database host, which is the failure I see most often
in practice.

## Outputs

- `/reports/INC-…-<code>.json` and `.md`: the postmortem (summary, what was seen, diagnosis,
  timeline, actions, verification, follow-ups, optional model summary);
- `/reports/audit.jsonl`: every guard decision and action;
- `/reports/recordings/session.jsonl`: one line per tick and per timeline event, the input for
  the replay page;
- `GET :9200/status` and `GET :9200/metrics`.
