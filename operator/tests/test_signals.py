import httpx
from conftest import healthy
from shl_operator.models import ContainerInfo
from shl_operator.platform import FakePlatform, ReleaseStore
from shl_operator.signals import Collector, parse_metrics

API_METRICS = """# HELP process_resident_memory_bytes x
process_resident_memory_bytes 1.25e+08
api_requests_total{path="/readyz",code="200"} 3.0
api_requests_total{path="/orders",code="201"} 2.0
bogus line
"""
WORKER_METRICS = """worker_scratch_used_ratio 0.5
worker_heartbeat_timestamp 1.0
worker_queue_depth 12.0
"""


def test_parse_metrics_sums_labelled_series() -> None:
    m = parse_metrics(API_METRICS)
    assert m["api_requests_total"] == 5.0
    assert m["process_resident_memory_bytes"] == 125e6


def collector(tmp_path, handler, containers=None) -> Collector:
    rel = ReleaseStore(tmp_path / "rel")
    rel.seed({"tag": "1.0.0"})
    plat = FakePlatform(containers or healthy(0).containers)
    return Collector(
        plat,
        rel,
        "http://api:8000/",
        "http://worker:9101/metrics",
        blockers=lambda: [{"pid": 7, "app": "x", "age_s": 9.0}],
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_snapshot_reads_everything(tmp_path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/readyz":
            return httpx.Response(200, json={"db": "ok", "redis": "ok", "queue_depth": 4})
        if req.url.host == "api":
            return httpx.Response(200, text=API_METRICS)
        return httpx.Response(200, text=WORKER_METRICS)

    s = collector(tmp_path, handler).snapshot(now=5.0)
    assert s.ready_code == 200 and s.ready_ms is not None
    assert s.api_rss_mb == 125.0
    assert s.scratch_ratio == 0.5 and s.queue_depth == 4  # readiness wins
    assert s.worker_heartbeat_age_s is not None and s.worker_heartbeat_age_s > 1000
    assert s.db_blockers[0]["pid"] == 7
    assert s.release_tag == "1.0.0" and s.good_releases == ["1.0.0"]
    assert s.summary()["services"]["api"] == "running"


def test_snapshot_survives_dead_endpoints(tmp_path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    c = collector(tmp_path, handler)
    c.blockers = lambda: (_ for _ in ()).throw(RuntimeError("db down"))
    s = c.snapshot(now=1.0)
    assert s.ready_code is None and s.ready_ms is not None
    assert s.api_rss_mb is None and s.scratch_ratio is None and s.db_blockers == []


def test_stopped_api_is_not_probed(tmp_path) -> None:
    containers = dict(healthy(0).containers)
    containers["api"] = ContainerInfo("api", "shl-api-1", "exited")
    containers["worker"] = ContainerInfo("worker", "shl-worker-1", "exited")
    called: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        called.append(str(req.url))
        return httpx.Response(500)

    s = collector(tmp_path, handler, containers).snapshot(now=1.0)
    assert called == [] and s.ready_code is None


def test_release_store_edge_cases(tmp_path) -> None:
    rel = ReleaseStore(tmp_path / "r")
    assert rel.current() == {} and rel.current_tag() is None and rel.good() == []
    rel.seed({"tag": "1.0.0"})
    rel.seed({"tag": "1.0.0"})  # idempotent
    assert rel.mark_good("1.0.0") is False
    assert rel.mark_good("1.1.0") is True
    assert rel.good() == ["1.0.0", "1.1.0"]
