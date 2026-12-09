"""Release configuration.

A release is an image tag plus a config document. The active release lives in a small
config volume (`/releases/current.json`); the operator rolls back by pointing it at the
last release that passed its health check and restarting the container.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULTS = {
    "tag": "1.0.0",
    "db_host": "postgres",
    "db_name": "app",
    "redis_host": "redis",
    "queue": "jobs",
    "readiness_timeout_ms": 800,
}


@dataclass(frozen=True)
class Release:
    tag: str
    db_host: str
    db_name: str
    redis_host: str
    queue: str
    readiness_timeout_ms: int

    @property
    def dsn(self) -> str:
        user = os.environ.get("DB_USER", "app")
        password = os.environ.get("DB_PASSWORD", "app")
        return f"postgresql://{user}:{password}@{self.db_host}:5432/{self.db_name}"


def load(path: str | None = None) -> Release:
    data = dict(DEFAULTS)
    file = Path(path or os.environ.get("RELEASE_FILE", "/releases/current.json"))
    if file.exists():
        data.update(json.loads(file.read_text()))
    return Release(
        tag=str(data["tag"]),
        db_host=str(data["db_host"]),
        db_name=str(data["db_name"]),
        redis_host=str(data["redis_host"]),
        queue=str(data["queue"]),
        readiness_timeout_ms=int(data["readiness_timeout_ms"]),
    )
