import json
from pathlib import Path

from conftest import ROOT, Lab, down, healthy
from shl_operator import report
from shl_operator.actions import REGISTRY
from shl_operator.runbooks import Library


def resolved(lab: Lab):
    def world(t: float):
        if ("start", "worker") in lab.platform.calls:
            return healthy(t)
        return down(healthy(t, ready_ms=1500.0), "worker")

    lab.run(world, 30)
    return lab.engine.closed[0]


def test_markdown_postmortem_sections(lab: Lab) -> None:
    inc = resolved(lab)
    lib = Library.load_dir(ROOT / "runbooks", REGISTRY)
    md = report.markdown(inc, lib)
    for section in (
        "## Summary",
        "## Timeline",
        "## Actions",
        "## Verification",
        "## Diagnosis",
        "## Follow-ups",
    ):
        assert section in md
    assert "**resolved**" in md and "restart_container" in md
    assert "worst 1500.0 ms" in md


def test_write_json_and_markdown(lab: Lab, tmp_path: Path) -> None:
    inc = resolved(lab)
    inc.llm_summary = "Worker died, was restarted, recovery verified."
    j, m = report.write(inc, tmp_path / "pm")
    data = json.loads(j.read_text())
    assert data["state"] == "resolved" and data["actions"]
    assert "Model summary (advisory)" in m.read_text()


def test_escalated_and_observed_wording(tmp_path: Path) -> None:
    lab = Lab(tmp_path / "a")
    lab.run(lambda t: down(healthy(t), "postgres"), 10)
    md = report.markdown(lab.engine.closed[0])
    assert "Escalated to a human" in md and "Not verified" in md
    lab2 = Lab(tmp_path / "b", dry_run=True)
    lab2.run(lambda t: down(healthy(t), "worker"), 10)
    md2 = report.markdown(lab2.engine.closed[0])
    assert "Dry-run" in md2 and "None." in md2


def test_refused_action_is_reported(tmp_path: Path) -> None:
    lab = Lab(tmp_path, max_per_hour=0)
    lab.run(lambda t: down(healthy(t), "worker"), 10)
    assert "refused by the guard" in report.markdown(lab.engine.closed[0])
