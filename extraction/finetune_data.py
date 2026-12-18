"""Build the training set for fine-tuning a small extractor: sample new postings, label them with a model, write chat JSONL.

python -m extraction.finetune_data sample            # new postings from the local index -> data/finetune/postings.jsonl
python -m extraction.finetune_data label --model ID  # label them (resumable, parallel, spending cap)
python -m extraction.finetune_data build             # data/finetune/train.jsonl and valid.jsonl

Training postings never include the 200 evaluation postings, reposts, or any posting whose text matches an evaluation
posting (a copy under a new id would leak the test answers into training).
"""
import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from eval.run_eval import PRICES_PATH, _env, load_jsonl, load_prices
from eval.sampling import SAMPLE_PATH, TECH
from extraction.extractor import SYSTEM_PROMPT, LLMExtractor
from extraction.llm_client import BudgetExceeded, CostTracker, TogetherClient
from extraction.schema import JSON_SCHEMA_FORMAT, ROLE_FAMILIES, Extraction

DIR = Path("data/finetune")
POSTINGS, LABELED, TRAIN, VALID = (DIR / n for n in ("postings.jsonl", "labeled.jsonl", "train.jsonl", "valid.jsonl"))
MIN_CHARS, MAX_CHARS = 600, 8000   # the same window the evaluation sample used
SEED = 20261217
# 1,600 tech + 700 non-tech + 700 other: tech is the product's focus, but the model must also handle the rest
QUOTAS = {**{f: 200 for f in TECH}, **{f: 100 for f in ROLE_FAMILIES if f not in TECH and f != "Other"}, "Other": 700}


def description_hash(text):
    """Same hash for the same text however it is cased or spaced."""
    return hashlib.sha256(re.sub(r"\s+", " ", text).strip().lower().encode()).hexdigest()


def _rank(seed, family, job_id):
    return hashlib.sha256(f"{seed}:{family}:{job_id}".encode()).hexdigest()


def select_training(docs, quotas, seed, exclude_ids=(), exclude_hashes=()):
    """Up to `quotas[family]` eligible postings per family, chosen by a seeded hash (independent of input order)."""
    exclude_ids, seen = set(exclude_ids), set(exclude_hashes)
    by_family = {}
    for d in docs:
        text = d.get("description") or ""
        if (d["role_family"] in quotas and not d.get("is_repost") and MIN_CHARS <= len(text) <= MAX_CHARS
                and int(d["job_id"]) not in exclude_ids):
            by_family.setdefault(d["role_family"], []).append(d)
    chosen = []
    for family in sorted(by_family):
        taken = 0
        for d in sorted(by_family[family], key=lambda d: _rank(seed, family, d["job_id"])):
            h = description_hash(d["description"])
            if taken >= quotas[family]:
                break
            if h not in seen:
                seen.add(h)
                chosen.append(d)
                taken += 1
    return chosen


def training_example(posting, extraction):
    """One chat example: exactly the messages the extractor sends at inference, plus the answer."""
    user = LLMExtractor(None, None)._user_message(posting)
    answer = json.dumps(dict(skills=extraction.skills, role_family=extraction.role_family, salary=extraction.salary),
                        ensure_ascii=False)
    return {"messages": [{"role": "system", "content": SYSTEM_PROMPT}, user, {"role": "assistant", "content": answer}]}


def split_train_valid(rows, valid_share, seed):
    if not 0 < valid_share < 1:
        raise ValueError("valid_share must be between 0 and 1")
    rows = sorted(rows, key=lambda r: _rank(seed, "split", r["job_id"]))
    n_valid = round(len(rows) * valid_share)
    return rows[n_valid:], rows[:n_valid]


