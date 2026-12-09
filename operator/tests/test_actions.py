from pathlib import Path

import pytest
from conftest import down, healthy

from shl_operator.actions import REGISTRY, Context
from shl_operator.models import Finding
from shl_operator.platform import FakePlatform, ReleaseStore


def ctx(tmp: Path, snap=None, finding=None) -> Context:
    rel = ReleaseStore(tmp / "rel")
    rel.seed({"tag": "1.0.0"})
    return Context(
        FakePlatform(),
        rel,
        snap or healthy(0),
        finding or Finding("container_down", "worker", "worker is exited"),
    )


def test_restart_starts_an_exited_container(tmp_path: Path) -> None:
    c = ctx(tmp_path, down(healthy(0), "worker"))
    r = REGISTRY["restart_container"].run(c, {})
    assert r.ok and "started worker" in r.detail
    assert c.platform.calls == [("start", "worker")]


def test_restart_running_container(tmp_path: Path) -> None:
    c = ctx(tmp_path)
    r = REGISTRY["restart_container"].run(c, {"service": "api"})
    assert r.detail == "restarted api"
    assert REGISTRY["start_container"].run(c, {}).detail == "started worker"


def test_rollback(tmp_path: Path) -> None:
    c = ctx(tmp_path)
    (tmp_path / "rel" / "1.1.0.json").write_text('{"tag": "1.1.0"}')
    (tmp_path / "rel" / "current.json").write_text('{"tag": "1.1.0"}')
    r = REGISTRY["rollback_release"].run(c, {})
    assert r.ok and r.data == {"from": "1.1.0", "to": "1.0.0"}
    assert c.releases.current_tag() == "1.0.0"
    assert ("restart", "api") in c.platform.calls
    assert REGISTRY["rollback_release"].intent(c, {}).service == "api"


def test_rollback_needs_another_good_release(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        REGISTRY["rollback_release"].run(ctx(tmp_path), {})


def test_clear_temp_and_rotate(tmp_path: Path) -> None:
    c = ctx(tmp_path, finding=Finding("disk_high", "worker", ""))
    intent = REGISTRY["clear_temp"].intent(c, {"path": "/scratch/tmp"})
    assert intent.paths == ("/scratch/tmp",) and intent.kind == "scratch"
    assert REGISTRY["clear_temp"].run(c, {}).ok
    assert REGISTRY["clear_temp"].run(c, {"older_than_min": 5}).ok
    cmds = [call[1][1] for call in c.platform.calls]
    assert cmds[0] == ("find", "/scratch/tmp", "-type", "f", "-delete")
    assert "-mmin" in cmds[1]
    r = REGISTRY["rotate_log"].run(c, {"keep_kb": 8})
    assert r.ok and "8 KB" in r.detail
    assert REGISTRY["rotate_log"].intent(c, {}).paths == ("/scratch/worker.log",)
    c.platform.exec_result = (1, "No space left on device")
    assert not REGISTRY["clear_temp"].run(c, {}).ok


def test_scale_respects_cap(tmp_path: Path) -> None:
    c = ctx(tmp_path, finding=Finding("queue_backlog", "worker", ""))
    r = REGISTRY["scale_worker"].run(c, {"max": 2})
    assert r.ok and r.data == {"from": 1, "to": 2}
    r = REGISTRY["scale_worker"].run(c, {"max": 2})
    assert not r.ok and "cap" in r.detail


def test_terminate_only_old_non_protected_sessions(tmp_path: Path) -> None:
    snap = healthy(0)
    snap.db_blockers = [
        {"pid": 1, "app": "chaos-lock", "age_s": 30},
        {"pid": 2, "app": "migration", "age_s": 30},
        {"pid": 3, "app": "x", "age_s": 1},
    ]
    c = ctx(tmp_path, snap, Finding("db_blocked", "postgres", ""))
    r = REGISTRY["terminate_db_blockers"].run(c, {"min_age_s": 5})
    assert r.ok and r.data["pids"] == [1]
    snap.db_blockers = [{"pid": 3, "app": "x", "age_s": 1}]
    assert not REGISTRY["terminate_db_blockers"].run(c, {}).ok


def test_flag_escalates(tmp_path: Path) -> None:
    r = REGISTRY["flag"].run(ctx(tmp_path), {"message": "look", "suggest": "do x"})
    assert r.escalate and "do x" in r.detail
