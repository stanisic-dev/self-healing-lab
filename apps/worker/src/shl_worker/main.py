"""Worker loop.

Each job writes a small artefact to /scratch/tmp and a line to /scratch/worker.log. Scratch
is a size-capped tmpfs, so a disk-fill fault shows up as a real ENOSPC, the same way a full
disk does in production.
"""

from __future__ import annotations

import errno
import os
import shutil
import signal
import time
from pathlib import Path

import psycopg
import redis
from prometheus_client import Counter, Gauge, start_http_server

QUEUE = os.environ.get("QUEUE", "jobs")
DSN = os.environ.get("DATABASE_URL", "postgresql://app:app@postgres:5432/app")
SCRATCH = Path(os.environ.get("SCRATCH_DIR", "/scratch"))
WORK_MS = int(os.environ.get("WORK_MS", "40"))

DONE = Counter("worker_jobs_total", "Jobs processed", ["result"])
DEPTH = Gauge("worker_queue_depth", "Jobs waiting in the queue")
SCRATCH_USED = Gauge("worker_scratch_used_ratio", "Used fraction of the scratch volume")
HEARTBEAT = Gauge("worker_heartbeat_timestamp", "Unix time of the last loop")
UP_DEPS = Gauge("worker_dependency_up", "1 when a dependency answers", ["dep"])

_stop = False


def _on_term(*_: object) -> None:
    global _stop
    _stop = True


def scratch_ratio() -> float:
    usage = shutil.disk_usage(SCRATCH)
    return usage.used / usage.total if usage.total else 0.0


def process(job_id: str, conn: psycopg.Connection[tuple[object, ...]]) -> None:
    time.sleep(WORK_MS / 1000)
    tmp = SCRATCH / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / f"order-{job_id}.out").write_bytes(b"r" * 4096)
    with (SCRATCH / "worker.log").open("a") as log:
        log.write(f"{time.time():.3f} processed {job_id}\n")
    conn.execute(
        "UPDATE orders SET status = 'done', processed_at = now() WHERE id = %s", (int(job_id),)
    )


def main() -> None:
    signal.signal(signal.SIGTERM, _on_term)
    start_http_server(int(os.environ.get("METRICS_PORT", "9101")))
    r = redis.Redis(host=os.environ.get("REDIS_HOST", "redis"), socket_timeout=3)
    conn: psycopg.Connection[tuple[object, ...]] | None = None
    while not _stop:
        HEARTBEAT.set(time.time())
        SCRATCH_USED.set(scratch_ratio())
        try:
            if conn is None or conn.closed:
                conn = psycopg.connect(DSN, autocommit=True, connect_timeout=2)
            UP_DEPS.labels("postgres").set(1)
        except psycopg.Error:
            UP_DEPS.labels("postgres").set(0)
            conn = None
            time.sleep(1)
            continue
        try:
            DEPTH.set(r.llen(QUEUE))
            item = r.brpop([QUEUE], timeout=1)
            UP_DEPS.labels("redis").set(1)
        except redis.RedisError:
            UP_DEPS.labels("redis").set(0)
            time.sleep(1)
            continue
        if item is None:
            continue
        job_id = item[1].decode()
        try:
            process(job_id, conn)
            DONE.labels("ok").inc()
        except OSError as exc:
            # A full scratch volume: put the job back so nothing is lost, and slow down.
            DONE.labels("enospc" if exc.errno == errno.ENOSPC else "oserror").inc()
            r.rpush(QUEUE, job_id)
            time.sleep(0.5)
        except psycopg.Error:
            DONE.labels("db_error").inc()
            r.rpush(QUEUE, job_id)
            conn = None


if __name__ == "__main__":
    main()
