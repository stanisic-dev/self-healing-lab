"""Pluggable notifiers. Anything with `send(event, incident, message)` works."""

from __future__ import annotations

import json
import sys
import time
from typing import TYPE_CHECKING, Any, Protocol, TextIO

import httpx

if TYPE_CHECKING:
    from .incident import Incident


class Notifier(Protocol):
    def send(self, event: str, incident: Incident | None, message: str) -> None: ...


def _payload(event: str, incident: Incident | None, message: str) -> dict[str, Any]:
    return {
        "ts": time.time(),
        "event": event,
        "message": message,
        "incident": None if incident is None else incident.id,
        "state": None if incident is None else incident.state.value,
    }


class StdoutNotifier:
    def __init__(self, stream: TextIO | None = None):
        self.stream = stream or sys.stdout

    def send(self, event: str, incident: Incident | None, message: str) -> None:
        self.stream.write(json.dumps({"level": "notice", **_payload(event, incident, message)}))
        self.stream.write("\n")
        self.stream.flush()


class WebhookNotifier:
    """POSTs JSON to a URL. A failing webhook is logged, never raised: the loop goes on."""

    def __init__(self, url: str, timeout: float = 3.0, client: httpx.Client | None = None):
        self.url = url
        self.client = client or httpx.Client(timeout=timeout)
        self.failures = 0

    def send(self, event: str, incident: Incident | None, message: str) -> None:
        try:
            self.client.post(self.url, json=_payload(event, incident, message)).raise_for_status()
        except httpx.HTTPError:
            self.failures += 1


class MemoryNotifier:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def send(self, event: str, incident: Incident | None, message: str) -> None:
        self.sent.append(_payload(event, incident, message))

    def events(self) -> list[str]:
        return [s["event"] for s in self.sent]


class MultiNotifier:
    def __init__(self, *notifiers: Notifier):
        self.notifiers = notifiers

    def send(self, event: str, incident: Incident | None, message: str) -> None:
        for n in self.notifiers:
            n.send(event, incident, message)
