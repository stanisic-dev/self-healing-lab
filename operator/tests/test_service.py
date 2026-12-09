import json
from pathlib import Path

import httpx
from conftest import ROOT, down, healthy
from shl_operator.__main__ import main
from shl_operator.notify import MemoryNotifier
from shl_operator.platform import FakePlatform
from shl_operator.service import Operator, Settings, serve


class FakeCollector:
    def __init__(self) -> None:
        self.t = 100.0
        self.broken = True

    def snapshot(self, now=None):
        self.t += 2
        snap = healthy(self.t)
        return down(snap, "worker") if self.broken else snap


def settings(tmp: Path, dry: bool = False) -> Settings:
    return Settings(
        runbooks=ROOT / "runbooks",
        reports=tmp / "reports",
        releases=tmp / "rel",
        recordings=tmp / "rec",
        audit=tmp / "reports" / "audit.jsonl",
        api_url="http://api",
        worker_metrics_url="http://w",
        dsn="postgresql://x",
        project="shl",
        interval_s=0.01,
        dry_run=dry,
        max_actions_per_hour=20,
        webhook=None,
        port=0,
    )


def test_operator_heals_records_and_reports(tmp_path: Path) -> None:
    col = FakeCollector()
    op = Operator(settings(tmp_path), FakePlatform(), col, MemoryNotifier())  # type: ignore[arg-type]
    for i in range(20):
        if i == 4:
            col.broken = False
        op.step()
    st = op.status()
    assert st["incidents"][0]["state"] == "resolved"
    assert (tmp_path / "rel" / "current.json").exists()
    files = sorted(p.name for p in (tmp_path / "reports").iterdir())
    assert any(f.endswith(".md") for f in files) and "audit.jsonl" in files
    lines = [json.loads(x) for x in (tmp_path / "rec" / "session.jsonl").read_text().splitlines()]
    assert {x["type"] for x in lines} == {"tick", "event"}


def test_http_endpoints(tmp_path: Path) -> None:
    col = FakeCollector()
    col.broken = False
    op = Operator(settings(tmp_path), FakePlatform(), col, MemoryNotifier())  # type: ignore[arg-type]
    op.step()
    server = serve(op, 0)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        assert httpx.get(f"{base}/status").json()["findings"] == []
        assert "shl_operator_slo_ok" in httpx.get(f"{base}/metrics").text
        assert httpx.get(f"{base}/healthz").status_code == 200
        assert httpx.get(f"{base}/nope").status_code == 404
    finally:
        server.shutdown()


def test_loop_survives_a_failing_tick(tmp_path: Path, capsys) -> None:
    op = Operator(settings(tmp_path), FakePlatform(), FakeCollector(), MemoryNotifier())  # type: ignore[arg-type]
    calls = {"n": 0}

    def step():
        calls["n"] += 1
        if calls["n"] >= 3:
            op.running = False
        raise RuntimeError("boom")

    op.step = step  # type: ignore[method-assign]
    op.loop()
    assert "tick failed" in capsys.readouterr().out


def test_settings_from_env(monkeypatch) -> None:
    monkeypatch.setenv("SHL_DRY_RUN", "yes")
    monkeypatch.setenv("SHL_RECORDINGS", "/tmp/rec")
    s = Settings.from_env()
    assert s.dry_run and s.recordings == Path("/tmp/rec") and s.port == 9200


def test_check_runbooks_cli(tmp_path: Path, capsys) -> None:
    assert main(["check-runbooks", str(ROOT / "runbooks")]) == 0
    assert "db-lock" in capsys.readouterr().out
    (tmp_path / "bad.yaml").write_text("name: x\nmatch: a\nsteps: [{action: nope}]\n")
    assert main(["check-runbooks", str(tmp_path)]) == 1
