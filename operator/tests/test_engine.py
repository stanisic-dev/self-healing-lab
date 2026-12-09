import itertools
from pathlib import Path

from conftest import Lab, down, healthy
from shl_operator.state import State


def only(lab: Lab):
    assert len(lab.engine.closed) == 1, [i.to_dict() for i in lab.engine.closed]
    return lab.engine.closed[0]


def test_crash_is_restarted_and_verified(lab: Lab) -> None:
    crashed = {"on": True}

    def world(t: float):
        if ("start", "worker") in lab.platform.calls:
            crashed["on"] = False
        return down(healthy(t), "worker") if crashed["on"] else healthy(t)

    lab.run(world, 30)
    inc = only(lab)
    assert inc.state is State.RESOLVED
    assert [a["action"] for a in inc.actions] == ["restart_container"]
    states = [e["state"] for e in inc.timeline if e["kind"] == "state"]
    assert states == ["diagnosed", "mitigating", "verifying", "resolved"]
    assert lab.notifier.events() == ["detected", "resolved"]
    assert inc.time_to_recover_s is not None and inc.time_to_recover_s < 20


def test_one_bad_tick_is_not_an_incident(lab: Lab) -> None:
    lab.tick(down(healthy(0), "worker"))
    lab.tick()
    lab.tick()
    assert not lab.engine.open and not lab.engine.closed


def test_finding_that_clears_before_action(tmp_path: Path) -> None:
    lab = Lab(tmp_path)
    lab.engine.config.confirm_ticks = 1
    lab.engine.tick(down(healthy(1), "worker"))  # opens, diagnoses on the next tick
    inc = next(iter(lab.engine.open.values()))
    inc.state = State.DETECTED  # rewind: pretend diagnosis has not happened
    lab.engine.tick(healthy(3))
    assert lab.engine.closed[0].outcome == "resolved"
    assert lab.engine.closed[0].timeline[-1]["msg"] == "cleared before any action"


def test_retries_with_backoff_then_escalates(lab: Lab) -> None:
    lab.run(lambda t: down(healthy(t), "worker"), 240)
    inc = only(lab)
    assert inc.state is State.ESCALATED
    restarts = [a for a in inc.actions if a["action"] == "restart_container"]
    assert len(restarts) == 3
    gaps = [b["t"] - a["t"] for a, b in itertools.pairwise(restarts)]
    assert gaps[1] > gaps[0]  # back-off grows
    assert lab.notifier.events()[-1] == "escalated"


def test_data_service_is_flagged_not_touched(lab: Lab) -> None:
    lab.run(lambda t: down(healthy(t, ready_code=503), "postgres"), 10)
    inc = only(lab)
    assert inc.state is State.ESCALATED
    assert lab.platform.calls == []
    assert "Suggested" in inc.timeline[-2]["msg"]


def test_dry_run_records_plan_and_changes_nothing(tmp_path: Path) -> None:
    lab = Lab(tmp_path, dry_run=True)
    lab.run(lambda t: down(healthy(t), "worker"), 12)
    inc = only(lab)
    assert inc.state is State.OBSERVED
    assert lab.platform.calls == []
    assert any(e["kind"] == "plan" for e in inc.timeline)


def test_blast_radius_limit_escalates(tmp_path: Path) -> None:
    lab = Lab(tmp_path, max_per_hour=0)
    lab.run(lambda t: down(healthy(t), "worker"), 10)
    inc = only(lab)
    assert inc.state is State.ESCALATED
    assert "hourly limit" in inc.actions[0]["refused"]


def test_bad_release_is_rolled_back(lab: Lab) -> None:
    rel = lab.releases.root
    (rel / "1.1.0.json").write_text('{"tag": "1.1.0"}')
    (rel / "current.json").write_text('{"tag": "1.1.0"}')

    def world(t: float):
        tag = lab.releases.current_tag()
        if tag == "1.1.0":
            return healthy(t, ready_code=503, ready={"db": "error", "redis": "ok"}, release_tag=tag)
        return healthy(t, release_tag=tag, good_releases=lab.releases.good())

    lab.run(world, 40)
    inc = only(lab)
    assert inc.finding.code == "bad_release" and inc.state is State.RESOLVED
    assert lab.releases.current_tag() == "1.0.0"


def test_new_release_becomes_good_after_holding_ready(lab: Lab) -> None:
    lab.run(lambda t: healthy(t, release_tag="1.2.0"), 8)
    assert "1.2.0" not in lab.releases.good()
    lab.run(lambda t: healthy(t, release_tag="1.2.0"), 14)
    assert "1.2.0" in lab.releases.good()
    assert "release_good" in lab.notifier.events()


