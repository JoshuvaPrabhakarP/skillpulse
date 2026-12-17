import json

import httpx
import pytest

from extraction.llm_client import BudgetExceeded, CostTracker, LLMError, TogetherClient

PRICES = {"m/flash": (0.24, 0.96)}          # dollars per million input / output tokens
OK = {"choices": [{"message": {"content": '{"skills": []}'}}], "usage": {"prompt_tokens": 1500, "completion_tokens": 100}}


def client(handler, budget=5.0, log=None, sleeps=None, retries=3):
    tracker = CostTracker(PRICES, budget_usd=budget, log_path=log)
    return TogetherClient("sk-test-secret", tracker, transport=httpx.MockTransport(handler),
                          sleep=(sleeps.append if sleeps is not None else lambda s: None), max_retries=retries), tracker


def test_a_successful_call_returns_text_usage_and_cost():
    c, t = client(lambda r: httpx.Response(200, json=OK))
    res = c.chat("m/flash", [{"role": "user", "content": "hi"}])
    assert res.text == '{"skills": []}' and (res.usage.prompt_tokens, res.usage.completion_tokens) == (1500, 100)
    assert res.cost_usd == pytest.approx((1500 * 0.24 + 100 * 0.96) / 1e6) and t.spent == pytest.approx(res.cost_usd)


def test_request_carries_auth_model_messages_and_schema_but_the_key_never_leaks_into_errors():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(400, json={"error": {"message": "bad request"}})

    c, _ = client(handler)
    fmt = {"type": "json_schema", "json_schema": {"name": "x", "schema": {"type": "object"}}}
    with pytest.raises(LLMError) as e:
        c.chat("m/flash", [{"role": "user", "content": "hi"}], response_format=fmt, max_tokens=300)
    assert seen["auth"] == "Bearer sk-test-secret"
    assert seen["body"]["model"] == "m/flash" and seen["body"]["response_format"] == fmt
    assert seen["body"]["max_tokens"] == 300 and seen["body"]["temperature"] == 0
    assert "sk-test-secret" not in str(e.value) and "400" in str(e.value)


def test_rate_limits_and_server_errors_are_retried_with_backoff_then_succeed():
    replies = iter([httpx.Response(429, headers={"retry-after": "2"}), httpx.Response(503), httpx.Response(200, json=OK)])
    sleeps = []
    c, _ = client(lambda r: next(replies), sleeps=sleeps)
    assert c.chat("m/flash", [{"role": "user", "content": "hi"}]).text
    assert sleeps[0] == 2 and sleeps[1] > 0          # honours Retry-After, then backs off


def test_gives_up_after_the_retry_limit():
    calls = []
    c, _ = client(lambda r: (calls.append(1), httpx.Response(500))[1], retries=2)
    with pytest.raises(LLMError, match="500"):
        c.chat("m/flash", [{"role": "user", "content": "hi"}])
    assert len(calls) == 3                            # first try + 2 retries


def test_client_errors_are_not_retried():
    calls = []
    c, _ = client(lambda r: (calls.append(1), httpx.Response(401))[1])
    with pytest.raises(LLMError, match="401"):
        c.chat("m/flash", [{"role": "user", "content": "hi"}])
    assert len(calls) == 1


def test_the_budget_stops_calls_before_they_are_made():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={**OK, "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}})

    c, t = client(handler, budget=0.20)               # one call costs $0.24
    c.chat("m/flash", [{"role": "user", "content": "hi"}])
    assert t.spent == pytest.approx(0.24)
    with pytest.raises(BudgetExceeded):
        c.chat("m/flash", [{"role": "user", "content": "hi"}])
    assert len(calls) == 1                            # no second HTTP request was sent


def test_a_model_without_a_known_price_is_refused():
    c, _ = client(lambda r: httpx.Response(200, json=OK))
    with pytest.raises(LLMError, match="price"):
        c.chat("mystery/model", [{"role": "user", "content": "hi"}])


def test_every_call_is_logged_for_cost_and_latency_tracking(tmp_path):
    log = tmp_path / "calls.jsonl"
    c, _ = client(lambda r: httpx.Response(200, json=OK), log=log)
    c.chat("m/flash", [{"role": "user", "content": "hi"}], tag="dev-run-1")
    rec = json.loads(log.read_text().splitlines()[0])
    assert rec["model"] == "m/flash" and rec["tag"] == "dev-run-1"
    assert rec["prompt_tokens"] == 1500 and rec["cost_usd"] > 0 and rec["latency_s"] >= 0


TOOL_REPLY = {"choices": [{"message": {"content": None, "tool_calls": [
    {"id": "call_1", "type": "function", "function": {"name": "search_postings", "arguments": '{"role": "data engineer", "limit": 5}'}}]}}],
    "usage": {"prompt_tokens": 800, "completion_tokens": 30}}


def test_tools_are_sent_and_tool_calls_come_back_parsed():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=TOOL_REPLY)

    c, _ = client(handler)
    tools = [{"type": "function", "function": {"name": "search_postings", "parameters": {"type": "object"}}}]
    res = c.chat("m/flash", [{"role": "user", "content": "hi"}], tools=tools)
    assert seen["body"]["tools"] == tools
    assert res.text == "" and res.tool_calls == [dict(id="call_1", name="search_postings", arguments={"role": "data engineer", "limit": 5})]
    assert res.message["tool_calls"][0]["id"] == "call_1"          # the raw assistant message, to put back into the conversation


def test_unparseable_tool_arguments_become_an_error_marker_not_a_crash():
    bad = json.loads(json.dumps(TOOL_REPLY))
    bad["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = "{not json"
    c, _ = client(lambda r: httpx.Response(200, json=bad))
    call = c.chat("m/flash", [{"role": "user", "content": "hi"}], tools=[{}]).tool_calls[0]
    assert call["arguments"] is None and call["name"] == "search_postings"


def test_an_unwritable_call_log_never_loses_the_answer_or_the_spending_total(tmp_path):
    blocked = tmp_path / "afile"
    blocked.write_text("not a directory")                       # makes <afile>/calls.jsonl impossible to create
    c, t = client(lambda r: httpx.Response(200, json=OK), log=blocked / "calls.jsonl")
    res = c.chat("m/flash", [{"role": "user", "content": "hi"}])
    assert res.text and t.spent == pytest.approx(res.cost_usd) and t.log_failures == 1
