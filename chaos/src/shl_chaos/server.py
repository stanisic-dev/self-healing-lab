"""The chaos HTTP endpoint (inside the stack) and its Docker/Postgres/Redis backend.

    POST /faults/<name>?target=..&n=..    inject
    POST /reset                           release held locks
    GET  /faults                          list faults and what was injected
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import faults

PROJECT_LABEL = "com.docker.compose.project"
SERVICE_LABEL = "com.docker.compose.service"


class DockerBackend:
    def __init__(self, project: str, dsn: str, api_url: str, token: str, redis_host: str):
        import docker

        self.client = docker.from_env(timeout=20)
        self.project = project
        self.dsn = dsn
        self.api_url = api_url
        self.token = token
        self.redis_host = redis_host
        self.locks: list[Any] = []

    def _c(self, service: str) -> Any:
        found = self.client.containers.list(
            all=True,
            filters={"label": [f"{PROJECT_LABEL}={self.project}", f"{SERVICE_LABEL}={service}"]},
        )
        if not found:
            raise LookupError(f"no container for {service}")
        return sorted(found, key=lambda c: c.name)[0]

    def kill(self, service: str) -> None:
        self._c(service).kill()

    def stop(self, service: str) -> None:
        self._c(service).stop(timeout=5)

    def restart(self, service: str) -> None:
        self._c(service).restart(timeout=5)

    def exec(self, service: str, cmd: list[str]) -> tuple[int, str]:
        code, out = self._c(service).exec_run(cmd)
        return int(code or 0), (out or b"").decode(errors="replace")

    def api_post(self, path: str) -> int:
        import httpx

        r = httpx.post(f"{self.api_url}{path}", headers={"x-chaos-token": self.token}, timeout=5)
        return r.status_code

    def hold_lock(self, table: str, seconds: int) -> int:
        import psycopg

        conn = psycopg.connect(self.dsn, application_name="chaos-lock")
        pid = conn.info.backend_pid
        ready = threading.Event()

        def hold() -> None:
            try:
                with conn.cursor() as cur:
                    cur.execute(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE")
                    ready.set()
                    cur.execute("SELECT pg_sleep(%s)", (seconds,))
                conn.rollback()
            except psycopg.Error:
                pass  # terminated by the operator: exactly what we want to see
            finally:
                ready.set()
                conn.close()

        threading.Thread(target=hold, daemon=True).start()
        ready.wait(5)
        self.locks.append(conn)
        return int(pid)

    def push_jobs(self, n: int) -> int:
        import redis

        r = redis.Redis(host=self.redis_host, socket_timeout=3)
        pipe = r.pipeline()
        for _ in range(n):
            pipe.lpush("jobs", "0")
        pipe.execute()
        return n

    def reset(self) -> int:
        n = 0
        for conn in self.locks:
            try:
                conn.cancel()
                n += 1
            except Exception:
                pass
        self.locks.clear()
        return n


def run(name: str, b: Any, releases: Path, q: dict[str, str]) -> faults.Outcome:
    if name == "kill":
        return faults.kill(b, q.get("target", "worker"))
    if name == "leak":
        return faults.leak(b, int(q.get("mb_per_s", "8")))
    if name == "disk-fill":
        return faults.disk_fill(b, float(q.get("ratio", "0.95")))
    if name == "slow-db":
        return faults.slow_db(b, int(q.get("seconds", "300")))
    if name == "bad-deploy":
        return faults.bad_deploy(releases, b, q.get("tag", "1.1.0"))
    if name == "dep-down":
        return faults.dep_down(b, q.get("target", "redis"))
    if name == "load-burst":
        return faults.load_burst(b, int(q.get("n", "3000")))
    raise KeyError(name)


def serve(port: int = 8090) -> None:
    backend = DockerBackend(
        project=os.environ.get("SHL_PROJECT", "shl"),
        dsn=os.environ.get("SHL_DSN", "postgresql://app:app@postgres:5432/app"),
        api_url=os.environ.get("SHL_API_URL", "http://api:8000"),
        token=os.environ.get("CHAOS_TOKEN", ""),
        redis_host=os.environ.get("REDIS_HOST", "redis"),
    )
    releases = Path(os.environ.get("SHL_RELEASES", "/releases"))
    history: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            return

        def _json(self, code: int, data: Any) -> None:
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/faults":
                self._json(200, {"faults": list(faults.NAMES), "history": history})
            elif self.path == "/healthz":
                self._json(200, {"ok": True})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/reset":
                self._json(200, {"released": backend.reset()})
                return
            if not url.path.startswith("/faults/"):
                self._json(404, {"error": "not found"})
                return
            name = url.path.removeprefix("/faults/")
            try:
                out = run(name, backend, releases, q).to_dict()
            except KeyError:
                self._json(404, {"error": f"unknown fault {name}"})
                return
            except Exception as exc:
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
                return
            out["ts"] = time.time()
            history.append(out)
            print(json.dumps({"level": "info", "msg": "fault injected", **out}), flush=True)
            self._json(200, out)

    print(json.dumps({"level": "info", "msg": f"chaos listening on {port}"}), flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
