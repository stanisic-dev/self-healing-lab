"""The operator process: config from the environment, the loop, an HTTP status endpoint,
Prometheus metrics and the session recorder used by the replay page."""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from . import llm, report
from .actions import REGISTRY
from .detect import Thresholds
from .engine import Engine, EngineConfig
from .guard import Guard, GuardConfig
from .incident import Incident
from .models import Snapshot
from .notify import MultiNotifier, Notifier, StdoutNotifier, WebhookNotifier
from .platform import Platform, ReleaseStore
from .runbooks import Library
from .signals import Collector

OPEN = Gauge("shl_operator_incidents_open", "Open incidents")
TOTAL = Counter("shl_operator_incidents_total", "Closed incidents", ["diagnosis", "outcome"])
ACTIONS = Counter("shl_operator_actions_total", "Actions run", ["action", "ok"])
SLO = Gauge("shl_operator_slo_ok", "1 when the SLO probe passes")
PROBE = Gauge("shl_operator_probe_ms", "Readiness probe latency in ms")
TTR = Histogram(
    "shl_operator_time_to_recover_seconds",
    "First signal to verified recovery",
    buckets=(5, 10, 20, 30, 45, 60, 90, 120, 300),
)
HOURLY = Gauge("shl_operator_actions_last_hour", "Actions counted by the blast-radius limit")
DRY = Gauge("shl_operator_dry_run", "1 in dry-run mode")
INITIAL_RELEASE = {
    "tag": "1.0.0",
    "db_host": "postgres",
    "db_name": "app",
    "redis_host": "redis",
    "queue": "jobs",
    "readiness_timeout_ms": 800,
}


def _env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    runbooks: Path
    reports: Path
    releases: Path
    recordings: Path | None
    audit: Path
    api_url: str
    worker_metrics_url: str
    dsn: str
    project: str
    interval_s: float
    dry_run: bool
    max_actions_per_hour: int
    webhook: str | None
    port: int

    @classmethod
    def from_env(cls) -> Settings:
        rec = os.environ.get("SHL_RECORDINGS")
        return cls(
            runbooks=Path(os.environ.get("SHL_RUNBOOKS", "/runbooks")),
            reports=Path(os.environ.get("SHL_REPORTS", "/reports")),
            releases=Path(os.environ.get("SHL_RELEASES", "/releases")),
            recordings=Path(rec) if rec else None,
            audit=Path(os.environ.get("SHL_AUDIT", "/reports/audit.jsonl")),
            api_url=os.environ.get("SHL_API_URL", "http://api:8000"),
            worker_metrics_url=os.environ.get("SHL_WORKER_METRICS", "http://worker:9101/metrics"),
            dsn=os.environ.get("SHL_DSN", "postgresql://app:app@postgres:5432/app"),
            project=os.environ.get("SHL_PROJECT", "shl"),
            interval_s=float(os.environ.get("SHL_INTERVAL_S", "2")),
            dry_run=_env_bool("SHL_DRY_RUN"),
            max_actions_per_hour=int(os.environ.get("SHL_MAX_ACTIONS_PER_HOUR", "20")),
            webhook=os.environ.get("SHL_WEBHOOK_URL") or None,
            port=int(os.environ.get("SHL_PORT", "9200")),
        )


class Recorder:
    """Appends one line per tick and one per timeline event, for the replay page."""

    def __init__(self, path: Path):
        path.mkdir(parents=True, exist_ok=True)
        self.file = path / "session.jsonl"
        self._seen: dict[str, int] = {}

    def write(self, snap: Snapshot, engine: Engine, findings: list[Any]) -> None:
        lines = [{"type": "tick", **snap.summary(), "findings": [f.key for f in findings]}]
        for inc in list(engine.open.values()) + engine.closed[-10:]:
            n = self._seen.get(inc.id, 0)
            for e in inc.timeline[n:]:
                lines.append({"type": "event", "incident": inc.id, "key": inc.key, **e})
            self._seen[inc.id] = len(inc.timeline)
        with self.file.open("a") as fh:
            for line in lines:
                fh.write(json.dumps(line, default=str) + "\n")


