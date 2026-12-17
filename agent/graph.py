"""The SkillPulse agent: a LangGraph loop in which the model decides which MCP tools to call, reads their results,
and answers. Every number in an answer is supposed to come from a tool result, and the loop is bounded.

   model --(wants tools, rounds left)--> tools --> model
   model --(no tools)--> END           model --(wants tools, no rounds left)--> finalize --> END
"""
import asyncio
import json
from dataclasses import dataclass, field
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from opentelemetry import trace

SYSTEM_PROMPT = """You are SkillPulse, an analyst who answers questions about a dataset of job postings using tools.

Rules:
- Get facts from the tools; never invent numbers, counts, salaries, companies or skills. Every figure in your answer must come
  from a tool result. If the tools return nothing useful, say so plainly.
- Use search_postings for questions about a role, a salary range or particular skills (its top_skills show what those postings
  ask for most), list_role_families for an overview of the market, top_companies for who is hiring, and semantic_search
  (when available) for loosely described jobs.
- Only compare two groups (for example "more often than in the general market") if you retrieved the numbers for both; never
  compare against something you did not retrieve. If a comparison would help, make the extra tool call first.
- Say how many postings an answer is based on, for example "Python appears in 62% of the 136 matching postings".
- State the data limits when they matter: the postings were listed 2024-03-24 to 2024-04-20 (a four-week snapshot, so no trends
  over time); only about 29% of postings state a salary, so salary answers describe a minority; skills are found automatically
  and can miss some.
- Be concise: lead with the answer, then the numbers behind it."""

FINALIZE_NUDGE = "You have used all the tool calls you are allowed. Answer now from what the tools already returned, and say what is missing."


@dataclass
class AgentResult:
    answer: str
    trace: list = field(default_factory=list)
    steps: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0


class MCPTools:
    """The agent's view of an MCP server: OpenAI-style tool specs, and calls that always return JSON text."""

    def __init__(self, client):
        self.client = client

    async def specs(self):
        listing = await self.client.list_tools()
        return [{"type": "function", "function": {
            "name": t.name, "description": t.description or "",
            "parameters": getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {"type": "object"}}}
            for t in listing.tools]

    async def call(self, name, arguments):
        try:
            result = await self.client.call_tool(name, arguments)
        except Exception as e:                       # protocol or validation failure: the model should see it, not crash the run
            return json.dumps({"error": f"{type(e).__name__}: {str(e)[:300]}"})
        text = result.content[0].text if result.content else ""
        if getattr(result, "is_error", False) or getattr(result, "isError", False):
            return json.dumps({"error": text[:300]})
        data = result.structured_content
        return json.dumps(data["result"] if data and list(data) == ["result"] else data) if data is not None else text


class State(TypedDict):
    messages: list
    calls: list
    rounds: int
    steps: int
    trace: list
    usage: dict
    answer: str


def _is_error(content):
    try:
        data = json.loads(content)
    except ValueError:
        return False
    return isinstance(data, dict) and "error" in data


def _truncate(text, limit):
    return text if len(text) <= limit else text[:limit] + f"\n...[truncated, {len(text) - limit} characters omitted]"


async def run_agent(question, llm, tools, max_steps=6, max_tool_chars=6000, tracer=None):
    """llm(messages, tools_or_None) -> LLMResult (sync); tools: MCPTools-like (async specs/call).
    max_steps is the number of tool rounds allowed before the model is made to answer."""
    tracer = tracer or trace.get_tracer("skillpulse.agent")
    specs = await tools.specs()

    def note_llm(span, res):
        span.set_attributes({"llm.model": res.model, "llm.prompt_tokens": res.usage.prompt_tokens,
                             "llm.completion_tokens": res.usage.completion_tokens, "llm.cost_usd": res.cost_usd,
                             "llm.latency_s": round(res.latency_s, 3), "llm.tool_calls": len(res.tool_calls or [])})

    def tally(state, res):
        u = state["usage"]
        return dict(prompt=u["prompt"] + res.usage.prompt_tokens, completion=u["completion"] + res.usage.completion_tokens,
                    cost=u["cost"] + res.cost_usd, latency=u["latency"] + res.latency_s)

    async def model(state):
        with tracer.start_as_current_span("llm.chat") as span:
            res = await asyncio.to_thread(llm, state["messages"], specs)
            note_llm(span, res)
        message = res.message or {"role": "assistant", "content": res.text}
        return dict(messages=state["messages"] + [message], calls=res.tool_calls or [], steps=state["steps"] + 1,
                    usage=tally(state, res), answer=res.text)

    async def run_tools(state):
        out, trace = list(state["messages"]), list(state["trace"])
        for call in state["calls"]:
            if call["arguments"] is None:
                content = json.dumps({"error": "the tool arguments were not valid JSON; call the tool again with a valid JSON object"})
            else:
                with tracer.start_as_current_span(f"tool.{call['name']}") as span:
                    # which arguments were used, never their values: those come from visitors' questions
                    span.set_attribute("tool.arguments", ",".join(sorted(call["arguments"])))
                    content = await tools.call(call["name"], call["arguments"])
                    span.set_attribute("tool.result_chars", len(content))
                    span.set_attribute("tool.error", _is_error(content))
            seen = _truncate(content, max_tool_chars)
            # `content` is exactly what the model read: evaluations judge the answer against it
            trace.append(dict(tool=call["name"], arguments=call["arguments"], result=_truncate(content, 400), content=seen))
            out.append({"role": "tool", "tool_call_id": call["id"], "content": seen})
        return dict(messages=out, trace=trace, rounds=state["rounds"] + 1, calls=[])

    async def finalize(state):
        messages = state["messages"] + [{"role": "user", "content": FINALIZE_NUDGE}]
        with tracer.start_as_current_span("llm.chat") as span:
            res = await asyncio.to_thread(llm, messages, None)
            note_llm(span, res)
        return dict(messages=messages + [res.message or {"role": "assistant", "content": res.text}],
                    steps=state["steps"] + 1, usage=tally(state, res), answer=res.text, calls=[])

    def route(state):
        if not state["calls"]:
            return END
        return "tools" if state["rounds"] < max_steps else "finalize"

    graph = StateGraph(State)
    graph.add_node("model", model)
    graph.add_node("tools", run_tools)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route, {"tools": "tools", "finalize": "finalize", END: END})
    graph.add_edge("tools", "model")
    graph.add_edge("finalize", END)

    with tracer.start_as_current_span("agent.ask") as root:      # no question text on the span: it is the visitor's
        final = await graph.compile().ainvoke(State(
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}],
            calls=[], rounds=0, steps=0, trace=[], usage=dict(prompt=0, completion=0, cost=0.0, latency=0.0), answer=""))
        u = final["usage"]
        root.set_attributes({"agent.steps": final["steps"], "agent.tool_calls": len(final["trace"]), "agent.cost_usd": u["cost"],
                             "agent.prompt_tokens": u["prompt"], "agent.completion_tokens": u["completion"]})
    return AgentResult(final["answer"], final["trace"], final["steps"], u["prompt"], u["completion"], u["cost"], u["latency"])
