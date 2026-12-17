import asyncio
import json

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent.graph import run_agent
from tests.test_agent import FakeTools, ScriptedLLM, reply


def tracer():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider.get_tracer("test"), exporter


def run(llm, tools, t):
    return asyncio.run(run_agent("What do data engineers need?", llm, tools, tracer=t))


def test_a_question_becomes_one_trace_with_a_span_per_model_call_and_per_tool_lookup():
    t, exporter = tracer()
    call = dict(id="c1", name="search_postings", arguments=dict(role="data engineer"))
    run(ScriptedLLM(reply(calls=[call], cost=0.002), reply("done", cost=0.003)), FakeTools({"search_postings": json.dumps(dict(matched=5))}), t)
    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert sorted(s.name for s in exporter.get_finished_spans()) == ["agent.ask", "llm.chat", "llm.chat", "tool.search_postings"]
    root = spans["agent.ask"]
    assert all(s.parent is not None and s.parent.span_id == root.context.span_id
               for s in exporter.get_finished_spans() if s.name != "agent.ask")           # one tree: the root owns everything else
    assert len({s.context.trace_id for s in exporter.get_finished_spans()}) == 1


def test_spans_carry_cost_tokens_and_tool_details_but_never_the_question_text():
    t, exporter = tracer()
    call = dict(id="c1", name="search_postings", arguments=dict(role="data engineer"))
    run(ScriptedLLM(reply(calls=[call], cost=0.002), reply("done", cost=0.003)), FakeTools({"search_postings": "{}"}), t)
    by = {}
    for s in exporter.get_finished_spans():
        by.setdefault(s.name, []).append(s)
    llm = by["llm.chat"][0].attributes
    assert llm["llm.prompt_tokens"] == 1000 and llm["llm.completion_tokens"] == 50 and llm["llm.cost_usd"] == 0.002
    assert by["tool.search_postings"][0].attributes["tool.arguments"] == "role"            # which arguments, not their values
    root = by["agent.ask"][0].attributes
    assert root["agent.steps"] == 2 and root["agent.tool_calls"] == 1 and abs(root["agent.cost_usd"] - 0.005) < 1e-9
    everything = json.dumps([dict(s.attributes) for s in exporter.get_finished_spans()])
    assert "data engineers need" not in everything and "data engineer" not in everything


def test_a_failing_tool_marks_its_span_as_an_error_but_the_agent_still_answers():
    t, exporter = tracer()
    call = dict(id="c1", name="search_postings", arguments=dict(role="x"))

    class Boom(FakeTools):
        async def call(self, name, arguments):
            return json.dumps({"error": "RuntimeError: es down"})
    out = run(ScriptedLLM(reply(calls=[call]), reply("sorry")), Boom(), t)
    tool = next(s for s in exporter.get_finished_spans() if s.name == "tool.search_postings")
    assert tool.attributes["tool.error"] is True and out.answer == "sorry"


def test_tracing_is_off_unless_an_endpoint_is_configured(monkeypatch):
    from api.tracing import setup_tracing
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert setup_tracing(app=None) is None
