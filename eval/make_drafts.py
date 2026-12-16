"""Draft every sampled posting with a model, for the human to review in the labeling tool.

python -m eval.make_drafts --model ID [--limit N] [--budget USD]

The draft model must not be one of the models later scored against the labels: its own errors would be baked into the
answer key. Each draft records which model wrote it.
"""
import argparse
import json
import sys
from pathlib import Path

from eval.run_eval import PRICES_PATH, _env, load_jsonl, load_prices
from eval.sampling import SAMPLE_PATH
from extraction.extractor import LLMExtractor
from extraction.llm_client import CostTracker, LLMError, TogetherClient
from extraction.schema import JSON_SCHEMA_FORMAT

DRAFTS_PATH = Path("data/eval/drafts.jsonl")


def draft_record(item, result, model):
    e = result.extraction
    return dict(job_id=item["job_id"], model=model, ok=result.ok, error=result.error,
                skills=e.skills if e else [], role_family=e.role_family if e else None, salary=e.salary if e else None,
                cost_usd=result.cost_usd)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", required=True)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--budget", type=float, default=1.5)
    ap.add_argument("--out", default=str(DRAFTS_PATH))
    args = ap.parse_args(argv)

    prices = load_prices(json.loads(PRICES_PATH.read_text()))
    tracker = CostTracker(prices, args.budget, log_path="data/eval/runs/llm_calls.jsonl")
    client = TogetherClient(_env()["TOGETHER_API_KEY"], tracker)
    out = Path(args.out)
    done = {r["job_id"] for r in load_jsonl(out)}
    fmt = JSON_SCHEMA_FORMAT
    kept = 0
    for item in load_jsonl(SAMPLE_PATH)[: args.limit]:
        if item["job_id"] in done:
            continue
        result = LLMExtractor(client, args.model, response_format=fmt, max_tokens=4000, tag="drafts").extract(item)
        if not result.ok and "400" in (result.error or "") and fmt is not None:
            fmt = {"type": "json_object"}              # this model does not take a JSON schema: fall back once
            result = LLMExtractor(client, args.model, response_format=fmt, max_tokens=4000, tag="drafts").extract(item)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "a") as f:
            f.write(json.dumps(draft_record(item, result, args.model), ensure_ascii=False) + "\n")
        kept += result.ok
        print(f"  {item['job_id']} ok={result.ok} skills={len(result.extraction.skills) if result.extraction else '-'} ${result.cost_usd:.4f} {result.error or ''}"[:140], flush=True)
    print(f"{kept} drafts written to {out}; spent ${tracker.spent:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
