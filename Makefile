# One entry point for everything. `make verify` is what CI runs.
PY ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
COMPOSE := docker compose -p shl -f stack/docker-compose.yml

.PHONY: dev install lint fmt typecheck test cov build up down integration verify demo clean

$(BIN)/python:
	$(PY) -m venv $(VENV)

install: $(BIN)/python
	$(BIN)/pip install -q -e operator -e chaos -r requirements-dev.txt

dev: up
	@echo "web      http://localhost:8080"
	@echo "api      http://localhost:8000/docs"
	@echo "grafana  http://localhost:3000  (dashboard: Self-healing lab)"
	@echo "chaos    $(BIN)/shl-chaos --help"

lint:
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

fmt:
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .

typecheck:
	$(BIN)/mypy

test:
	$(BIN)/pytest -q -m "not integration"

cov:
	$(BIN)/pytest -q -m "not integration" --cov=shl_operator --cov=shl_chaos --cov-report=term-missing --cov-fail-under=85

build:
	$(COMPOSE) build

up:
	$(COMPOSE) up -d --build --wait

down:
	$(COMPOSE) down -v --remove-orphans

integration:
	$(BIN)/pytest -q -m integration tests/integration

verify: lint typecheck cov

demo:
	$(BIN)/python tools/build_replay.py recordings/session.json site/session.json

clean:
	rm -rf $(VENV) .pytest_cache .ruff_cache .mypy_cache .coverage
