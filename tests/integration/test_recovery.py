"""Inject real faults into the running stack and assert the operator recovers within the SLO.

The SLO here is the lab's recovery objective: a verified fix within 60 seconds of the fault.
"""

from __future__ import annotations

import time

import pytest

pytestmark = pytest.mark.integration
RECOVERY_SLO_S = 60.0


def resolved_after(stack, code: str, since: float):
    def pred():
        for inc in stack.status()["incidents"]:
            if inc["diagnosis"] == code and inc["first_seen_at"] >= since - 1:
                return inc if inc["state"] in {"resolved", "escalated"} else None
        return None

    return pred


@pytest.mark.parametrize(
    ("fault", "params", "code", "action"),
    [
        ("kill", {"target": "worker"}, "container_down", "restart_container"),
        ("bad-deploy", {}, "bad_release", "rollback_release"),
        ("slow-db", {"seconds": 300}, "db_blocked", "terminate_db_blockers"),
        ("disk-fill", {}, "disk_high", "clear_temp"),
    ],
)
def test_fault_is_healed_within_slo(stack, fault, params, code, action) -> None:
    assert stack.wait_until(stack.healthy, 90), "stack not healthy before the fault"
    t0 = time.time()
    stack.inject(fault, **params)
    inc = stack.wait_until(resolved_after(stack, code, t0), RECOVERY_SLO_S + 30)
    assert inc, f"no closed {code} incident"
    assert inc["state"] == "resolved", inc
    assert inc["closed_at"] - t0 <= RECOVERY_SLO_S, f"took {inc['closed_at'] - t0:.0f}s"
    assert action in [a["action"] for a in inc["actions"]]
    # the readiness probe is green again and an order goes through
    assert stack.http.get(f"{stack.api}/readyz").status_code == 200
    assert (
        stack.http.post(f"{stack.api}/orders", json={"item": "after-" + fault}).status_code == 201
    )


def test_data_service_is_escalated_not_touched(stack) -> None:
    assert stack.wait_until(stack.healthy, 90)
    t0 = time.time()
    stack.inject("dep-down", target="postgres")
    try:
        inc = stack.wait_until(resolved_after(stack, "data_service_down", t0), 30)
        assert inc and inc["state"] == "escalated"
        assert [a["action"] for a in inc["actions"]] == ["flag"]
        assert "exited" in stack.compose("ps", "-a", "postgres", "--format", "{{.State}}")
    finally:
        stack.compose("start", "postgres")  # the human step
    assert stack.wait_until(stack.healthy, 90)


def test_postmortems_are_written(stack) -> None:
    out = stack.compose("exec", "-T", "operator", "ls", "/reports")
    md = [line for line in out.split() if line.endswith(".md")]
    assert len(md) >= 4
    body = stack.compose("exec", "-T", "operator", "sh", "-c", "cat /reports/*bad_release.md")
    assert "## Timeline" in body and "rolled back" in body
