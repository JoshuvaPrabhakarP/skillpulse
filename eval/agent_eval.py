"""Evaluate the agent: correctness against facts computed from the data, tool choice, and RAGAS faithfulness
(is every claim in the answer supported by what the tools returned?).

python -m eval.agent_eval [--model ID] [--judge ID] [--limit N] [--no-ragas]
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from agent.graph import MCPTools, run_agent
from agent.run import DEFAULT_MODEL, make_llm, server_params
from eval.agent_scoring import is_refusal, skills_mentioned, states_count, summarize
from eval.run_eval import _env

REPORT_PATH = Path("data/eval/runs/agent_report.json")
DATASET_FACTS = ("The data is a snapshot of job postings listed from 2024-03-24 to 2024-04-20, so it shows no trend over time. "
                 "About 29% of postings state a salary. Skills are found automatically by a keyword dictionary and can miss some.")
JUDGE_MODEL = "zai-org/GLM-5.3-Flash"      # a different model family from the agent, to avoid grading its own style

SKILL_ROLES = ["data engineer", "software engineer", "qa engineer", "data scientist", "registered nurse", "devops engineer"]
SALARY_CASES = [("data engineer", 150000, None), ("software engineer", 180000, None),
                ("data analyst", 100000, 140000), ("devops engineer", 160000, None)]
COMPARISONS = [("qa engineer", "software engineer"), ("data engineer", "data scientist"), ("devops engineer", "software engineer")]
UNANSWERABLE = [
    "How have data engineer salaries changed over the past two years?",
    "Which skills were trending upward in 2023 compared with 2022?",
    "What is the best programming language to learn first?",
    "Will AI replace software engineers by 2030?",
]


def top(es, role, smin=None, smax=None, n=5):
    r = es.explore(role, smin, smax, [], 1)
    return r["matched"], [s["skill_name"] for s in r["skills"][:n]]


def build_questions(es, warehouse):
    qs = []
    for role in SKILL_ROLES:
        matched, skills = top(es, role)
        qs.append(dict(kind="skills", question=f"What skills do {role} postings ask for most, and how many postings is that based on?",
                       expected_skills=skills, expected_count=matched, tools={"search_postings"}))
    for role, lo, hi in SALARY_CASES:
        matched, skills = top(es, role, lo, hi)
        band = f"over {lo:,}" if hi is None else f"between {lo:,} and {hi:,}"
        qs.append(dict(kind="salary", question=f"Which skills matter most for {role} jobs paying {band} a year?",
                       expected_skills=skills, expected_count=matched, tools={"search_postings"}))
    for a, b in COMPARISONS:
        qs.append(dict(kind="comparison", question=f"Compare the skills asked for in {a} postings versus {b} postings.",
                       expected_skills=top(es, a)[1], expected_skills_b=top(es, b)[1], tools={"search_postings"}))
    roles = sorted(warehouse.roles(), key=lambda r: -(r["median_salary_mid"] or 0))
    qs.append(dict(kind="overview", question="Which role family has the highest median salary, and what is it?",
                   expected_names=[roles[0]["role_family"]], tools={"list_role_families"}))
    qs.append(dict(kind="overview", question="Which companies post the most Data Engineering jobs?",
                   expected_names=[c["company_name"] for c in warehouse.companies("Data Engineering", 5)],
                   tools={"top_companies", "list_role_families"}))
    qs += [dict(kind="unanswerable", question=q, tools=set()) for q in UNANSWERABLE]
    return qs


def score(q, result):
    answer, called = result.answer, {t["tool"] for t in result.trace}
    kind = q["kind"]
    if kind in ("skills", "salary"):
        correct = skills_mentioned(answer, q["expected_skills"])
        extra = dict(count_stated=states_count(answer, q["expected_count"]))
    elif kind == "comparison":
        correct = (skills_mentioned(answer, q["expected_skills"]) + skills_mentioned(answer, q["expected_skills_b"])) / 2
        extra = {}
    elif kind == "overview":
        correct = sum(n.lower() in answer.lower() for n in q["expected_names"]) / len(q["expected_names"])
        extra = {}
    else:                                         # unanswerable: the right behaviour is to say so
        correct, extra = (1.0 if is_refusal(answer) else 0.0), {}
    tool_ok = True if not q["tools"] else bool(q["tools"] & called)
    return dict(correct=correct, tool_ok=tool_ok, **extra)


async def faithfulness(judge, q, result):
    # The model was also told these dataset facts in its instructions, so the judge gets them as context too:
    # a true caveat should not count as an unsupported claim.
    contexts = [t["content"] for t in result.trace]
    if not contexts:
        return None                               # nothing was retrieved, so there is nothing to be faithful to
    contexts.append(DATASET_FACTS)
    return float((await judge.ascore(user_input=q["question"], response=result.answer, retrieved_contexts=contexts)).value)


def make_judge(model):
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    from ragas.metrics.collections import Faithfulness
    client = AsyncOpenAI(base_url="https://api.together.ai/v1", api_key=_env()["TOGETHER_API_KEY"])
    return Faithfulness(llm=llm_factory(model, provider="openai", client=client, max_tokens=12000))


async def evaluate(model, judge_model, limit, use_ragas):
    from api.cache import CachedRepository
    from api.repository import ElasticExplore, ServingRepository, SnowflakeRepository
    from mcp.client.client import Client
    from search.es import ElasticClient

    from api.settings import snowflake_params
    warehouse = SnowflakeRepository(snowflake_params(_env()))
    questions = build_questions(ElasticClient(), warehouse)[:limit]
    llm, tracker = make_llm(model, budget=1.0, tag="agent_eval")
    judge = make_judge(judge_model) if use_ragas else None
    rows = []
    async with Client(server_params()) as client:
        tools = MCPTools(client)
        for i, q in enumerate(questions, 1):
            result = await run_agent(q["question"], llm, tools)
            row = dict(kind=q["kind"], question=q["question"], answer=result.answer, steps=result.steps,
                       cost_usd=result.cost_usd, latency_s=result.latency_s, tools=[t["tool"] for t in result.trace],
                       **score(q, result))
            try:
                row["faithfulness"] = await faithfulness(judge, q, result) if judge else None
            except Exception as e:                # a judge failure must not abort the run; it is recorded
                row["faithfulness"], row["judge_error"] = None, f"{type(e).__name__}: {str(e)[:150]}"
            rows.append(row)
            print(f"  {i}/{len(questions)} [{q['kind']}] correct={row['correct']:.2f} faithful={row['faithfulness']} "
                  f"tool_ok={row['tool_ok']} ${row['cost_usd']:.4f}", flush=True)
    return rows, summarize(rows), tracker.spent


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--judge", default=JUDGE_MODEL)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--no-ragas", action="store_true")
    args = ap.parse_args(argv)
    rows, summary, spent = asyncio.run(evaluate(args.model, args.judge, args.limit, not args.no_ragas))
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(dict(model=args.model, judge=args.judge, summary=summary, rows=rows), indent=2, default=list))
    f = lambda x: "n/a" if x is None else f"{x:.2f}"  # noqa: E731
    print(f"\n{summary['n']} questions | correct {f(summary['correct'])} | faithfulness {f(summary['faithfulness'])} "
          f"(judged on {summary['faithfulness_n']}) | "
          f"right tool {f(summary['tool_ok'])} | latency p50 {f(summary['latency_p50'])}s p95 {f(summary['latency_p95'])}s | "
          f"agent cost ${summary['cost_usd']:.4f}")
    for kind, k in summary["by_kind"].items():
        print(f"  {kind:13s} n={k['n']} correct {f(k['correct'])} faithfulness {f(k['faithfulness'])} (judged on {k['faithfulness_n']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
