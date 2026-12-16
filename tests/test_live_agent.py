import json

from fastapi.testclient import TestClient
from mcp.client.client import Client

from agent.mcp_server import build_server
from agent.service import LiveAgent
from api.main import create_app
from api.ratelimit import TokenBucketLimiter
from extraction.llm_client import LLMResult, Usage
from tests.test_mcp_server import FakeRepo


def scripted_llm(messages, tools):
    """Calls search_postings on the first turn of each question, then answers from the tool result."""
    if messages[-1]["role"] == "tool":
        matched = json.loads(messages[-1]["content"])["matched"]
        return LLMResult(f"{matched} postings match.", Usage(100, 10), 0.1, "m", 0.0001, [], {"role": "assistant", "content": f"{matched} postings match."})
    call = dict(id="c1", name="search_postings", arguments=dict(role="data engineer"))
    msg = {"role": "assistant", "content": None, "tool_calls": [dict(id="c1", type="function", function=dict(name="search_postings", arguments="{}"))]}
    return LLMResult("", Usage(100, 10), 0.1, "m", 0.0001, [call], msg)


def app_with_live_agent():
    agent = LiveAgent(llm=scripted_llm, client_factory=lambda: Client(build_server(FakeRepo())))
    repo = FakeRepo()
    return create_app(repository=repo, agent=agent, ask_limiter=TokenBucketLimiter(rate_per_sec=100, burst=100)), agent


def test_many_requests_in_a_row_all_reuse_one_mcp_connection():
    """Regression: the MCP connection used to be opened inside the first request's task, and every later request
    failed with 'attempted to exit a cancel scope that isn't the current task's'."""
    app, _ = app_with_live_agent()
    with TestClient(app) as client:
        codes = [client.post("/ask", json={"question": f"q{i}"}).status_code for i in range(4)]
        body = client.post("/ask", json={"question": "again"}).json()
    assert codes == [200, 200, 200, 200] and body["answer"] == "212 postings match." and body["tools"][0]["tool"] == "search_postings"


def test_the_connection_is_closed_cleanly_when_the_app_shuts_down():
    app, agent = app_with_live_agent()
    with TestClient(app) as client:
        client.post("/ask", json={"question": "q"})
        assert agent._task is not None and not agent._task.done()
    assert agent._task.done()                                # the owner task ended with the app, no leaked subprocess