def test_symptoms_during_mitigation_attach_to_the_incident(lab: Lab) -> None:
    phase = {"n": 0}

    def world(t: float):
        phase["n"] += 1
        if ("restart", "api") not in lab.platform.calls:
            return healthy(t, api_rss_mb=220.0)
        if phase["n"] < 8:  # restarting: briefly not running
            return down(healthy(t), "api", "restarting")
        return healthy(t)

    lab.run(world, 40)
    inc = only(lab)
    assert inc.finding.code == "memory_high" and inc.state is State.RESOLVED
    assert "container_down:api" in inc.related


def test_fallback_runbook_after_exhaustion(lab: Lab) -> None:
    rel = lab.releases.root
    (rel / "0.9.0.json").write_text('{"tag": "0.9.0"}')
    (rel / "good.json").write_text('["0.9.0", "1.0.0"]')

    def world(t: float):
        if lab.releases.current_tag() == "0.9.0":
            return healthy(t, release_tag="0.9.0", good_releases=["0.9.0", "1.0.0"])
        return healthy(
            t, ready_code=503, ready={"db": "ok", "redis": "ok"}, good_releases=["0.9.0", "1.0.0"]
        )

    lab.run(world, 200)
    inc = only(lab)
    assert inc.tried == ["api-not-ready", "bad-release"]
    assert inc.state is State.RESOLVED
    assert any(e["msg"].startswith("api-not-ready exhausted") for e in inc.timeline)


def test_queue_backlog_scales_and_verifies_draining(lab: Lab) -> None:
    depth = {"d": 1500}

    def world(t: float):
        if lab.platform.replicas("worker") > 1:
            depth["d"] = max(0, depth["d"] - 200)
        return healthy(t, queue_depth=depth["d"])

    lab.run(world, 40)
    inc = only(lab)
    assert inc.state is State.RESOLVED
    assert lab.platform.replicas("worker") == 2


def test_failing_action_does_not_crash_the_loop(lab: Lab) -> None:
    def boom(service: str) -> None:
        raise OSError("docker socket gone")

    lab.platform.start = boom  # type: ignore[method-assign]
    lab.platform.restart = boom  # type: ignore[method-assign]
    lab.run(lambda t: down(healthy(t), "worker"), 30)
    inc = next(iter(lab.engine.open.values()), None) or lab.engine.closed[0]
    assert inc.actions[0]["ok"] is False
    assert "OSError" in inc.actions[0]["detail"]


def test_slo_breach_time_is_counted(lab: Lab) -> None:
    def world(t: float):
        if ("restart", "api") in lab.platform.calls:
            return healthy(t)
        return healthy(t, api_rss_mb=230.0, ready_code=503, ready_ms=900.0)

    lab.run(world, 30)
    inc = only(lab)
    assert inc.slo_bad_s > 0 and inc.worst_ms == 900.0


def test_no_runbook_escalates(lab: Lab) -> None:
    lab.engine.library.by_name.pop("worker-stuck")
    lab.run(lambda t: healthy(t, worker_heartbeat_age_s=99.0), 8)
    assert only(lab).timeline[-1]["msg"] == "no runbook matches this finding"


def test_escalated_key_is_held_until_it_clears(lab: Lab) -> None:
    lab.run(lambda t: down(healthy(t, ready_code=503), "postgres"), 30)
    assert len(lab.engine.closed) == 1
    assert lab.notifier.events().count("detected") == 1
    lab.run(lambda t: healthy(t), 6)
    assert not lab.engine.held
    lab.run(lambda t: down(healthy(t, ready_code=503), "postgres"), 10)
    assert len(lab.engine.closed) == 2


def test_generic_symptom_waits_for_a_specific_cause(lab: Lab) -> None:
    slow = {"db": "timeout", "redis": "ok"}
    lab.tick(healthy(0, ready_code=503, ready=slow))
    lab.tick(healthy(0, ready_code=503, ready=slow))
    assert not lab.engine.open  # api_not_ready needs a third tick
    blocked = healthy(0, ready_code=503, ready=slow)
    blocked.db_blockers = [{"pid": 9, "app": "x", "age_s": 6.0}]
    lab.tick(blocked)
    lab.tick(blocked)
    assert list(lab.engine.open) == ["db_blocked:postgres"]


def test_draining_backlog_settles_instead_of_reopening(lab: Lab) -> None:
    depth = {"d": 3000}

    def world(t: float):
        if lab.platform.replicas("worker") > 1:
            depth["d"] = max(0, depth["d"] - 60)
        return healthy(t, queue_depth=depth["d"])

    lab.run(world, 80)
    assert len(lab.engine.closed) == 1
    assert lab.engine.closed[0].state is State.RESOLVED
    assert lab.platform.replicas("worker") == 2
