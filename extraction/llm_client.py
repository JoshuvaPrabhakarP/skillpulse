"""A thin client for Together AI's OpenAI-compatible chat API, with the three things this project needs
around every call: retries, a hard spending cap, and a per-call log of tokens, cost and latency.

Plain httpx on purpose: no extra SDK, and the transport can be replaced by a fake in tests.
"""
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

BASE_URL = "https://api.together.ai/v1"
RETRYABLE = {429, 500, 502, 503, 504}


class LLMError(Exception):
    pass


class BudgetExceeded(LLMError):
    pass


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class LLMResult:
    text: str
    usage: Usage
    latency_s: float
    model: str
    cost_usd: float
    tool_calls: list = None       # [{id, name, arguments}] when the model asked to use tools
    message: dict = None          # the raw assistant message, to append to the conversation


class CostTracker:
    """Prices are dollars per million (input, output) tokens. Refuses unpriced models and stops at the budget."""

    def __init__(self, prices, budget_usd, log_path=None):
        self.prices, self.budget, self.spent, self.calls = dict(prices), budget_usd, 0.0, 0
        self.log_path = Path(log_path) if log_path else None
        self._lock = threading.Lock()      # embedding batches run on several threads
        self.log_failures = 0

    def price(self, model):
        if model not in self.prices:
            raise LLMError(f"no price known for model '{model}': refusing to run an unpriced model")
        return self.prices[model]

    def check(self, model):
        self.price(model)
        if self.spent >= self.budget:
            raise BudgetExceeded(f"spent ${self.spent:.4f} of the ${self.budget:.2f} budget")

    def record(self, model, usage, latency_s, tag=None):
        p_in, p_out = self.price(model)
        cost = (usage.prompt_tokens * p_in + usage.completion_tokens * p_out) / 1e6
        with self._lock:
            self.spent += cost
            self.calls += 1
        if self.log_path:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.log_path, "a") as f:
                    f.write(json.dumps(dict(ts=time.strftime("%Y-%m-%dT%H:%M:%S"), tag=tag, model=model,
                                            prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens,
                                            cost_usd=cost, latency_s=round(latency_s, 3))) + "\n")
            except OSError:
                # the model call is already paid for: losing the answer over a log line would be worse than losing the line
                self.log_failures += 1
        return cost


class TogetherClient:
    def __init__(self, api_key, tracker, base_url=BASE_URL, transport=None, sleep=time.sleep, max_retries=4, timeout=90):
        self._key, self.tracker, self._sleep, self._retries = api_key, tracker, sleep, max_retries
        self._http = httpx.Client(base_url=base_url, transport=transport, timeout=timeout)

    def _post(self, path, body):
        """POST with the retry/backoff rules; returns the decoded JSON of a 200 reply."""
        for attempt in range(self._retries + 1):
            try:
                resp = self._http.post(path, json=body, headers={"Authorization": f"Bearer {self._key}"})
            except httpx.TransportError as e:
                if attempt == self._retries:
                    raise LLMError(f"network error after {attempt + 1} attempts: {type(e).__name__}") from None
                self._sleep(min(2 ** attempt, 30))
                continue
            if resp.status_code in RETRYABLE and attempt < self._retries:
                wait = resp.headers.get("retry-after")
                self._sleep(float(wait) if wait and wait.replace(".", "", 1).isdigit() else min(2 ** attempt, 30))
                continue
            if resp.status_code != 200:   # the message never includes the key: only status and the API's own error text
                detail = ""
                try:
                    detail = resp.json().get("error", {}).get("message", "")
                except ValueError:
                    pass
                raise LLMError(f"Together API returned {resp.status_code}: {detail[:200]}")
            return resp.json()
        raise LLMError("unreachable")

    def chat(self, model, messages, response_format=None, max_tokens=800, temperature=0, tag=None, tools=None):
        self.tracker.check(model)
        body = dict(model=model, messages=messages, max_tokens=max_tokens, temperature=temperature)
        if response_format:
            body["response_format"] = response_format
        if tools:
            body["tools"] = tools
        started = time.monotonic()
        data = self._post("/chat/completions", body)
        latency = time.monotonic() - started
        u = data.get("usage") or {}
        usage = Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
        cost = self.tracker.record(model, usage, latency, tag)
        message = data["choices"][0]["message"]
        calls = []
        for tc in message.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except ValueError:
                args = None                       # the agent reports this back to the model instead of crashing
            calls.append(dict(id=tc["id"], name=tc["function"]["name"], arguments=args))
        return LLMResult(message.get("content") or "", usage, latency, model, cost, calls, message)
