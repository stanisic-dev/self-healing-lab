# Contributing

Thanks for looking. The project is small on purpose; changes that keep it readable are the
easiest to merge.

## Setup

```bash
make install      # venv + editable operator and chaos packages + dev tools
make verify       # ruff, ruff format --check, mypy --strict, pytest with coverage gate
make up           # the whole stack (Docker), then: .venv/bin/shl-chaos kill
make integration  # the real-stack test (brings the stack up and down itself)
```

## Adding a runbook

1. Write the YAML in `runbooks/`. Use only existing actions where you can.
2. `.venv/bin/shl-operator check-runbooks runbooks` must pass.
3. Add an engine test in `operator/tests/test_engine.py` that drives the fault on the fake
   clock and asserts the final state and the actions taken.
4. If the fault can be injected, add it to `chaos/` and to the integration test.

## Adding an action

Actions are where the blast radius lives. A new action needs an `intent()` that tells the guard
exactly what it touches (service, kind, paths), a unit test for success and failure, and a line
in `docs/ARCHITECTURE.md`. Anything that touches a data volume will be refused by the guard;
that is ADR 0003, and changing it needs a new ADR.

## Commits and PRs

Conventional commits (`feat(operator): …`, `fix(chaos): …`, `docs: …`). One logical change
per PR, with tests. CI must be green.
