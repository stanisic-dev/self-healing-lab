"""Generate dashboards/self-healing-lab.json. Editing the generator beats hand-editing JSON."""

from __future__ import annotations

import json
from pathlib import Path

DS = {"type": "prometheus", "uid": "prom"}


def ts(
    id_: int,
    title: str,
    exprs: list[tuple[str, str]],
    x: int,
    y: int,
    w: int = 12,
    unit: str = "short",
    h: int = 8,
    thresholds: list[tuple[str, float | None]] | None = None,
    maxv: float | None = None,
) -> dict:
    panel = {
        "id": id_,
        "type": "timeseries",
        "title": title,
        "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [
            {"refId": chr(65 + i), "expr": e, "legendFormat": leg, "datasource": DS}
            for i, (e, leg) in enumerate(exprs)
        ],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "custom": {"lineWidth": 2, "fillOpacity": 12, "showPoints": "never"},
            },
            "overrides": [],
        },
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom"},
            "tooltip": {"mode": "multi"},
        },
    }
    if thresholds:
        panel["fieldConfig"]["defaults"]["thresholds"] = {
            "mode": "absolute",
            "steps": [{"color": c, "value": v} for c, v in thresholds],
        }
        panel["fieldConfig"]["defaults"]["custom"]["thresholdsStyle"] = {"mode": "line+area"}
    if maxv is not None:
        panel["fieldConfig"]["defaults"]["max"] = maxv
    return panel


def stat(
    id_: int,
    title: str,
    expr: str,
    x: int,
    w: int = 4,
    unit: str = "short",
    steps: list[tuple[str, float | None]] | None = None,
    mappings: list | None = None,
) -> dict:
    return {
        "id": id_,
        "type": "stat",
        "title": title,
        "datasource": DS,
        "gridPos": {"x": x, "y": 0, "w": w, "h": 4},
        "targets": [{"refId": "A", "expr": expr, "datasource": DS}],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "mappings": mappings or [],
                "thresholds": {
                    "mode": "absolute",
                    "steps": [{"color": c, "value": v} for c, v in (steps or [("green", None)])],
                },
            },
            "overrides": [],
        },
        "options": {
            "colorMode": "background",
            "graphMode": "area",
            "textMode": "value_and_name",
            "reduceOptions": {"calcs": ["lastNotNull"]},
        },
    }


def main() -> None:
    okmap = [
        {
            "type": "value",
            "options": {
                "0": {"text": "BREACH", "color": "red"},
                "1": {"text": "OK", "color": "green"},
            },
        }
    ]
    panels = [
        stat(
            1,
            "SLO probe",
            "shl_operator_slo_ok",
            0,
            steps=[("red", None), ("green", 1)],
            mappings=okmap,
        ),
        stat(
            2,
            "Open incidents",
            "shl_operator_incidents_open",
            4,
            steps=[("green", None), ("orange", 1)],
        ),
        stat(
            3, "Resolved", 'sum(shl_operator_incidents_total{outcome="resolved"}) or vector(0)', 8
        ),
        stat(
            4,
            "Escalated",
            'sum(shl_operator_incidents_total{outcome="escalated"}) or vector(0)',
            12,
            steps=[("green", None), ("orange", 1)],
        ),
        stat(
            5,
            "Actions last hour",
            "shl_operator_actions_last_hour",
            16,
            steps=[("green", None), ("orange", 10), ("red", 20)],
        ),
        stat(
            6,
            "Median time to recover",
            "histogram_quantile(0.5, sum(rate("
            "shl_operator_time_to_recover_seconds_bucket[1h])) by (le))",
            20,
            unit="s",
        ),
        ts(
            7,
            "Readiness probe latency",
            [("shl_operator_probe_ms", "probe ms")],
            0,
            4,
            unit="ms",
            thresholds=[("green", None), ("red", 1000)],
        ),
        ts(
            8,
            "API requests by status",
            [("sum(rate(api_requests_total[30s])) by (code)", "{{code}}")],
            12,
            4,
            unit="reqps",
        ),
        ts(
            9,
            "API resident memory",
            [('process_resident_memory_bytes{job="api"}', "rss")],
            0,
            12,
            unit="bytes",
            thresholds=[("green", None), ("red", 160e6)],
        ),
        ts(
            10,
            "Worker scratch used",
            [("worker_scratch_used_ratio", "scratch")],
            12,
            12,
            unit="percentunit",
            thresholds=[("green", None), ("red", 0.85)],
            maxv=1,
        ),
        ts(
            11,
            "Queue depth",
            [("worker_queue_depth", "jobs waiting")],
            0,
            20,
            thresholds=[("green", None), ("red", 400)],
        ),
        ts(
            12,
            "Operator actions",
            [("sum(increase(shl_operator_actions_total[1m])) by (action)", "{{action}}")],
            12,
            20,
        ),
    ]
    dash = {
        "uid": "shl-main",
        "title": "Self-healing lab",
        "tags": ["self-healing-lab"],
        "timezone": "utc",
        "refresh": "5s",
        "schemaVersion": 39,
        "version": 1,
        "time": {"from": "now-15m", "to": "now"},
        "annotations": {
            "list": [
                {
                    "name": "Incidents closed",
                    "datasource": DS,
                    "enable": True,
                    "iconColor": "orange",
                    "expr": "changes(shl_operator_incidents_total[10s]) > 0",
                    "step": "5s",
                    "titleFormat": "{{diagnosis}} {{outcome}}",
                    "textFormat": "incident closed",
                }
            ]
        },
        "panels": panels,
    }
    out = Path(__file__).resolve().parent.parent / "dashboards" / "self-healing-lab.json"
    out.write_text(json.dumps(dash, indent=2) + "\n")
    print(out)


if __name__ == "__main__":
    main()
