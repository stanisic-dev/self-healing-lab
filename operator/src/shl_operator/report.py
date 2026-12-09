"""Postmortems: one JSON file for machines and one markdown file for people, per incident."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .incident import Incident
from .runbooks import Library


def _ts(t: float, base: float) -> str:
    return f"+{t - base:6.1f}s"


def _wall(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def markdown(inc: Incident, library: Library | None = None) -> str:
    d = inc.to_dict()
    base = inc.first_seen_at
    ttr = d["time_to_recover_s"]
    rb = library.by_name.get(inc.runbook or "") if library else None
    lines = [
        f"# {inc.id}: {inc.finding.code} on {inc.finding.target}",
        "",
        "| | |",
        "|---|---|",
        f"| Outcome | **{inc.state.value}** |",
        f"| First seen | {_wall(base)} |",
        f"| Time to recover | {'n/a' if ttr is None else f'{ttr:.1f} s'} |",
        f"| SLO probe failing | {d['slo_bad_s']:.1f} s"
        + (f" (worst {d['worst_probe_ms']} ms)" if d["worst_probe_ms"] else "")
        + " |",
        f"| Runbooks | {', '.join(inc.tried) or 'none'} |",
        f"| Actions | {sum(1 for a in inc.actions if 'refused' not in a)} |",
        "",
        "## Summary",
        "",
        _summary(inc),
        "",
    ]
    if inc.llm_summary:
        lines += ["## Model summary (advisory)", "", inc.llm_summary.strip(), ""]
    lines += ["## What the operator saw", "", f"- {inc.finding.evidence}"]
    lines += [f"- related: {r}" for r in inc.related]
    if rb and rb.explain:
        lines += ["", "## Diagnosis", "", rb.explain]
    lines += ["", "## Timeline", "", "| t | state | event |", "|---|---|---|"]
    for e in inc.timeline:
        msg = str(e["msg"]).replace("|", "\\|")
        lines.append(f"| {_ts(e['t'], base)} | {e['state']} | {msg} |")
    lines += ["", "## Actions", ""]
    if not inc.actions:
        lines.append("None.")
    for a in inc.actions:
        if "refused" in a:
            lines.append(f"- `{a['action']}` refused by the guard: {a['refused']}")
        else:
            mark = "ok" if a["ok"] else "failed"
            lines.append(f"- `{a['action']}` on `{a['service']}` ({mark}): {a['detail']}")
    lines += ["", "## Verification", ""]
    if inc.state.value == "resolved":
        lines.append(
            "The finding that opened the incident stopped appearing and the SLO probe "
            "(`/readyz` 200 within budget) held for the runbook's stability window."
        )
    elif inc.state.value == "observed":
        lines.append("Dry-run: nothing was changed, so nothing was verified.")
    else:
        lines.append("Not verified: the incident was handed to a human.")
    follow = list(rb.follow_up) if rb else []
    if follow:
        lines += ["", "## Follow-ups", ""] + [f"- [ ] {f}" for f in follow]
    return "\n".join(lines) + "\n"


def _summary(inc: Incident) -> str:
    ttr = inc.time_to_recover_s
    did = "; ".join(a["detail"] for a in inc.actions if a.get("ok")) or "no action"
    if inc.state.value == "resolved":
        return (
            f"`{inc.finding.target}` showed `{inc.finding.code}` ({inc.finding.evidence}). "
            f"The operator ran {', '.join(inc.tried)}: {did}. "
            f"Recovery was verified {ttr:.0f} s after the first signal."
        )
    if inc.state.value == "observed":
        return f"Dry-run. The operator would have run {', '.join(inc.tried)}."
    last = inc.timeline[-1]["msg"] if inc.timeline else ""
    return (
        f"`{inc.finding.target}` showed `{inc.finding.code}` ({inc.finding.evidence}). "
        f"Escalated to a human: {last}"
    )


def write(inc: Incident, out_dir: Path, library: Library | None = None) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{inc.id}-{inc.finding.code}"
    j = out_dir / f"{stem}.json"
    m = out_dir / f"{stem}.md"
    data: dict[str, Any] = inc.to_dict()
    j.write_text(json.dumps(data, indent=2) + "\n")
    m.write_text(markdown(inc, library))
    return j, m
