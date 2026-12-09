import io
import json

import httpx
from conftest import Lab, down, healthy
from shl_operator import llm
from shl_operator.notify import MemoryNotifier, MultiNotifier, StdoutNotifier, WebhookNotifier


def test_stdout_is_json_lines() -> None:
    buf = io.StringIO()
    StdoutNotifier(buf).send("detected", None, "hello")
    assert json.loads(buf.getvalue())["message"] == "hello"


def test_webhook_posts_and_survives_errors() -> None:
    seen: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        return httpx.Response(200 if len(seen) == 1 else 500)

    hook = WebhookNotifier(
        "http://hook.test/x", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    hook.send("detected", None, "a")
    hook.send("resolved", None, "b")
    assert [s["event"] for s in seen] == ["detected", "resolved"]
    assert hook.failures == 1


def test_multi_fans_out() -> None:
    a, b = MemoryNotifier(), MemoryNotifier()
    MultiNotifier(a, b).send("x", None, "m")
    assert a.events() == b.events() == ["x"]


def test_llm_is_off_without_a_key(monkeypatch, lab: Lab) -> None:
    monkeypatch.delenv("SHL_LLM_API_KEY", raising=False)
    assert not llm.enabled()
    lab.run(lambda t: down(healthy(t), "postgres"), 10)
    assert llm.summarise(lab.engine.closed[0]) is None


def test_llm_summary_with_key(monkeypatch, lab: Lab) -> None:
    monkeypatch.setenv("SHL_LLM_API_KEY", "k")
    monkeypatch.setenv("SHL_LLM_BASE_URL", "http://llm.test/v1")
    lab.run(lambda t: down(healthy(t), "postgres"), 10)
    inc = lab.engine.closed[0]

    def ok(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer k"
        body = json.loads(req.content)
        assert body["messages"][0]["role"] == "system"
        return httpx.Response(200, json={"choices": [{"message": {"content": " Summary. "}}]})

    client = httpx.Client(transport=httpx.MockTransport(ok))
    assert llm.summarise(inc, client) == "Summary."
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    assert llm.summarise(inc, bad) is None
