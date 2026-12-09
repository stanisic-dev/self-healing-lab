import json
from pathlib import Path

import httpx
import pytest
from shl_chaos import cli, faults


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.api_code = 200
        self.exec_result = (0, "95%\n")

    def kill(self, s):
        self.calls.append(("kill", s))

    def stop(self, s):
        self.calls.append(("stop", s))

    def restart(self, s):
        self.calls.append(("restart", s))

    def exec(self, s, cmd):
        self.calls.append(("exec", s, cmd[-1]))
        return self.exec_result

    def api_post(self, path):
        self.calls.append(("post", path))
        return self.api_code

    def hold_lock(self, table, seconds):
        self.calls.append(("lock", table, seconds))
        return 4242

    def push_jobs(self, n):
        return n


def test_kill_and_dep_down() -> None:
    b = FakeBackend()
    assert faults.kill(b).target == "worker"
    assert faults.dep_down(b, "postgres").detail == "stopped postgres"
    assert b.calls == [("kill", "worker"), ("stop", "postgres")]
    with pytest.raises(ValueError, match="unknown service"):
        faults.kill(b, "prometheus")


def test_leak_needs_the_token() -> None:
    b = FakeBackend()
    assert "16 MB/s" in faults.leak(b, 16).detail
    b.api_code = 404
    with pytest.raises(RuntimeError, match="CHAOS_TOKEN"):
        faults.leak(b)


def test_disk_fill_targets_scratch_only() -> None:
    b = FakeBackend()
    out = faults.disk_fill(b, 0.9)
    assert out.detail == "scratch now 95% used"
    script = b.calls[0][2]
    assert "/scratch/tmp/chaos-fill.bin" in script and "* 90 / 100" in script
    b.exec_result = (1, "read-only file system")
    with pytest.raises(RuntimeError):
        faults.disk_fill(b)


def test_slow_db_and_burst() -> None:
    b = FakeBackend()
    assert "4242" in faults.slow_db(b, 60).detail
    assert faults.load_burst(b, 10).to_dict() == {
        "fault": "load-burst",
        "target": "worker",
        "detail": "pushed 10 jobs",
    }


def test_bad_deploy_writes_release_and_restarts(tmp_path: Path) -> None:
    (tmp_path / "current.json").write_text(json.dumps({"tag": "1.0.0", "db_host": "postgres"}))
    b = FakeBackend()
    faults.bad_deploy(tmp_path, b, "2.0.0")
    cur = json.loads((tmp_path / "current.json").read_text())
    assert cur == {"tag": "2.0.0", "db_host": "postgres-primary"}
    assert (tmp_path / "2.0.0.json").exists()
    assert b.calls == [("restart", "api")]


def test_server_dispatch(tmp_path: Path) -> None:
    pytest.importorskip("shl_chaos.server")
    from shl_chaos.server import run

    (tmp_path / "current.json").write_text('{"tag": "1.0.0"}')
    b = FakeBackend()
    for name in faults.NAMES:
        assert run(name, b, tmp_path, {}).fault == name
    with pytest.raises(KeyError):
        run("meteor", b, tmp_path, {})


def test_cli_posts_to_the_endpoint(monkeypatch, capsys) -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"fault": "kill", "target": "api"})

    transport = httpx.MockTransport(handler)
    real = httpx.Client

    def post(url, **kw):
        with real(transport=transport) as c:
            return c.post(url, params=kw.get("params"))

    def get(url, **kw):
        with real(transport=transport) as c:
            return c.get(url)

    monkeypatch.setattr(cli.httpx, "post", post)
    monkeypatch.setattr(cli.httpx, "get", get)
    assert cli.main(["--url", "http://chaos.test", "kill", "--target", "api"]) == 0
    assert seen[-1].url.path == "/faults/kill" and seen[-1].url.params["target"] == "api"
    assert cli.main(["--url", "http://chaos.test", "list"]) == 0
    assert cli.main(["--url", "http://chaos.test", "reset"]) == 0
    assert seen[-1].url.path == "/reset"
    assert '"fault": "kill"' in capsys.readouterr().out


def test_cli_reports_unreachable_endpoint(monkeypatch, capsys) -> None:
    def post(url, **kw):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(cli.httpx, "post", post)
    assert cli.main(["--url", "http://nowhere", "leak"]) == 2
    assert "unreachable" in capsys.readouterr().err
