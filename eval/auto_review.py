"""Review every model draft with a stronger model and save the result as the label, instead of reviewing by hand.

python -m eval.auto_review --model ID [--limit N] [--budget USD]

The reviewer gets the posting, the labeling rules and the draft, and returns the corrected skills, role family and salary.
These labels are a strong model's judgment, NOT human ground truth, so results scored against them must be described as
agreement with a reviewer model. Every label records the drafter and the reviewer (`reviewed_by = "model"`), and neither
may be scored (eval.run_eval refuses both). A label that already exists, human or model, is never overwritten.
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from eval.label_app import _same
from eval.labels import LabelStore, validate_label
from eval.make_drafts import DRAFTS_PATH
from eval.run_eval import LABELS_PATH, PRICES_PATH, _env, load_jsonl, load_prices
from eval.sampling import SAMPLE_PATH
from extraction.extractor import SYSTEM_PROMPT, LLMExtractor
from extraction.llm_client import BudgetExceeded, CostTracker, TogetherClient
from extraction.schema import JSON_SCHEMA_FORMAT

REVIEW_INSTRUCTIONS = """You are now REVIEWING a draft written by a weaker model, which is shown after the posting. The draft is
often over-inclusive. Judge every draft item against the text and the rules above, then reply with the corrected JSON object:
- remove each draft skill that is not a named, specific, learnable thing under the rules (generic duties, soft skills, degrees,
  years of experience, employer facts, items the posting never mentions);
- add each skill the posting names that the draft missed;
- fix names (shortest common name, no versions, split lists);
- check the role family against what the person will do, and the salary against figures written in the text.
Do not keep an item only because the draft has it, and do not change one only to look different. Reply with the JSON object only."""


class ReviewExtractor(LLMExtractor):
    """The extractor, with the review instructions added and the draft shown beside the posting."""

    def __init__(self, client, model, **kw):
        super().__init__(client, model, system_prompt=SYSTEM_PROMPT + "\n\n" + REVIEW_INSTRUCTIONS, **kw)

    def _user_message(self, posting):
        msg = super()._user_message(posting)
        draft = posting.get("draft") or {}
        shown = dict(skills=draft.get("skills", []), role_family=draft.get("role_family"), salary=draft.get("salary"))
        msg["content"] += f"\n\nDRAFT TO REVIEW:\n{json.dumps(shown, ensure_ascii=False)}"
        return msg


@dataclass
class Stats:
    saved: int = 0
    edited: int = 0
    failed: int = 0
    skipped: int = 0
    cost_usd: float = 0.0


def review_all(items, drafts, store, extractor, reviewer, progress=None, workers=1):
    """Review each posting that has a good draft and no label yet. A failed review saves nothing, so a rerun retries it.

    The model calls run on `workers` threads; results are saved here, in order, on the calling thread."""
    stats = Stats()
    todo = []
    for item in items:
        draft = drafts.get(item["job_id"])
        if store.get(item["job_id"]) or not draft or not draft.get("ok"):
            stats.skipped += 1
        else:
            todo.append((item, draft))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(extractor.extract, {**item, "draft": draft}) for item, draft in todo]
        try:
            for n, ((item, draft), future) in enumerate(zip(todo, futures), 1):
                result = future.result()           # BudgetExceeded propagates: the cap stops the whole run
                stats.cost_usd += result.cost_usd
                label = _to_label(item, result)
                if label is None:
                    stats.failed += 1
                else:
                    label.update(assisted=True, draft_model=draft["model"], reviewer_model=reviewer, reviewed_by="model",
                                 edited=not _same(draft, label))
                    store.save(label)
                    stats.saved += 1
                    stats.edited += label["edited"]
                if progress:
                    progress(n, len(todo), stats)
        except BudgetExceeded:
            for f in futures:
                f.cancel()
            raise
    return stats


def _to_label(item, result):
    """The validated label from a successful review, or None."""
    if not result.ok:
        return None
    e = result.extraction
    try:
        return validate_label(dict(job_id=item["job_id"], skills=e.skills, role_family=e.role_family, salary=e.salary))
    except ValueError:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True, help="the reviewer: a stronger model that is not scored later")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--budget", type=float, default=3.0)
    ap.add_argument("--max-tokens", type=int, default=8000, help="reasoning models spend most of this thinking, so keep it generous")
    ap.add_argument("--workers", type=int, default=6, help="parallel model calls")
    ap.add_argument("--labels", default=LABELS_PATH, help="label file to add to (use a scratch file to compare reviewers)")
    args = ap.parse_args(argv)

    env = _env()
    if not env.get("TOGETHER_API_KEY"):
        print("TOGETHER_API_KEY is not set (put it in .env)", file=sys.stderr)
        return 1
    drafts = {r["job_id"]: r for r in load_jsonl(Path(DRAFTS_PATH))}
    if args.model in {d["model"] for d in drafts.values()}:
        print("the reviewer must differ from the draft model", file=sys.stderr)
        return 1
    items = sorted(load_jsonl(SAMPLE_PATH), key=lambda i: i["split"] != "dev")[: args.limit]   # dev first, like the labeling tool
    prices = load_prices(json.loads(PRICES_PATH.read_text()))
    tracker = CostTracker(prices, args.budget, log_path="data/eval/runs/llm_calls.jsonl")
    extractor = ReviewExtractor(TogetherClient(env["TOGETHER_API_KEY"], tracker, timeout=300), args.model,
                                response_format=JSON_SCHEMA_FORMAT, max_tokens=args.max_tokens, tag="auto_review")
    store = LabelStore(args.labels)

    def progress(n, total, s):
        if n % 10 == 0 or n == total:
            print(f"  {n}/{total}  saved {s.saved}  edited {s.edited}  failed {s.failed}  ${s.cost_usd:.3f}", flush=True)

    try:
        stats = review_all(items, drafts, store, extractor, args.model, progress, workers=args.workers)
    except BudgetExceeded as e:
        print(f"stopped by the spending cap: {e}. Labels saved so far are kept; rerun to continue.", file=sys.stderr)
        return 1
    done = f"{stats.saved} labels saved ({stats.edited} changed from the draft), {stats.failed} failed, {stats.skipped} skipped"
    print(f"{done}; spent ${stats.cost_usd:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
