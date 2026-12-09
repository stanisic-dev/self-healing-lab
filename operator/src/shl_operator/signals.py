"""Collect one Snapshot: container states, the readiness probe, a few metrics and the
database sessions that hold exclusive table locks."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx

from .models import Snapshot
from .platform import Platform, ReleaseStore

BLOCKERS_SQL = """
SELECT DISTINCT a.pid, a.application_name,
       EXTRACT(EPOCH FROM now() - a.xact_start)::float AS age_s, c.relname
FROM pg_locks l
JOIN pg_stat_activity a ON a.pid = l.pid
JOIN pg_class c ON c.oid = l.relation
WHERE l.granted AND l.mode IN ('AccessExclusiveLock', 'ExclusiveLock')
  AND c.relkind = 'r' AND a.pid <> pg_backend_pid()
  AND a.xact_start IS NOT NULL
  AND now() - a.xact_start > make_interval(secs => %s)
"""


def parse_metrics(text: str) -> dict[str, float]:
    """Sum every sample per metric name. Enough for the handful of series we read."""
    out: dict[str, float] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        name_part, _, value = line.rpartition(" ")
        name = name_part.split("{", 1)[0]
        try:
            out[name] = out.get(name, 0.0) + float(value)
        except ValueError:
            continue
    return out


class Collector:
    def __init__(
        self,
        platform: Platform,
        releases: ReleaseStore,
        api_url: str,
        worker_metrics_url: str,
        blockers: Callable[[], list[dict[str, Any]]] | None = None,
        client: httpx.Client | None = None,
    ):
        self.platform = platform
        self.releases = releases
        self.api_url = api_url.rstrip("/")
        self.worker_metrics_url = worker_metrics_url
        self.blockers = blockers or (lambda: [])
        self.http = client or httpx.Client(timeout=2.0)

    def snapshot(self, now: float | None = None) -> Snapshot:
        snap = Snapshot(t=time.time() if now is None else now)
        snap.containers = self.platform.containers()
        api_up = snap.containers.get("api") is not None and snap.containers["api"].running
        if api_up:
            start = time.perf_counter()
            try:
                r = self.http.get(f"{self.api_url}/readyz")
                snap.ready_ms = (time.perf_counter() - start) * 1000
                snap.ready_code = r.status_code
                snap.ready = r.json()
            except (httpx.HTTPError, ValueError):
                snap.ready_ms = (time.perf_counter() - start) * 1000
            try:
                m = parse_metrics(self.http.get(f"{self.api_url}/metrics").text)
                if "process_resident_memory_bytes" in m:
                    snap.api_rss_mb = m["process_resident_memory_bytes"] / 1e6
            except httpx.HTTPError:
                pass
        worker = snap.containers.get("worker")
        if worker is not None and worker.running:
            try:
                m = parse_metrics(self.http.get(self.worker_metrics_url).text)
                snap.scratch_ratio = m.get("worker_scratch_used_ratio")
                hb = m.get("worker_heartbeat_timestamp")
                if hb:
                    snap.worker_heartbeat_age_s = max(0.0, time.time() - hb)
                if "worker_queue_depth" in m:
                    snap.queue_depth = int(m["worker_queue_depth"])
            except httpx.HTTPError:
                pass
        if "queue_depth" in snap.ready:
            snap.queue_depth = int(snap.ready["queue_depth"])
        try:
            snap.db_blockers = self.blockers()
        except Exception:
            snap.db_blockers = []
        snap.release_tag = self.releases.current_tag()
        snap.good_releases = self.releases.good()
        snap.worker_replicas = self.platform.replicas("worker")
        return snap


def pg_blockers(dsn: str, min_age_s: float = 5.0) -> Callable[[], list[dict[str, Any]]]:
    import psycopg

    def read() -> list[dict[str, Any]]:
        with psycopg.connect(dsn, autocommit=True, connect_timeout=2) as conn:
            conn.execute("SET statement_timeout = 1500")
            rows = conn.execute(BLOCKERS_SQL, (min_age_s,)).fetchall()
        return [{"pid": r[0], "app": r[1] or "", "age_s": float(r[2]), "table": r[3]} for r in rows]

    return read
