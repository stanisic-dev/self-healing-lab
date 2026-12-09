import json
from pathlib import Path

from shl_operator.guard import Guard, GuardConfig, Intent


def guard(tmp: Path, **kw) -> Guard:
    g = Guard(GuardConfig(**kw), audit_path=tmp / "a" / "audit.jsonl")
    g.volumes = {"postgres": ("shl_pgdata",), "api": ("shl_releases",), "worker": ()}
    return g


def test_data_services_follow_volumes(tmp_path: Path) -> None:
    g = guard(tmp_path)
    assert g.data_services() == {"postgres"}
    g.volumes["custom"] = ("pgdata",)
    assert g.data_services() == {"postgres", "custom"}


def test_never_touches_data_volume_services(tmp_path: Path) -> None:
    g = guard(tmp_path)
    for kind in ("container", "scratch", "scale", "config"):
        d = g.check(Intent("restart_container", kind, "postgres", "k"), 0)
        assert not d.allowed and "protected data volume" in d.reason
    # ending a session is not touching storage
    assert g.check(Intent("terminate_db_blockers", "db_session", "postgres", "k"), 0).allowed


def test_paths_must_be_allow_listed(tmp_path: Path) -> None:
    g = guard(tmp_path)
    ok = Intent("clear_temp", "scratch", "worker", "k", ("/scratch/tmp/a",))
    assert g.check(ok, 0).allowed
    for bad in ("/scratch", "/var/lib/postgresql/data", "/scratch/tmp/../../etc"):
        d = g.check(Intent("clear_temp", "scratch", "worker", "k", (bad,)), 0)
        assert not d.allowed, bad


def test_hourly_limit_and_window(tmp_path: Path) -> None:
    g = guard(tmp_path, max_actions_per_hour=2, max_actions_per_key_per_hour=10)
    i = Intent("restart_container", "container", "api", "k")
    for t in (0, 1):
        assert g.check(i, t).allowed
        g.record(i, t, {"ok": True})
    d = g.check(i, 2)
    assert not d.allowed and "hourly limit" in d.reason
    assert g.actions_last_hour(2) == 2
    assert g.check(i, 3602).allowed  # the window slides


def test_per_key_limit(tmp_path: Path) -> None:
    g = guard(tmp_path, max_actions_per_key_per_hour=1)
    a = Intent("restart_container", "container", "api", "k1")
    g.record(a, 0, {"ok": True})
    assert not g.check(a, 1).allowed
    assert g.check(Intent("restart_container", "container", "api", "k2"), 1).allowed


def test_dry_run_and_notify(tmp_path: Path) -> None:
    g = guard(tmp_path, dry_run=True)
    d = g.check(Intent("restart_container", "container", "api", "k"), 0)
    assert not d.allowed and d.dry_run
    assert g.check(Intent("flag", "notify", "api", "k"), 0).allowed
    g.record(Intent("flag", "notify", "api", "k"), 0, {"ok": True})
    assert g.actions_last_hour(0) == 0  # notifications do not count


def test_audit_log_has_every_decision(tmp_path: Path) -> None:
    g = guard(tmp_path)
    i = Intent("restart_container", "container", "postgres", "k")
    g.check(i, 5)
    g.record(Intent("restart_container", "container", "api", "k"), 6, {"ok": True})
    lines = [json.loads(x) for x in (tmp_path / "a" / "audit.jsonl").read_text().splitlines()]
    assert [x["event"] for x in lines] == ["decision", "action"]
    assert lines[0]["decision"]["allowed"] is False


def test_no_audit_path_is_fine() -> None:
    g = Guard(GuardConfig())
    g.audit("x", 0)
