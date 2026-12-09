"""Turn a recorded session into site/session.json for the replay page.

    python tools/build_replay.py recordings site/session.json

Input: recordings/faults.json (from chaos_session.py) and recordings/reports/ (the operator's
reports volume: recordings/session.jsonl and the postmortems).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(src: Path, out: Path) -> None:
    reports = src / "reports"
    lines = [
        json.loads(x) for x in (reports / "recordings" / "session.jsonl").read_text().splitlines()
    ]
    faults = json.loads((src / "faults.json").read_text())
    t_start = next(f["t"] for f in faults if f["kind"] == "session_start") - 5
    t_end = next(f["t"] for f in faults if f["kind"] == "session_end") + 5

    def rel(t: float) -> float:
        return round(t - t_start, 2)

    ticks = []
    events = []
    seen = set()
    for x in lines:
        if not t_start <= x["t"] <= t_end:
            continue
        if x["type"] == "tick":
            ticks.append(
                {
                    "t": rel(x["t"]),
                    "s": {k: v for k, v in x["services"].items() if k not in {"grafana"}},
                    "ms": x["ready_ms"],
                    "code": x["ready_code"],
                    "rss": x["api_rss_mb"],
                    "disk": x["scratch_ratio"],
                    "q": x["queue_depth"],
                    "w": x["workers"],
                    "rel": x["release"],
                    "f": x["findings"],
                }
            )
        else:
            key = (x["incident"], x["t"], x["msg"])
            if key in seen:
                continue
            seen.add(key)
            events.append(
                {
                    "t": rel(x["t"]),
                    "inc": x["incident"],
                    "kind": x["kind"],
                    "state": x["state"],
                    "msg": x["msg"],
                }
            )
    events.sort(key=lambda e: e["t"])
    incidents = []
    for j in sorted(reports.glob("INC-*.json")):
        d = json.loads(j.read_text())
        if not t_start <= d["first_seen_at"] <= t_end:
            continue
        incidents.append(
            {
                "id": d["id"],
                "code": d["diagnosis"],
                "target": d["target"],
                "state": d["state"],
                "start": rel(d["first_seen_at"]),
                "end": rel(d["closed_at"]) if d["closed_at"] else None,
                "ttr": d["time_to_recover_s"],
                "slo_bad_s": d["slo_bad_s"],
                "runbooks": d["runbooks_tried"],
                "actions": [
                    {"t": rel(a["t"]), "action": a["action"], "detail": a.get("detail", "")}
                    for a in d["actions"]
                ],
                "md": j.with_suffix(".md").read_text(),
            }
        )
    marks = [
        {
            "t": rel(f["t"]),
            "kind": f["kind"],
            "fault": f.get("fault"),
            "story": f.get("story") or f.get("detail"),
            "detail": f.get("detail"),
        }
        for f in faults
        if f["kind"] in {"fault", "human"}
    ]
    data = {
        "recorded_at": t_start + 5,
        "duration": rel(t_end),
        "ticks": ticks,
        "events": events,
        "faults": marks,
        "incidents": incidents,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":")))
    print(f"{out}: {len(ticks)} ticks, {len(events)} events, {len(incidents)} incidents")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
