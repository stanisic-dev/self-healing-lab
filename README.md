<!-- self-healing-lab · README styled per stanisic-dev README-STYLE.md -->
<p align="center">
  <a href="https://stanisic-dev.github.io/self-healing-lab/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/media/banner-dark.png">
      <source media="(prefers-color-scheme: light)" srcset="docs/media/banner-light.png">
      <img alt="self-healing-lab — Services break. An operator heals them." src="docs/media/banner-dark.png" width="100%">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://github.com/stanisic-dev/self-healing-lab/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/stanisic-dev/self-healing-lab/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2ea44f?style=flat-square"></a>
  <a href="https://github.com/stanisic-dev/self-healing-lab/releases"><img alt="Release" src="https://img.shields.io/github/v/release/stanisic-dev/self-healing-lab?style=flat-square&color=ff8a3d"></a>
  <a href="https://github.com/stanisic-dev/self-healing-lab"><img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-3776ab?style=flat-square&logo=python&logoColor=white"></a>
  <a href="https://stanisic-dev.github.io/self-healing-lab/"><img alt="Live demo" src="https://img.shields.io/badge/demo-live-ff5a1f?style=flat-square&logo=googlechrome&logoColor=white"></a>
  <a href="https://github.com/stanisic-dev/self-healing-lab"><img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-app-009688?style=flat-square"></a>
  <a href="https://github.com/stanisic-dev/self-healing-lab"><img alt="Postgres" src="https://img.shields.io/badge/Postgres-16-336791?style=flat-square"></a>
  <a href="https://github.com/stanisic-dev/self-healing-lab"><img alt="Redis" src="https://img.shields.io/badge/Redis-7-DC382D?style=flat-square"></a>
  <a href="https://github.com/stanisic-dev/self-healing-lab"><img alt="Prometheus" src="https://img.shields.io/badge/Prometheus-metrics-E6522C?style=flat-square"></a>
  <a href="https://github.com/stanisic-dev/self-healing-lab"><img alt="Grafana" src="https://img.shields.io/badge/Grafana-dashboard-F46800?style=flat-square"></a>
</p>

# self-healing-lab

**Services break. An operator heals them.**

A runnable SRE lab. One `docker compose up` gives you a small shop (API, worker, web, Postgres,
Redis), Prometheus and Grafana, a **chaos** service that breaks things on purpose, and an
**operator** that notices, decides, fixes, checks that the fix actually worked, and writes the
postmortem.

**Replay of a recorded session:** https://stanisic-dev.github.io/self-healing-lab/ — eight faults
injected into a running stack, one after another, nobody touching it except the operator.

https://github.com/stanisic-dev/self-healing-lab/raw/main/docs/media/hero.mp4

<p align="center">
  <a href="https://stanisic-dev.github.io/self-healing-lab/"><img alt="Open the live demo" src="https://img.shields.io/badge/%E2%96%B6%20%20Live%20demo-stanisic--dev.github.io%2Fself--healing--lab-ff5a1f?style=for-the-badge"></a>
</p>

![Replay page](docs/media/replay.png)

<p><img src="docs/media/replay-light.png" width="68%" alt="Replay page, light theme"> <img src="docs/media/replay-phone.png" width="28%" alt="Replay page on a phone"></p>

## Where it comes from

I run my own infrastructure with an ops assistant I wrote, OMNIX. One of its jobs is the night
shift: watch a few dozen services, fix what it safely can, write down what happened, and hand
me the rest in the morning. Over time that part settled into a fixed shape (diagnose → act →
verify → report), and most of its rules came from nights when the automation itself was the
problem: a restart loop that hid the real error, a "fixed" that was not verified, a page storm
from a fault that never went away.

This repository is an independent, from-scratch version of that shape, small enough to read in
an evening and complete enough to run: real containers, real faults, real recovery numbers.

## Quick start

```bash
git clone https://github.com/stanisic-dev/self-healing-lab && cd self-healing-lab
make install up            # venv with the CLI tools, then the whole stack (Docker)
.venv/bin/shl-chaos kill   # break something, then watch http://localhost:3000 and :9200/status
```

Other faults: `leak`, `disk-fill`, `slow-db`, `bad-deploy`, `dep-down --target redis`,
`load-burst`, `dep-down --target postgres`. Postmortems land in the `reports` volume:
`docker compose -p shl -f stack/docker-compose.yml exec operator ls /reports`.
`make down` removes everything, volumes included.

## What it does

- **Seven faults** behind a CLI and an HTTP endpoint: kill a container, memory leak, fill a
  capped disk, lock a table in a long transaction, deploy a bad release, stop a dependency,
  flood the queue.
- **Detection that finds the cause, not every symptom.** A stopped Redis also makes the API
  unready; that is one incident, not three. Generic symptoms wait one tick so the specific cause
  wins.
- **An explicit incident state machine** (`detected → diagnosed → mitigating → verifying →
  resolved | escalated | observed`). There is no edge from "acted" to "resolved".
- **Runbooks as YAML, actions as code.** Eight runbooks: restart with back-off, roll back to the
  last good release, clear temp and rotate, scale the worker, end a lock-holding session, flag
  the database, and two with fallbacks.
