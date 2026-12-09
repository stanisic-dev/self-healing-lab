# ADR 0001: Runbooks as code

- Status: accepted
- Date: 2026-11-02

## Context

My first version of the healer was a single function per fault: if the worker is down,
restart it; if the disk is full, delete files. Each new fault meant new branching logic
somewhere in the loop, and nobody could read, from one place, what the system was allowed
to do about a given problem. Reviews were about Python control flow instead of about the
decision itself.

## Decision

Split every remedy into two layers:

- **YAML runbooks** (`runbooks/*.yaml`) say *what* happens: which finding they match, the
  ordered steps, how to verify, how many attempts with which back-off, where to fall back,
  the human explanation and the follow-ups that go into the postmortem.
- **Python actions** (`operator/src/shl_operator/actions.py`) say *how*: each is a small class
  with `intent()` (what it would touch, for the guard) and `run()` (do it).

Runbooks are validated on load: unknown actions, empty steps, broken fallback references,
unknown verify conditions and silly attempt counts fail fast. `shl-operator check-runbooks`
runs the same validation in CI.

## Consequences

- A runbook change is a readable diff a reviewer can judge without reading the engine.
- New actions still need code and tests; that is deliberate, because actions are where the
  blast radius lives.
- YAML cannot express arbitrary logic. When a runbook wants a condition, it becomes a named
  verify condition or a new finding code, not a template language.
