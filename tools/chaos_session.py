"""Run a scripted chaos session against a running stack and keep everything it produced.

    python tools/chaos_session.py --out recordings

Each fault is injected only once the stack is healthy again, so incidents do not overlap.
Light order traffic runs in the background so request metrics have something to show. At the
end the operator's /reports volume (postmortems, audit log, session.jsonl) is copied out.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "-p", "shl", "-f", str(ROOT / "stack" / "docker-compose.yml")]


def url(name: str, default: int) -> str:
    return f"http://127.0.0.1:{os.environ.get(f'SHL_{name}_PORT', default)}"


API, CHAOS, OPERATOR = url("API", 8000), url("CHAOS", 8090), url("OPERATOR", 9200)

PLAN: list[tuple[str, dict[str, object], str]] = [
    ("kill", {"target": "worker"}, "a worker process dies"),
    ("leak", {"mb_per_s": 8}, "the API starts leaking memory"),
    ("disk-fill", {}, "scratch space fills up"),
    ("slow-db", {"seconds": 300}, "a long transaction locks the orders table"),
    ("bad-deploy", {}, "a release with a wrong database host ships"),
    ("dep-down", {"target": "redis"}, "the queue goes away"),
    ("load-burst", {"n": 4000}, "a traffic spike floods the queue"),
    ("dep-down", {"target": "postgres"}, "the database stops"),
]


def healthy(http: httpx.Client) -> bool:
    try:
        st = http.get(f"{OPERATOR}/status").json()
    except httpx.HTTPError:
        return False
    snap = st.get("snapshot") or {}
    busy = [i for i in st["incidents"] if i["state"] not in {"resolved", "escalated"}]
    return snap.get("ready_code") == 200 and not st["findings"] and not busy


def incident_since(http: httpx.Client, t0: float) -> bool:
    try:
        st = http.get(f"{OPERATOR}/status").json()
    except httpx.HTTPError:
        return False
    return any(i["first_seen_at"] >= t0 - 1 for i in st["incidents"])


def wait(pred, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(1)
    return False


def traffic(stop: threading.Event) -> None:
    with httpx.Client(timeout=2) as c:
        while not stop.is_set():
            with contextlib.suppress(httpx.HTTPError):
                c.post(f"{API}/orders", json={"item": "demo"})
            stop.wait(0.4)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "recordings")
    ap.add_argument("--gap", type=float, default=12.0)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    http = httpx.Client(timeout=10)
    if not wait(lambda: healthy(http), 180):
        print("stack is not healthy")
        return 1
    stop = threading.Event()
    threading.Thread(target=traffic, args=(stop,), daemon=True).start()
    log: list[dict[str, object]] = [{"t": time.time(), "kind": "session_start"}]
    time.sleep(args.gap)
    for fault, params, story in PLAN:
        t0 = time.time()
        r = http.post(f"{CHAOS}/faults/{fault}", params=params).json()
        print(f"{time.strftime('%H:%M:%S')} injected {fault}: {r.get('detail')}", flush=True)
        log.append({"t": time.time(), "kind": "fault", "fault": fault, "story": story, **r})
        if fault == "dep-down" and params.get("target") == "postgres":
            time.sleep(25)  # the operator flags it; a human looks, then starts it
            subprocess.run([*COMPOSE, "start", "postgres"], check=True, capture_output=True)
            log.append({"t": time.time(), "kind": "human", "detail": "started postgres by hand"})
            print(f"{time.strftime('%H:%M:%S')} human: started postgres", flush=True)
        # first let the fault show up, then wait for the operator to deal with it
        seen = wait(lambda: incident_since(http, t0), 60)  # noqa: B023
        ok = seen and wait(lambda: healthy(http), 240)
        log.append({"t": time.time(), "kind": "healthy" if ok else "timeout", "fault": fault})
        time.sleep(args.gap)
    stop.set()
    log.append({"t": time.time(), "kind": "session_end"})
    (args.out / "faults.json").write_text(json.dumps(log, indent=2))
    cid = subprocess.run([*COMPOSE, "ps", "-q", "operator"], capture_output=True, text=True)
    subprocess.run(["docker", "cp", f"{cid.stdout.strip()}:/reports/.", str(args.out / "reports")])
    print(f"saved to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
