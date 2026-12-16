import asyncio
import json

from agent.graph import MCPTools, run_agent
from agent.mcp_server import build_server
from extraction.llm_client import LLMResult, Usage
from tests.test_mcp_server import FakeRepo


def reply(text="", calls=None, cost=0.001):
    calls = calls or []
    message = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = [dict(id=c["id"], type="function",
                                      function=dict(name=c["name"], arguments=json.dumps(c["arguments"]))) for c in calls]
    return LLMResult(text, Usage(1000, 50), 0.4, "m", cost, calls, message)


class ScriptedLLM:
    """Returns the next scripted reply and remembers what it was asked."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, messages, tools):
        self.seen.append(dict(messages=[dict(m) for m in messages], tools=tools))
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class FakeTools:
    def __init__(self, results=None):
        self.results, self.called = results or {}, []

    async def specs(self):
        return [{"type": "function", "function": {"name": "search_postings", "description": "d", "parameters": {"type": "object"}}}]

    async def call(self, name, arguments):
        self.called.append((name, arguments))
        out = self.results.get(name)
        return out if out is not None else json.dumps({"error": f"unknown tool {name}"})


def run(llm, tools, **kw):
    return asyncio.run(run_agent("What do data engineers need?", llm, tools, **kw))


def test_a_question_that_needs_data_calls_the_tool_then_answers_from_its_result():
    call = dict(id="c1", name="search_postings", arguments=dict(role="data engineer"))
    llm = ScriptedLLM(reply(calls=[call]), reply("Python and SQL lead (62%)."))
    tools = FakeTools({"search_postings": json.dumps(dict(matched=212, top_skills=[dict(skill="Python", pct=0.62)]))})
    out = run(llm, tools)
    assert out.answer == "Python and SQL lead (62%)." and out.steps == 2
    assert tools.called == [("search_postings", dict(role="data engineer"))]
    assert out.trace[0]["tool"] == "search_postings" and out.trace[0]["arguments"] == dict(role="data engineer")
    assert "212" in out.trace[0]["content"]                            # the full text the model saw, for judging faithfulness
    second = llm.seen[1]["messages"]                                   # the model saw its own tool call and the result
    assert second[-1]["role"] == "tool" and second[-1]["tool_call_id"] == "c1" and "212" in second[-1]["content"]
    assert second[-2]["tool_calls"][0]["id"] == "c1"


def test_the_system_prompt_forbids_invented_numbers_and_states_the_data_limits():
    llm = ScriptedLLM(reply("ok"))
    run(llm, FakeTools())
    system = llm.seen[0]["messages"][0]
    assert system["role"] == "system" and "never invent" in system["content"].lower() and "2024-03-24" in system["content"]
    assert llm.seen[0]["messages"][1] == {"role": "user", "content": "What do data engineers need?"}


def test_the_prompt_forbids_comparisons_with_data_the_agent_did_not_retrieve():
    llm = ScriptedLLM(reply("ok"))
    run(llm, FakeTools())
    system = llm.seen[0]["messages"][0]["content"].lower()
    assert "compare" in system and "did not retrieve" in system        # found live: "more than the general market" with no baseline fetched


def test_a_question_that_needs_no_data_is_answered_directly():
    out = run(ScriptedLLM(reply("Hello! Ask me about job postings.")), FakeTools())
    assert out.answer.startswith("Hello") and out.steps == 1 and out.trace == []


def test_tool_errors_and_bad_arguments_are_reported_back_to_the_model_not_raised():
    bad = dict(id="c1", name="search_postings", arguments=None)             # the model sent unparseable arguments
    unknown = dict(id="c2", name="drop_database", arguments={})
    llm = ScriptedLLM(reply(calls=[bad, unknown]), reply("Sorry, I could not run that."))
    out = run(llm, FakeTools())
    contents = [m["content"] for m in llm.seen[1]["messages"] if m["role"] == "tool"]
    assert len(contents) == 2 and "not valid JSON" in contents[0] and "unknown tool" in contents[1]
    assert out.answer.startswith("Sorry")


def test_the_step_limit_stops_a_model_that_keeps_calling_tools_and_forces_an_answer():
    call = dict(id="c", name="search_postings", arguments={})
    llm = ScriptedLLM(reply(calls=[call]), reply(calls=[call]), reply(calls=[call]), reply("Best answer from what I found."))
    tools = FakeTools({"search_postings": "{}"})
    out = run(llm, tools, max_steps=2)
    assert len(tools.called) == 2 and out.answer == "Best answer from what I found."
    assert llm.seen[-1]["tools"] is None                                     # the last call was made without tools


def test_usage_cost_and_latency_add_up_over_all_model_calls():
    call = dict(id="c1", name="search_postings", arguments={})
    out = run(ScriptedLLM(reply(calls=[call], cost=0.002), reply("done", cost=0.003)), FakeTools({"search_postings": "{}"}))
    assert out.cost_usd == 0.005 and out.prompt_tokens == 2000 and out.completion_tokens == 100
    assert abs(out.latency_s - 0.8) < 1e-9


def test_a_huge_tool_result_is_truncated_before_it_reaches_the_model():
    call = dict(id="c1", name="search_postings", arguments={})
    llm = ScriptedLLM(reply(calls=[call]), reply("ok"))
    run(llm, FakeTools({"search_postings": "x" * 50000}), max_tool_chars=1000)
    tool_msg = llm.seen[1]["messages"][-1]["content"]
    assert len(tool_msg) < 1200 and "truncated" in tool_msg


# --- the real MCP bridge, in-process -----------------------------------------------------------

def mcp_call(name, args):
    from mcp.client.client import Client

    async def go():
        async with Client(build_server(FakeRepo())) as client:
            tools = MCPTools(client)
            return await tools.specs(), await tools.call(name, args)
    return asyncio.run(go())


def test_mcp_tools_become_openai_style_specs_and_results_come_back_as_json_text():
    specs, text = mcp_call("search_postings", dict(role="data engineer", limit=2))
    names = {s["function"]["name"] for s in specs}
    assert {"search_postings", "list_role_families", "top_companies"} <= names
    spec = next(s for s in specs if s["function"]["name"] == "search_postings")["function"]
    assert spec["description"] and "role" in spec["parameters"]["properties"]
    assert json.loads(text)["matched"] == 212
    _, roles = mcp_call("list_role_families", {})
    assert json.loads(roles)[0]["role_family"] == "Data Engineering"


def test_a_failing_mcp_tool_call_is_returned_as_an_error_object():
    _, text = mcp_call("search_postings", dict(limit="not a number"))
    assert "error" in json.loads(text)
