"""The real platform: the Docker API for containers, psycopg for database sessions.

Only containers of one compose project are visible. Extra worker replicas carry the compose
labels, so `docker compose down` removes them with the rest of the stack.
"""

from __future__ import annotations

from typing import Any

import docker
import psycopg
from docker.models.containers import Container

from .models import ContainerInfo

LABEL_PROJECT = "com.docker.compose.project"
LABEL_SERVICE = "com.docker.compose.service"
LABEL_NUMBER = "com.docker.compose.container-number"


class DockerPlatform:
    def __init__(self, project: str, dsn: str, expected: tuple[str, ...] = ()):
        self.project = project
        self.dsn = dsn
        self.expected = expected
        self.client = docker.from_env(timeout=20)

    def _all(self, service: str | None = None) -> list[Container]:
        labels = [f"{LABEL_PROJECT}={self.project}"]
        if service:
            labels.append(f"{LABEL_SERVICE}={service}")
        found: list[Container] = self.client.containers.list(all=True, filters={"label": labels})
        return sorted(found, key=lambda c: int(c.labels.get(LABEL_NUMBER, "1")))

    def _primary(self, service: str) -> Container:
        found = self._all(service)
        if not found:
            raise LookupError(f"no container for service {service}")
        return found[0]

    def containers(self) -> dict[str, ContainerInfo]:
        out: dict[str, ContainerInfo] = {}
        for c in self._all():
            svc = c.labels.get(LABEL_SERVICE, c.name)
            if svc in out:
                continue  # the primary (lowest number) represents the service
            mounts = c.attrs.get("Mounts", [])
            out[svc] = ContainerInfo(
                service=svc,
                name=c.name,
                status=c.status,
                restart_count=int(c.attrs.get("RestartCount", 0)),
                image=str(c.attrs.get("Config", {}).get("Image", "")),
                volumes=tuple(m.get("Name", "") for m in mounts if m.get("Type") == "volume"),
            )
        for svc in self.expected:
            out.setdefault(svc, ContainerInfo(svc, "", "missing"))
        return out

    def restart(self, service: str) -> None:
        self._primary(service).restart(timeout=5)

    def start(self, service: str) -> None:
        self._primary(service).start()

    def exec(self, service: str, cmd: list[str]) -> tuple[int, str]:
        code, out = self._primary(service).exec_run(cmd)
        return int(code or 0), (out or b"").decode(errors="replace")

    def replicas(self, service: str) -> int:
        return sum(1 for c in self._all(service) if c.status == "running")

    def scale(self, service: str, replicas: int) -> int:
        existing = self._all(service)
        primary = existing[0]
        cfg: dict[str, Any] = primary.attrs["Config"]
        host: dict[str, Any] = primary.attrs["HostConfig"]
        network = next(iter(primary.attrs["NetworkSettings"]["Networks"]))
        for n in range(len(existing) + 1, replicas + 1):
            labels = {k: v for k, v in primary.labels.items() if k.startswith("com.docker.compose")}
            labels[LABEL_NUMBER] = str(n)
            labels["shl.scaled-by"] = "operator"
            self.client.containers.run(
                cfg["Image"],
                detach=True,
                name=f"{self.project}-{service}-{n}",
                environment=cfg.get("Env") or [],
                labels=labels,
                network=network,
                user=cfg.get("User") or None,
                tmpfs=host.get("Tmpfs") or None,
                mem_limit=host.get("Memory") or None,
                nano_cpus=host.get("NanoCpus") or None,
            )
        for c in existing[replicas:]:
            if c.labels.get("shl.scaled-by") == "operator":
                c.remove(force=True)
        return self.replicas(service)

    def terminate_sessions(self, pids: list[int]) -> int:
        ended = 0
        with psycopg.connect(self.dsn, autocommit=True, connect_timeout=3) as conn:
            for pid in pids:
                row = conn.execute("SELECT pg_terminate_backend(%s)", (pid,)).fetchone()
                ended += 1 if row and row[0] else 0
        return ended
