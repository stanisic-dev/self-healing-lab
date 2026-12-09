from conftest import down, healthy

from shl_operator.detect import Thresholds, detect

DATA = frozenset({"postgres"})
TH = Thresholds()


def codes(snap) -> list[str]:
    return [f.key for f in detect(snap, TH, DATA)]


def test_healthy_has_no_findings() -> None:
    assert codes(healthy(0)) == []


def test_stopped_stateless_container() -> None:
    assert codes(down(healthy(0), "worker")) == ["container_down:worker"]


def test_stopped_data_service_is_its_own_code() -> None:
    snap = down(healthy(0), "postgres")
    snap.ready_code, snap.ready = 503, {"db": "error: OperationalError", "redis": "ok"}
    assert codes(snap) == ["data_service_down:postgres"]


def test_redis_down_explains_api_not_ready() -> None:
    snap = down(healthy(0), "redis")
    snap.ready_code, snap.ready = 503, {"db": "ok", "redis": "error: ConnectionError"}
    assert codes(snap) == ["container_down:redis"]


def test_lock_with_blockers_is_db_blocked() -> None:
    snap = healthy(0, ready_code=503, ready={"db": "timeout", "redis": "ok"}, ready_ms=850.0)
    snap.db_blockers = [{"pid": 42, "app": "x", "age_s": 12.0}]
    found = detect(snap, TH, DATA)
    assert [f.key for f in found] == ["db_blocked:postgres"]
    assert "oldest 12s" in found[0].evidence


def test_timeout_without_blockers_is_generic() -> None:
    snap = healthy(0, ready_code=503, ready={"db": "timeout", "redis": "ok"})
    assert codes(snap) == ["api_not_ready:api"]


def test_unproven_release_is_bad_release() -> None:
    snap = healthy(0, ready_code=503, ready={"db": "error: OperationalError", "redis": "ok"})
    snap.release_tag = "1.1.0"
    assert codes(snap) == ["bad_release:api"]


def test_slow_answer_breaks_slo() -> None:
    snap = healthy(0, ready_ms=1500.0)
    assert codes(snap) == ["api_not_ready:api"]
    assert "1500 ms" in detect(snap, TH, DATA)[0].evidence


def test_no_answer_at_all() -> None:
    snap = healthy(0, ready_code=None, ready={}, ready_ms=None)
    assert "did not answer" in detect(snap, TH, DATA)[0].evidence


def test_memory_explains_not_ready_and_sorts_first() -> None:
    snap = healthy(0, api_rss_mb=200.0, ready_code=503, ready={"db": "ok", "redis": "ok"})
    assert codes(snap) == ["memory_high:api"]


def test_disk_and_backlog() -> None:
    snap = healthy(0, scratch_ratio=0.95, queue_depth=900)
    # a full disk explains the backlog
    assert codes(snap) == ["disk_high:worker"]
    assert codes(healthy(0, queue_depth=900)) == ["queue_backlog:worker"]


def test_stale_heartbeat() -> None:
    assert codes(healthy(0, worker_heartbeat_age_s=60.0)) == ["worker_stuck:worker"]


def test_missing_container_record_is_ignored() -> None:
    snap = healthy(0)
    del snap.containers["web"]
    assert codes(snap) == []
