"""Retrieval evaluation: for each sampled posting an LLM writes the search a job seeker might type to find it,
then keyword (BM25), vector and hybrid search are scored on whether that posting lands in the top 10.

python -m eval.retrieval_eval generate [--model ID] [--budget USD]
python -m eval.retrieval_eval run

Limit to know when reading the numbers: only the source posting counts as relevant, but a near-identical posting
(same job, another city) may be just as good a result, so the scores are conservative.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from eval.retrieval import evaluate_retrieval
from eval.run_eval import PRICES_PATH, _env, load_jsonl, load_prices
from eval.sampling import SAMPLE_PATH

QUERIES_PATH = Path("data/eval/retrieval_queries.jsonl")
REPORT_PATH = Path("data/eval/runs/retrieval_report.json")
DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1214"
MAX_WORDS, MIN_WORDS = 12, 2
REPLY_TOKENS = 600          # the model reasons before it answers; a small cap leaves the visible reply empty
GIVE_UP_AFTER = 20          # this many rejected attempts with nothing kept means something is wrong: stop spending

SYSTEM = """You write realistic job-board searches. Given one job posting, write the short search a job seeker might type \
to find a job like it: 3 to 8 words, natural, the way people actually search (skills, field, seniority, work style).
Do NOT copy the job title, and do NOT name the company. Reply with only the search text, nothing else."""


def build_query_messages(posting, max_chars=1500):
    body = (posting.get("description") or "")[:max_chars]
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Job title: {posting['title']}\n\nPosting:\n{body}"}]


def clean_query(text):
    text = re.sub(r"^\s*(search\s*)?query\s*:\s*", "", text.strip(), flags=re.I)
    return re.sub(r"\s+", " ", text.strip().strip("\"'`")).strip()


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def valid_query(query, posting):
    words = query.split()
    if not (MIN_WORDS <= len(words) <= MAX_WORDS):
        return False
    q, title, company = _norm(query), _norm(posting.get("title")), _norm(posting.get("company_name"))
    if title and title in q:                       # contains the whole title: a keyword search would trivially win
        return False
    return not (company and company in q)


def generate(model, budget):
    from extraction.llm_client import CostTracker, TogetherClient
    env = _env()
    prices = load_prices(json.loads(PRICES_PATH.read_text()))
    tracker = CostTracker(prices, budget, log_path="data/eval/runs/llm_calls.jsonl")
    client = TogetherClient(env["TOGETHER_API_KEY"], tracker)
    done = {r["job_id"] for r in load_jsonl(QUERIES_PATH)}
    QUERIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    kept = rejected = 0
    for posting in load_jsonl(SAMPLE_PATH):
        if posting["job_id"] in done:
            continue
        for attempt in range(3):                    # a leaky or malformed query gets two more tries
            reply = client.chat(model, build_query_messages(posting), max_tokens=REPLY_TOKENS,
                                temperature=0.4 + 0.2 * attempt, tag="retrieval_queries").text
            q = clean_query(reply)
            if valid_query(q, posting):
                with open(QUERIES_PATH, "a") as f:
                    f.write(json.dumps(dict(job_id=posting["job_id"], query=q), ensure_ascii=False) + "\n")
                kept += 1
                break
            rejected += 1
            if kept == 0 and rejected >= GIVE_UP_AFTER:
                raise RuntimeError(f"first {rejected} attempts were all rejected (spent ${tracker.spent:.4f}); "
                                   f"last reply: {reply[:120]!r}")
    print(f"queries written: {kept} (rejected attempts: {rejected}); spent ${tracker.spent:.4f}")


HOLDOUT_FROM = 100      # the hybrid weight was chosen on queries 1-100, so headline numbers use queries 101-200


def run(k=10):
    from eval.retrieval import family_share, same_title_hit
    from search.es import ElasticClient
    from search.local_embedder import LocalEmbedder
    from search.searcher import Searcher
    from search.vector_store import VectorStore, connect

    queries = load_jsonl(QUERIES_PATH)
    sample = {i["job_id"]: i for i in load_jsonl(SAMPLE_PATH)}
    es = ElasticClient()
    searcher = Searcher(es, VectorStore(connect(_env())), LocalEmbedder())
    modes = {"keyword (BM25)": searcher.bm25, "vector": searcher.vector, "hybrid (0.3 : 1 fusion)": searcher.hybrid}
    report = {}
    for name, fn in modes.items():
        ranked = [(fn(q["query"], k), q["job_id"]) for q in queries]
        held = ranked[HOLDOUT_FROM:]
        soft = [(es.describe(ids), sample[truth]) for ids, truth in held]
        report[name] = dict(
            held_out=evaluate_retrieval(held, k=k), all_queries=evaluate_retrieval(ranked, k=k),
            same_title_in_top_k=sum(same_title_hit(d, s["title"]) for d, s in soft) / len(soft),
            family_share_in_top_k=sum(family_share(d, s["role_family"]) for d, s in soft) / len(soft))
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2))
    n = len(queries) - HOLDOUT_FROM
    print(f"{len(queries)} queries; headline = the {n} held-out ones (the fusion weight was chosen on the first {HOLDOUT_FROM}).")
    print("strict: the posting the query was written from must be in the top 10. soft: any posting with the same title / same role family.\n")
    print(f"{'mode':26s} {'Hit@10':>7s} {'MRR@10':>7s} | {'same title':>10s} {'same family':>11s} | {'Hit@10 (all 200)':>16s}")
    for name, r in report.items():
        h = r["held_out"]
        print(f"{name:26s} {100 * h['hit_at_k']:6.1f}% {h['mrr']:7.3f} | {100 * r['same_title_in_top_k']:9.1f}% "
              f"{100 * r['family_share_in_top_k']:10.1f}% | {100 * r['all_queries']['hit_at_k']:15.1f}%")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--model", default=DEFAULT_MODEL)
    g.add_argument("--budget", type=float, default=0.5)
    sub.add_parser("run")
    args = ap.parse_args(argv)
    if args.cmd == "generate":
        generate(args.model, args.budget)
    else:
        run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
