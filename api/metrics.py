"""Prometheus metrics for the API. A fresh registry per app keeps tests isolated; labels are chosen so that the number of
time series stays bounded no matter what visitors request (route templates, not raw paths)."""
import threading

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, start_http_server

_started = threading.Lock()
_server_port = None


class Metrics:
    def __init__(self, registry=None):
        self.registry = registry or CollectorRegistry()
        r = self.registry
        self.requests = Counter("skillpulse_http_requests", "HTTP requests", ["method", "route", "status"], registry=r)
        self.duration = Histogram("skillpulse_http_request_duration_seconds", "HTTP request duration", ["route"], registry=r,
                                  buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60))
        self.in_flight = Gauge("skillpulse_http_requests_in_flight", "Requests being handled right now", registry=r)
        self.rate_limited = Counter("skillpulse_rate_limited", "Requests rejected by a rate limit", ["scope"], registry=r)
        self.ask = Counter("skillpulse_ask", "Chat questions by outcome", ["outcome"], registry=r)
        self.llm_cost = Counter("skillpulse_llm_cost_usd", "Model spending on chat answers, in dollars", registry=r)
        self.ask_latency = Histogram("skillpulse_ask_latency_seconds", "Time to answer a chat question", registry=r,
                                     buckets=(0.5, 1, 2, 3, 5, 8, 13, 20, 30, 60))
        self.tool_calls = Counter("skillpulse_agent_tool_calls", "Tool lookups made by the agent", ["tool"], registry=r)
        self.search_unavailable = Counter("skillpulse_search_unavailable", "Requests that failed because search was down", registry=r)
        self.cache = Counter("skillpulse_cache_requests", "Repository cache lookups", ["result"], registry=r)

    def record_result(self, result):          # AgentResult -> metrics
        self.ask.labels(outcome="ok").inc()
        self.llm_cost.inc(result.cost_usd)
        self.ask_latency.observe(result.latency_s)
        for t in result.trace:
            self.tool_calls.labels(tool=t["tool"]).inc()


def serve_metrics(port, registry):
    """Expose /metrics on its own port, which the Kubernetes Service and the Ingress do not publish: only the monitoring
    stack inside the cluster can read it. Starts once per process."""
    global _server_port
    with _started:
        if _server_port is None:
            start_http_server(port, registry=registry)
            _server_port = port
