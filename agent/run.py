"""Ask the agent a question: python -m agent.run "What skills do data engineers need?" [--model ID] [--budget USD]

Starts the MCP server as a subprocess and talks to it over stdio, so this exercises the real protocol path.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters

from agent.graph import MCPTools, run_agent
from eval.run_eval import PRICES_PATH, _env, load_prices
from extraction.llm_client import CostTracker, TogetherClient

DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1214"
# dollars per million (input, output) tokens: built in, so a container without the git-ignored data/ folder can still
# enforce the spending cap. A price file (from `python -m extraction.list_models`) adds other models.
DEFAULT_PRICES = {DEFAULT_MODEL: (0.24, 0.96)}


def load_agent_prices(path=PRICES_PATH):
    prices = dict(DEFAULT_PRICES)
    if Path(path).exists():
        prices.update(load_prices(json.loads(Path(path).read_text())))
    return prices


def make_llm(model, budget, tag="agent"):
    env = _env()
    tracker = CostTracker(load_agent_prices(), budget, log_path=os.getenv("LLM_CALL_LOG", "data/eval/runs/llm_calls.jsonl"))
    client = TogetherClient(env["TOGETHER_API_KEY"], tracker)
    return (lambda messages, tools: client.chat(model, messages, tools=tools, max_tokens=2000, tag=tag)), tracker


def server_params():
    env = {**os.environ, **_env()}
    return StdioServerParameters(command=sys.executable, args=["-m", "agent.mcp_server"], env=env, cwd=str(Path.cwd()))


async def ask(question, model=DEFAULT_MODEL, budget=0.30, llm=None):
    llm = llm or make_llm(model, budget)[0]
    async with Client(server_params()) as client:
        return await run_agent(question, llm, MCPTools(client))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("question")
    ap.add_argument("--model", default=os.getenv("AGENT_MODEL", DEFAULT_MODEL))
    ap.add_argument("--budget", type=float, default=0.30)
    args = ap.parse_args(argv)
    result = asyncio.run(ask(args.question, args.model, args.budget))
    for t in result.trace:
        print(f"  tool: {t['tool']}({json.dumps(t['arguments'])})")
    print(f"\n{result.answer}\n")
    print(f"[{result.steps} model calls, {len(result.trace)} tool calls, {result.prompt_tokens}+{result.completion_tokens} tokens, "
          f"${result.cost_usd:.4f}, {result.latency_s:.1f}s]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
