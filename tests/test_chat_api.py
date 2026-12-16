import pytest
from fastapi.testclient import TestClient

from agent.graph import AgentResult
from api.main import create_app
from api.ratelimit import TokenBucketLimiter
from extraction.llm_client import BudgetExceeded


class FakeAgent:
    def __init__(self, error=None):
        self.questions, self.error = [], error

    async def ask(self, question):
        self.questions.append(question)
        if self.error:
            raise self.error
        return AgentResult("Python leads (62% of 136 postings).",
                           trace=[dict(tool="search_postings", arguments=dict(role="data engineer"), result="...", content="...")],
                           steps=2, prompt_tokens=4000, completion_tokens=300, cost_usd=0.0014, latency_s=1.8)


class FakeRepo:
    def roles(self): return []


def client(agent=None, ask_limiter=None):
    return TestClient(create_app(repository=FakeRepo(), agent=agent or FakeAgent(), ask_limiter=ask_limiter))


def test_asking_returns_the_answer_the_tools_used_and_the_cost():
    agent = FakeAgent()
    body = client(agent).post("/ask", json={"question": "What do data engineers need?"}).json()
    assert body["answer"].startswith("Python leads") and body["cost_usd"] == 0.0014 and body["latency_s"] == 1.8
    assert body["tools"] == [dict(tool="search_postings", arguments=dict(role="data engineer"))]
    assert agent.questions == ["What do data engineers need?"]


@pytest.mark.parametrize("question", ["", "   ", "x" * 501])
def test_empty_and_oversized_questions_are_rejected_before_any_model_call(question):
    agent = FakeAgent()
    assert client(agent).post("/ask", json={"question": question}).status_code == 422
    assert agent.questions == []


def test_asking_is_limited_much_more_tightly_than_the_rest_of_the_api():
    t = [0.0]
    limiter = TokenBucketLimiter(rate_per_sec=1 / 60, burst=2, clock=lambda: t[0])
    c = client(ask_limiter=limiter)
    codes = [c.post("/ask", json={"question": "q"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert "retry-after" in c.post("/ask", json={"question": "q"}).headers
    assert c.get("/health").status_code == 200                        # the limit applies to /ask only


def test_a_spent_budget_is_a_clear_503_not_a_crash():
    r = client(FakeAgent(error=BudgetExceeded("spent $1.00 of the $1.00 budget"))).post("/ask", json={"question": "q"})
    assert r.status_code == 503 and "budget" in r.json()["detail"].lower()


def test_a_missing_llm_key_is_a_503_that_says_chat_is_not_configured():
    from agent.service import ChatNotConfigured
    r = client(FakeAgent(error=ChatNotConfigured("TOGETHER_API_KEY is not set"))).post("/ask", json={"question": "q"})
    assert r.status_code == 503 and "not configured" in r.json()["detail"].lower()


def test_the_chat_page_is_served_and_shows_where_numbers_come_from():
    page = client().get("/chat")
    assert page.status_code == 200 and "What I looked up" in page.text and "/ask" in page.text
    assert "innerHTML" not in page.text                                # answers are model output: never injected as HTML
