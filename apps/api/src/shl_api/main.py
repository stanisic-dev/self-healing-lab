"""Order API. Small on purpose: a DB table, a Redis queue, metrics and a few chaos hooks."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

import psycopg
import redis
from fastapi import FastAPI, Header, HTTPException, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    Info,
    generate_latest,
)
from pydantic import BaseModel

from .release import load

REL = load()
app = FastAPI(title="self-healing-lab api", version=REL.tag)

REQS = Counter("api_requests_total", "HTTP requests", ["path", "code"])
LAT = Histogram(
    "api_request_seconds",
    "HTTP latency",
    ["path"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
READY = Gauge("api_ready", "1 when the database and the queue answer")
DB_LAT = Gauge("api_db_latency_seconds", "Last readiness query latency")
QUEUE = Gauge("api_queue_depth", "Jobs waiting in the queue")
LEAK = Gauge("api_leak_bytes", "Bytes held by the chaos memory leak")
RELEASE = Info("api_release", "Active release")
RELEASE.info({"tag": REL.tag})

_leak: list[bytearray] = []
_leak_on = threading.Event()


def _db() -> psycopg.Connection[Any]:
    conn = psycopg.connect(REL.dsn, connect_timeout=2, autocommit=True)
    conn.execute(f"SET statement_timeout = {REL.readiness_timeout_ms}")
    return conn


def _redis() -> redis.Redis:
    return redis.Redis(host=REL.redis_host, socket_timeout=1, socket_connect_timeout=1)


def _bootstrap() -> None:
    for _ in range(30):
        try:
            with _db() as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS orders ("
                    " id BIGSERIAL PRIMARY KEY, item TEXT NOT NULL,"
                    " status TEXT NOT NULL DEFAULT 'queued',"
                    " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
                    " processed_at TIMESTAMPTZ)"
                )
            return
        except psycopg.Error:
            time.sleep(1)


@app.on_event("startup")
def startup() -> None:
    threading.Thread(target=_bootstrap, daemon=True).start()


@app.middleware("http")
async def measure(request: Request, call_next: Any) -> Response:
    start = time.perf_counter()
    response: Response = await call_next(request)
    path = request.url.path if request.url.path in ROUTES else "other"
    LAT.labels(path).observe(time.perf_counter() - start)
    REQS.labels(path, str(response.status_code)).inc()
    return response


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "alive", "release": REL.tag}


@app.get("/readyz")
def readyz(response: Response) -> dict[str, Any]:
    detail: dict[str, Any] = {"release": REL.tag}
    start = time.perf_counter()
    try:
        with _db() as conn:
            conn.execute("SELECT 1 FROM orders LIMIT 1")
        detail["db"] = "ok"
    except psycopg.errors.QueryCanceled:
        detail["db"] = "timeout"
    except psycopg.Error as exc:
        detail["db"] = f"error: {type(exc).__name__}"
    DB_LAT.set(time.perf_counter() - start)
    detail["db_ms"] = round((time.perf_counter() - start) * 1000, 1)
    try:
        depth = int(_redis().llen(REL.queue))
        QUEUE.set(depth)
        detail["redis"] = "ok"
        detail["queue_depth"] = depth
    except redis.RedisError as exc:
        detail["redis"] = f"error: {type(exc).__name__}"
    ok = detail["db"] == "ok" and detail["redis"] == "ok"
    READY.set(1 if ok else 0)
    detail["ready"] = ok
    if not ok:
        response.status_code = 503
    return detail


class OrderIn(BaseModel):
    item: str = "widget"


@app.post("/orders", status_code=201)
def create_order(order: OrderIn) -> dict[str, Any]:
    try:
        with _db() as conn:
            row = conn.execute(
                "INSERT INTO orders (item) VALUES (%s) RETURNING id", (order.item,)
            ).fetchone()
        assert row is not None
        _redis().lpush(REL.queue, str(row[0]))
    except (psycopg.Error, redis.RedisError) as exc:
        raise HTTPException(503, f"unavailable: {type(exc).__name__}") from exc
    return {"id": row[0], "status": "queued"}


@app.get("/orders/{order_id}")
def get_order(order_id: int) -> dict[str, Any]:
    try:
        with _db() as conn:
            row = conn.execute(
                "SELECT id, item, status, created_at, processed_at FROM orders WHERE id = %s",
                (order_id,),
            ).fetchone()
    except psycopg.Error as exc:
        raise HTTPException(503, f"unavailable: {type(exc).__name__}") from exc
    if row is None:
        raise HTTPException(404, "no such order")
    return {
        "id": row[0],
        "item": row[1],
        "status": row[2],
        "created_at": row[3].isoformat(),
        "processed_at": row[4].isoformat() if row[4] else None,
    }


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def _check_token(token: str | None) -> None:
    expected = os.environ.get("CHAOS_TOKEN")
    if not expected or token != expected:
        raise HTTPException(404)


def _leaker(mb_per_s: int) -> None:
    while _leak_on.is_set():
        _leak.append(bytearray(b"x" * (mb_per_s * 1024 * 1024)))
        LEAK.set(sum(len(b) for b in _leak))
        time.sleep(1)


@app.post("/_chaos/leak")
def chaos_leak(mb_per_s: int = 8, x_chaos_token: str | None = Header(None)) -> dict[str, Any]:
    """Allocate memory every second and never free it. Only with CHAOS_TOKEN set."""
    _check_token(x_chaos_token)
    if not _leak_on.is_set():
        _leak_on.set()
        threading.Thread(target=_leaker, args=(max(1, min(mb_per_s, 64)),), daemon=True).start()
    return {"leaking": True, "mb_per_s": mb_per_s}


ROUTES = {"/healthz", "/readyz", "/orders", "/metrics"}