- **Every fix is verified** against an SLO probe (`/readyz` 200 within 1 s) for a stability
  window before the incident is closed.
- **Guardrails:** at most 20 actions an hour and 6 per incident key, nothing ever touches a
  service that mounts a data volume, file actions only inside an allow-list, dry-run mode, and an
  audit log of every decision.
- **Postmortems** in JSON and markdown: summary, what was seen, diagnosis, timeline, actions,
  verification, follow-ups. Three real ones are in [docs/postmortems](docs/postmortems).
- **Pluggable notifiers** (stdout, webhook) and an **optional model summary** (bring your own
  OpenAI-compatible key, off by default, advisory text only; it never chooses an action).
- **Prometheus metrics and a provisioned Grafana dashboard** with incident annotations.

![Grafana during an incident](docs/media/grafana-incident.png)

## Architecture

```mermaid
flowchart LR
  chaos[chaos] -. faults .-> app
  subgraph app[App]
    web --> api --> pg[(postgres)]
    api --> redis[(redis)]
    worker --> redis
    worker --> pg
  end
  op[operator] -- snapshot every 2 s --> app
  op -- guarded actions --> app
  op --> rep[(postmortems · audit · recording)]
  prom[prometheus] -. scrape .-> app & op
  prom --> graf[grafana]
```

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the decision records in
[docs/adr](docs/adr): runbooks as code, the state machine, no automatic action on data,
SLO-driven verification, blast-radius limits, reading signals at the source.

| fault | diagnosis | what the operator did in the recording | time to verified recovery |
|---|---|---|---|
| `kill --target worker` | `container_down` | started worker (was exited) | 12 s |
| `leak` | `memory_high` | restarted api | 14 s |
| `disk-fill` | `disk_high` | cleared files under /scratch/tmp; rotated /scratch/worker.log, kept last 64 KB | 12 s |
| `slow-db` | `db_blocked` | ended 1 blocking session(s): [993] | 12 s |
| `bad-deploy` | `bad_release` | rolled back 1.1.0 -> 1.0.0 and restarted | 16 s |
| `dep-down --target redis` | `container_down` | started redis (was exited) | 13 s |
| `load-burst` | `queue_backlog` | scaled worker 1 -> 2 | 37 s |
| `dep-down --target postgres` | `data_service_down` | The primary database is down. The operator does not act on data services. Suggested: `docker compose -p shl start postgres` | escalated (by design) |

## Repository layout

```
apps/api, apps/worker, apps/web   the app that breaks
operator/                         the healer (+ pytest, fake platform, fake clock)
chaos/                            fault injection CLI + HTTP endpoint
runbooks/                         YAML runbooks
stack/                            compose file, Prometheus and Grafana provisioning
dashboards/                       Grafana dashboard (generated by tools/make_dashboard.py)
tests/integration/                real faults against the real stack
site/                             the replay page (+ Playwright e2e)
docs/                             architecture, ADRs, postmortems, roadmap, milestones
tools/                            session recorder, replay builder, dashboard generator
```

## Tests

- `make verify`: ruff, ruff format, mypy `--strict`, 94 unit tests with a coverage gate (85 %, currently 98 %).
  Every engine path runs on a fake platform and a fake clock: retries with growing back-off,
  fallbacks, dry-run, the hourly limit, a refused data-service action, a held escalation.
- `make integration`: brings the compose stack up, kills the worker, ships a bad release, locks
  the orders table, fills the scratch disk and stops Postgres. It asserts a verified recovery
  within 60 s for each (and an untouched, escalated database), then tears the stack down. CI runs
  it on every push.
- `site/e2e`: Playwright checks for the replay page at 1440, 768 and 390 px.

## Tech stack

- Python 3.11–3.13, FastAPI
- Postgres 16, Redis 7, Docker Compose
- Prometheus metrics + Grafana dashboard
- pytest, GitHub Actions, GitHub Pages replay

## Limits

- It is a lab: the Docker socket is mounted into the operator and chaos containers, which is
  root on the host. Run it on your machine or a throwaway VM ([SECURITY.md](SECURITY.md)).
- One host, one compose project. The `Platform` interface is where a Kubernetes adapter would go.
- The operator scales workers up but not back down yet; that is next on the
  [roadmap](docs/ROADMAP.md).
- Detection is thresholds plus a cause table. That covers the faults here; it is not anomaly
  detection.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Issues and pull requests are welcome. Please keep changes small and run the tests before opening a PR; a bug report with a failing input is the most useful thing you can send me.

## Licence

MIT © Stanišić (stanisic-dev)

---

<p align="center">
  <a href="https://github.com/stanisic-dev"><img alt="stanisic-dev" src="docs/media/banner-mark.svg" width="28" height="28"></a><br>
  <sub>Part of the <a href="https://github.com/stanisic-dev"><b>stanisic-dev</b></a> portfolio · built by Stanišić in Belgrade · <a href="mailto:stanisic.dev@gmail.com">stanisic.dev@gmail.com</a></sub>
</p>