def _write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def cmd_sample(args):
    from search.es import ElasticClient
    held = load_jsonl(SAMPLE_PATH)
    exclude_ids = {int(i["job_id"]) for i in held}
    exclude_hashes = {description_hash(i["description"]) for i in held}
    docs = (d for page in ElasticClient().scan() for d in page)
    chosen = select_training(docs, QUOTAS, SEED, exclude_ids, exclude_hashes)
    _write_jsonl(POSTINGS, [dict(job_id=int(d["job_id"]), title=d["title"], description=d["description"],
                                 role_family=d["role_family"]) for d in chosen])
    got = Counter(d["role_family"] for d in chosen)
    print(f"{len(chosen)} postings written to {POSTINGS}")
    for family, quota in QUOTAS.items():
        flag = "" if got[family] == quota else f"   (short of {quota}: that is all the eligible postings)"
        print(f"  {family:28} {got[family]:4}{flag}")
    return 0


def cmd_label(args):
    env = _env()
    if not env.get("TOGETHER_API_KEY"):
        print("TOGETHER_API_KEY is not set (put it in .env)", file=sys.stderr)
        return 1
    prices = load_prices(json.loads(PRICES_PATH.read_text()))
    tracker = CostTracker(prices, args.budget, log_path="data/eval/runs/llm_calls.jsonl")
    extractor = LLMExtractor(TogetherClient(env["TOGETHER_API_KEY"], tracker, timeout=300), args.model,
                             response_format=JSON_SCHEMA_FORMAT, max_tokens=args.max_tokens, tag="finetune_labels")
    done = {r["job_id"] for r in load_jsonl(LABELED)} if LABELED.exists() else set()
    todo = [p for p in load_jsonl(POSTINGS) if p["job_id"] not in done][: args.limit]
    ok = failed = 0
    LABELED.parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool, open(LABELED, "a", encoding="utf-8") as out:
        futures = [pool.submit(extractor.extract, p) for p in todo]
        try:
            for n, (p, fut) in enumerate(zip(todo, futures), 1):
                r = fut.result()
                pred = None
                if r.ok:
                    e = r.extraction
                    pred = dict(skills=e.skills, role_family=e.role_family, salary=e.salary)
                out.write(json.dumps(dict(job_id=p["job_id"], ok=r.ok, error=r.error, cost_usd=r.cost_usd, pred=pred)) + "\n")
                out.flush()
                os.fsync(out.fileno())
                ok += r.ok
                failed += not r.ok
                if n % 100 == 0:
                    print(f"  {n}/{len(todo)}  ok {ok}  failed {failed}  ${tracker.spent:.3f}", flush=True)
        except BudgetExceeded as e:
            for f in futures:
                f.cancel()
            print(f"stopped by the spending cap: {e}. Labels so far are kept; rerun to continue.", file=sys.stderr)
            return 1
    print(f"{ok} labeled, {failed} failed; spent ${tracker.spent:.3f}")
    return 0


def cmd_build(args):
    postings = {p["job_id"]: p for p in load_jsonl(POSTINGS)}
    rows = []
    for r in load_jsonl(LABELED):
        pred = r.get("pred")
        if r["ok"] and pred and pred["role_family"] in ROLE_FAMILIES and r["job_id"] in postings:
            rows.append(dict(job_id=r["job_id"],
                             **training_example(postings[r["job_id"]], Extraction(**pred))))
    train, valid = split_train_valid(rows, args.valid_share, SEED)
    _write_jsonl(TRAIN, [{"messages": r["messages"]} for r in train])
    _write_jsonl(VALID, [{"messages": r["messages"]} for r in valid])
    chars = sum(len(m["content"]) for r in train for m in r["messages"])
    print(f"{len(train)} training and {len(valid)} validation examples; about {chars // 4 / 1e6:.1f}M tokens per epoch")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sample")
    lab = sub.add_parser("label")
    lab.add_argument("--model", required=True)
    lab.add_argument("--limit", type=int)
    lab.add_argument("--budget", type=float, default=6.0)
    lab.add_argument("--workers", type=int, default=8)
    lab.add_argument("--max-tokens", type=int, default=6000)
    bld = sub.add_parser("build")
    bld.add_argument("--valid-share", type=float, default=0.05)
    args = ap.parse_args(argv)
    return {"sample": cmd_sample, "label": cmd_label, "build": cmd_build}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
