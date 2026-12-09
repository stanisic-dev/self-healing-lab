from pathlib import Path

import pytest
from conftest import ROOT

from shl_operator.actions import REGISTRY
from shl_operator.runbooks import Library, RunbookError, parse


def base(**kw):
    doc = {"name": "x", "match": "container_down", "steps": [{"action": "restart_container"}]}
    doc.update(kw)
    return doc


def test_shipped_runbooks_load() -> None:
    lib = Library.load_dir(ROOT / "runbooks", REGISTRY)
    assert len(lib.by_name) >= 8
    assert lib.find("container_down", "worker").name == "restart-crashed-container"
    assert lib.find("container_down", "postgres") is None
    assert lib.find("data_service_down", "postgres").name == "db-primary-down"


@pytest.mark.parametrize(
    ("doc", "msg"),
    [
        ({"match": "a", "steps": []}, "missing field"),
        (base(steps=[{"action": "rm_rf"}]), "unknown action"),
        (base(steps=[]), "no steps"),
        (base(match=[]), "match is empty"),
        (base(verify={"condition": "vibes"}), "verify condition"),
        (base(max_attempts=0), "max_attempts"),
    ],
)
def test_invalid_runbooks(doc, msg) -> None:
    with pytest.raises(RunbookError, match=msg):
        parse(doc, REGISTRY)


def test_backoff_repeats_last_value() -> None:
    rb = parse(base(backoff_s=[0, 5]), REGISTRY)
    assert [rb.backoff(n) for n in (1, 2, 3, 4)] == [0, 5, 5, 5]
    assert parse(base(backoff_s=[]), REGISTRY).backoff(3) == 0


def test_step_params_are_kept() -> None:
    rb = parse(base(steps=[{"action": "scale_worker", "by": 2, "max": 4}]), REGISTRY)
    assert rb.steps[0].params == {"by": 2, "max": 4}


def test_library_checks_fallbacks_and_duplicates() -> None:
    a = parse(base(on_failure="missing"), REGISTRY)
    with pytest.raises(RunbookError, match="unknown"):
        Library([a])
    b = parse(base(), REGISTRY)
    with pytest.raises(RunbookError, match="duplicate"):
        Library([b, b])


def test_empty_dir_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(RunbookError, match="no runbooks"):
        Library.load_dir(tmp_path, REGISTRY)


def test_single_document_file(tmp_path: Path) -> None:
    (tmp_path / "one.yaml").write_text(
        "name: one\nmatch: [a, b]\ntargets: [api]\nsteps: [{action: flag}]\n"
    )
    lib = Library.load_dir(tmp_path, REGISTRY)
    assert lib.find("b", "api") is not None
    assert lib.find("b", "worker") is None
