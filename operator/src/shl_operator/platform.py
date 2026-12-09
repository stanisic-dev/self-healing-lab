"""What the operator can touch, behind one small interface.

`Platform` is implemented by `DockerPlatform` for the real stack and by `FakePlatform` in the
tests. Release config lives in `ReleaseStore`, a directory of JSON files.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Protocol

from .models import ContainerInfo


class Platform(Protocol):
    def containers(self) -> dict[str, ContainerInfo]: ...
    def restart(self, service: str) -> None: ...
    def start(self, service: str) -> None: ...
    def exec(self, service: str, cmd: list[str]) -> tuple[int, str]: ...
    def replicas(self, service: str) -> int: ...
    def scale(self, service: str, replicas: int) -> int: ...
    def terminate_sessions(self, pids: list[int]) -> int: ...


def _atomic_write(path: Path, data: Any) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


class ReleaseStore:
    """`<dir>/<tag>.json` per release, `current.json` is the active one, `good.json` lists
    tags that passed readiness. Rollback = copy the newest good release over current."""

    def __init__(self, root: Path):
        self.root = root

    def seed(self, release: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tag = str(release["tag"])
        if not (self.root / f"{tag}.json").exists():
            _atomic_write(self.root / f"{tag}.json", release)
        if not (self.root / "current.json").exists():
            _atomic_write(self.root / "current.json", release)
        if not (self.root / "good.json").exists():
            _atomic_write(self.root / "good.json", [tag])

    def current(self) -> dict[str, Any]:
        try:
            data: dict[str, Any] = json.loads((self.root / "current.json").read_text())
            return data
        except (OSError, ValueError):
            return {}

    def current_tag(self) -> str | None:
        tag = self.current().get("tag")
        return str(tag) if tag is not None else None

    def good(self) -> list[str]:
        try:
            return [str(t) for t in json.loads((self.root / "good.json").read_text())]
        except (OSError, ValueError):
            return []

    def mark_good(self, tag: str) -> bool:
        good = self.good()
        if tag in good:
            return False
        good.append(tag)
        _atomic_write(self.root / "good.json", good)
        return True

    def rollback(self) -> str:
        current = self.current_tag()
        for tag in reversed(self.good()):
            if tag == current:
                continue
            file = self.root / f"{tag}.json"
            if file.exists():
                _atomic_write(self.root / "current.json", json.loads(file.read_text()))
                return tag
        raise RuntimeError("no other good release to roll back to")


class FakePlatform:
    """In-memory platform for tests. Records every call."""

    def __init__(self, containers: dict[str, ContainerInfo] | None = None):
        self.state: dict[str, ContainerInfo] = dict(containers or {})
        self.calls: list[tuple[str, Any]] = []
        self.exec_result: tuple[int, str] = (0, "")
        self._replicas: dict[str, int] = {}

    def containers(self) -> dict[str, ContainerInfo]:
        return dict(self.state)

    def _set(self, service: str, status: str) -> None:
        c = self.state.get(service, ContainerInfo(service, f"shl-{service}-1", status))
        self.state[service] = ContainerInfo(
            c.service, c.name, status, c.restart_count + 1, c.image, c.volumes
        )

    def restart(self, service: str) -> None:
        self.calls.append(("restart", service))
        self._set(service, "running")

    def start(self, service: str) -> None:
        self.calls.append(("start", service))
        self._set(service, "running")

    def exec(self, service: str, cmd: list[str]) -> tuple[int, str]:
        self.calls.append(("exec", (service, tuple(cmd))))
        return self.exec_result

    def replicas(self, service: str) -> int:
        return self._replicas.get(service, 1)

    def scale(self, service: str, replicas: int) -> int:
        self.calls.append(("scale", (service, replicas)))
        self._replicas[service] = replicas
        return replicas

    def terminate_sessions(self, pids: list[int]) -> int:
        self.calls.append(("terminate", tuple(pids)))
        return len(pids)
