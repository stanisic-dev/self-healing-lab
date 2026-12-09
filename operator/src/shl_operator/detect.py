"""Turn a snapshot into findings: what is wrong, and the most likely reason.

Detection is deliberately boring: thresholds and a short list of "this symptom is explained
by that cause" rules. When the cause is known the symptom is dropped, so one fault opens one
incident instead of four.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import Finding, Snapshot


@dataclass(frozen=True)
class Thresholds:
    slo_ms: float = 1000.0
    api_rss_mb: float = 160.0
    scratch_ratio: float = 0.85
    queue_backlog: int = 400
    heartbeat_stale_s: float = 20.0
    lock_age_s: float = 5.0


WATCHED = ("api", "worker", "web", "redis", "postgres")

# Symptoms that a more specific finding explains. Key: symptom code, value: causes.
EXPLAINED_BY: dict[str, frozenset[str]] = {
    "api_not_ready": frozenset(
        {"container_down", "data_service_down", "db_blocked", "bad_release", "memory_high"}
    ),
    "queue_backlog": frozenset({"container_down", "data_service_down", "disk_high", "db_blocked"}),
    "worker_stuck": frozenset({"container_down", "data_service_down", "db_blocked"}),
}


def detect(snap: Snapshot, th: Thresholds, data_services: frozenset[str]) -> list[Finding]:
    found: list[Finding] = []

    for svc in WATCHED:
        c = snap.containers.get(svc)
        if c is None or c.running:
            continue
        if svc in data_services:
            found.append(Finding("data_service_down", svc, f"{svc} is {c.status}", 5))
        else:
            found.append(Finding("container_down", svc, f"{svc} is {c.status}", 10))

    api = snap.containers.get("api")
    if api is not None and api.running and not snap.slo_ok(th.slo_ms):
        detail = snap.ready
        if detail.get("db") == "timeout" and snap.db_blockers:
            oldest = max(b.get("age_s", 0.0) for b in snap.db_blockers)
            found.append(
                Finding(
                    "db_blocked",
                    "postgres",
                    f"{len(snap.db_blockers)} session(s) hold an exclusive table lock, "
                    f"oldest {oldest:.0f}s",
                    20,
                )
            )
        elif snap.release_tag and snap.good_releases and snap.release_tag not in snap.good_releases:
            found.append(
                Finding(
                    "bad_release",
                    "api",
                    f"release {snap.release_tag} never passed readiness "
                    f"(db={detail.get('db')}, redis={detail.get('redis')})",
                    20,
                )
            )
        else:
            why = (
                f"/readyz {snap.ready_code}"
                if snap.ready_code is not None
                else "/readyz did not answer"
            )
            if snap.ready_ms is not None:
                why += f" in {snap.ready_ms:.0f} ms"
            found.append(Finding("api_not_ready", "api", why, 60))

    if snap.api_rss_mb is not None and snap.api_rss_mb > th.api_rss_mb:
        found.append(
            Finding("memory_high", "api", f"RSS {snap.api_rss_mb:.0f} MB > {th.api_rss_mb:.0f}", 30)
        )

    if snap.scratch_ratio is not None and snap.scratch_ratio > th.scratch_ratio:
        found.append(
            Finding(
                "disk_high",
                "worker",
                f"scratch {snap.scratch_ratio:.0%} full > {th.scratch_ratio:.0%}",
                30,
            )
        )

    if snap.queue_depth is not None and snap.queue_depth > th.queue_backlog:
        found.append(
            Finding(
                "queue_backlog",
                "worker",
                f"{snap.queue_depth} jobs waiting > {th.queue_backlog}, "
                f"{snap.worker_replicas} worker(s)",
                40,
            )
        )

    worker = snap.containers.get("worker")
    if (
        worker is not None
        and worker.running
        and snap.worker_heartbeat_age_s is not None
        and snap.worker_heartbeat_age_s > th.heartbeat_stale_s
    ):
        found.append(
            Finding(
                "worker_stuck", "worker", f"no heartbeat for {snap.worker_heartbeat_age_s:.0f}s", 45
            )
        )

    codes = {f.code for f in found}
    kept = [f for f in found if not (EXPLAINED_BY.get(f.code, frozenset()) & codes)]
    return sorted(kept, key=lambda f: (f.priority, f.key))