class Operator:
    def __init__(
        self, settings: Settings, platform: Platform, collector: Collector, notifier: Notifier
    ):
        self.settings = settings
        self.releases = ReleaseStore(settings.releases)
        self.releases.seed(INITIAL_RELEASE)
        self.library = Library.load_dir(settings.runbooks, REGISTRY)
        guard = Guard(
            GuardConfig(
                dry_run=settings.dry_run, max_actions_per_hour=settings.max_actions_per_hour
            ),
            audit_path=settings.audit,
        )
        self.engine = Engine(
            self.library,
            platform,
            self.releases,
            guard,
            notifier,
            Thresholds(),
            EngineConfig(id_prefix=time.strftime("INC-%Y%m%d")),
        )
        self.engine.on_close.append(self._closed)
        self.collector = collector
        self.recorder = Recorder(settings.recordings) if settings.recordings else None
        self.running = False
        self.last: Snapshot | None = None
        DRY.set(1 if settings.dry_run else 0)

    def _closed(self, inc: Incident) -> None:
        if llm.enabled():
            inc.llm_summary = llm.summarise(inc)
        report.write(inc, self.settings.reports, self.library)
        TOTAL.labels(inc.finding.code, inc.state.value).inc()
        if inc.time_to_recover_s is not None:
            TTR.observe(inc.time_to_recover_s)
        for a in inc.actions:
            if "refused" not in a:
                ACTIONS.labels(a["action"], str(a["ok"]).lower()).inc()

    def step(self) -> Snapshot:
        snap = self.collector.snapshot()
        findings = self.engine.tick(snap)
        self.last = snap
        OPEN.set(len(self.engine.open))
        SLO.set(1 if snap.slo_ok(self.engine.thresholds.slo_ms) else 0)
        if snap.ready_ms is not None:
            PROBE.set(snap.ready_ms)
        HOURLY.set(self.engine.guard.actions_last_hour(snap.t))
        if self.recorder:
            self.recorder.write(snap, self.engine, findings)
        return snap

    def status(self) -> dict[str, Any]:
        incs = [i.to_dict() for i in self.engine.closed[-20:]]
        incs += [i.to_dict() for i in self.engine.open.values()]
        for i in incs:
            i.pop("timeline", None)
        return {
            "running": self.running,
            "dry_run": self.settings.dry_run,
            "snapshot": self.last.summary() if self.last else None,
            "findings": [f.key for f in self.engine.last_findings],
            "incidents": incs,
            "runbooks": sorted(self.library.by_name),
        }

    def loop(self) -> None:
        self.running = True
        while self.running:
            started = time.monotonic()
            try:
                self.step()
            except Exception as exc:  # keep watching even if one tick fails
                print(json.dumps({"level": "error", "msg": f"tick failed: {exc!r}"}), flush=True)
            time.sleep(max(0.0, self.settings.interval_s - (time.monotonic() - started)))


def serve(op: Operator, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            return

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/metrics":
                self._send(200, generate_latest(), CONTENT_TYPE_LATEST)
            elif self.path == "/status":
                self._send(200, json.dumps(op.status()).encode(), "application/json")
            elif self.path == "/healthz":
                self._send(200, b'{"ok":true}', "application/json")
            else:
                self._send(404, b'{"error":"not found"}', "application/json")

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def build(settings: Settings) -> Operator:
    from .docker_platform import DockerPlatform
    from .signals import pg_blockers

    platform = DockerPlatform(
        settings.project, settings.dsn, expected=("api", "worker", "web", "redis", "postgres")
    )
    collector = Collector(
        platform,
        ReleaseStore(settings.releases),
        settings.api_url,
        settings.worker_metrics_url,
        blockers=pg_blockers(settings.dsn),
    )
    notifiers: list[Notifier] = [StdoutNotifier()]
    if settings.webhook:
        notifiers.append(WebhookNotifier(settings.webhook))
    return Operator(settings, platform, collector, MultiNotifier(*notifiers))
