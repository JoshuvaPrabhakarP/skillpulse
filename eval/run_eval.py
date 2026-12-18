"""Run an extractor over the labeled postings and score it.

python -m eval.run_eval --extractor baseline --split dev
python -m eval.run_eval --extractor llm --model <id> --split dev --budget 1.00

Predictions are appended to data/eval/runs/<name>.jsonl as they are made, so a crash or a spending cap never loses
paid-for work and a re-run only does what is missing.
"""
import argparse
import json
import os
import sys
from pathlib import Path

from eval.labels import LabelStore
from eval.metrics import evaluate
from eval.sampling import SAMPLE_PATH
from extraction.baseline import find_skills

RUNS_DIR = Path("data/eval/runs")
PRICES_PATH = Path("data/eval/model_prices.json")
LABELS_PATH = "data/eval/labels.jsonl"


def load_jsonl(path):
    p = Path(path)
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()] if p.exists() else []


def gold_from_label(label):
    return dict(skills=label["skills"], role_family=label["role_family"], salary=label["salary"])


def baseline_record(item):
    """The comparison point: dictionary skills, the rule-based role family (the sample's stratum), no salary."""
    return dict(job_id=item["job_id"], ok=True, error=None, attempts=1, cost_usd=0.0, prompt_tokens=0,
                completion_tokens=0, latency_s=0.0,
                pred=dict(skills=find_skills(item["description"]), role_family=item["role_family"], salary=None))


def llm_record(res):
    pred = None
    if res.ok:
        e = res.extraction
        pred = dict(skills=e.skills, role_family=e.role_family, salary=e.salary)
    return dict(job_id=res.job_id, ok=res.ok, error=res.error, attempts=res.attempts, cost_usd=res.cost_usd,
                prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens, latency_s=res.latency_s,
                pred=pred, raw=res.raw if not res.ok else None)


def run_extractor(extract_fn, items, out_path, progress=None):
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = {r["job_id"] for r in load_jsonl(out_path)}
    for n, item in enumerate(items, 1):
        if item["job_id"] in done:
            continue
        record = extract_fn(item)
        with open(out_path, "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        if progress:
            progress(n, len(items), record)


def assemble_rows(items, labels, predictions, split="all", blind_only=False):
    rows = []
    for item in items:
        label, rec = labels.get(item["job_id"]), predictions.get(item["job_id"])
        if label is None or rec is None or (split != "all" and item["split"] != split):
            continue
        if blind_only and label.get("assisted"):
            continue
        rows.append(dict(job_id=item["job_id"], gold=gold_from_label(label), pred=rec["pred"], ok=rec["ok"]))
    return rows


def drafted_by(labels):
    """Models whose drafts or reviews went into the labels. Scoring one of them would grade it against its own errors."""
    return {l[k] for l in labels.values() for k in ("draft_model", "reviewer_model") if l.get(k)}


def load_prices(listing, kinds=("chat",)):
    """Dollars per million (input, output) tokens for the models of the given kinds in a /models listing."""
    out = {}
    for m in listing:
        price = m.get("pricing") or {}
        if m.get("type") in kinds and float(price.get("input") or 0) > 0 and float(price.get("output") or 0) > 0:
            out[m["id"]] = (float(price["input"]), float(price["output"]))   # a $0 price means "not served serverless"
    return out


def parse_price(text):
    """'in,out' dollars per million tokens, for a model billed by the hour (the price guard needs some price)."""
    try:
        p_in, p_out = (float(x) for x in text.split(","))
    except ValueError:
        raise ValueError("price must look like 0.01,0.01") from None
    return p_in, p_out


def _pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def format_report(name, report, usage):
    s, sal = report["skills"], report["salary"]
    lines = [f"## {name}: {report['n']} postings",
             f"- skills: precision {_pct(s['precision'])}, recall {_pct(s['recall'])}, F1 {_pct(s['f1'])} "
             f"(per-posting F1 {_pct(s['posting_f1'])}; tp {s['tp']}, fp {s['fp']}, fn {s['fn']})",
             f"- role family accuracy: {_pct(report['role_family_accuracy'])}",
             f"- salary: stated-or-not precision {_pct(sal['presence_precision'])}, recall {_pct(sal['presence_recall'])}; "
             f"values right {_pct(sal['value_accuracy'])} of {sal['both_stated']} where both stated",
             f"- failed extractions: {report['failures']} ({_pct(report['failure_rate'])})",
             f"- cost ${usage['cost_usd']:.4f} over {usage['calls']} postings, average latency {usage['avg_latency_s']:.2f}s"]
    for group, g in report["by_group"].items():
        lines.append(f"- {group} ({g['n']}): skills F1 {_pct(g['skills']['f1'])} "
                     f"(P {_pct(g['skills']['precision'])}, R {_pct(g['skills']['recall'])}), "
                     f"role family {_pct(g['role_family_accuracy'])}")
    return "\n".join(lines)


def _env():
    p = Path(".env")
    env = dict(l.rstrip("\n").split("=", 1) for l in open(p) if "=" in l and not l.startswith("#")) if p.exists() else {}
    return {**env, **os.environ}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extractor", choices=["baseline", "llm"], required=True)
    ap.add_argument("--model")
    ap.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--blind-only", action="store_true", help="score only labels made without suggestions")
    ap.add_argument("--budget", type=float, default=float(_env().get("LLM_BUDGET_USD", 2.0)))
    ap.add_argument("--format", choices=["json_schema", "json_object", "none"], default="json_schema")
    ap.add_argument("--max-tokens", type=int, default=800, help="raise for reasoning models, which think inside this limit")
    ap.add_argument("--price", help="'in,out' $/M tokens for a model billed by the hour (a dedicated endpoint)")
    ap.add_argument("--name")
    args = ap.parse_args(argv)

    items = [i for i in load_jsonl(SAMPLE_PATH) if args.split == "all" or i["split"] == args.split]
    store = LabelStore(LABELS_PATH)
    items = [i for i in items if i["job_id"] in store.labeled_ids()][: args.limit]
    if not items:
        print("no labeled postings in that split yet: label some first", file=sys.stderr)
        return 1
    if args.extractor == "llm" and args.model in drafted_by(store._latest):
        print(f"{args.model} drafted these labels, so scoring it against them would be circular: pick another model", file=sys.stderr)
        return 1
    name = args.name or (args.extractor if args.extractor == "baseline" else f"llm_{args.model.split('/')[-1]}_{args.format}")
    out_path = RUNS_DIR / f"{name}.{args.split}.jsonl"

    if args.extractor == "baseline":
        extract_fn = baseline_record
    else:
        from extraction.extractor import LLMExtractor
        from extraction.llm_client import CostTracker, TogetherClient
        from extraction.schema import JSON_SCHEMA_FORMAT
        env = _env()
        if not env.get("TOGETHER_API_KEY"):
            print("TOGETHER_API_KEY is not set (put it in .env)", file=sys.stderr)
            return 1
        prices = load_prices(json.loads(PRICES_PATH.read_text())) if PRICES_PATH.exists() else {}
        if args.price:
            prices[args.model] = parse_price(args.price)
        tracker = CostTracker(prices, args.budget, log_path=RUNS_DIR / "llm_calls.jsonl")
        fmt = {"json_schema": JSON_SCHEMA_FORMAT, "json_object": {"type": "json_object"}, "none": None}[args.format]
        extractor = LLMExtractor(TogetherClient(env["TOGETHER_API_KEY"], tracker), args.model, response_format=fmt, tag=name, max_tokens=args.max_tokens)
        extract_fn = lambda item: llm_record(extractor.extract(item))  # noqa: E731

    def progress(n, total, rec):
        if n % 10 == 0 or n == total:
            print(f"  {n}/{total}", flush=True)

    run_extractor(extract_fn, items, out_path, progress)
    preds = {r["job_id"]: r for r in load_jsonl(out_path)}
    rows = assemble_rows(items, store._latest, preds, split=args.split, blind_only=args.blind_only)
    report = evaluate(rows)
    recs = [preds[r["job_id"]] for r in rows]
    usage = dict(cost_usd=sum(r["cost_usd"] for r in recs), calls=len(recs),
                 avg_latency_s=sum(r["latency_s"] for r in recs) / len(recs))
    (RUNS_DIR / f"{name}.{args.split}.report.json").write_text(json.dumps(dict(report=report, usage=usage), indent=2))
    print(format_report(f"{name} on {args.split}" + (" (blind labels only)" if args.blind_only else ""), report, usage))
    return 0


if __name__ == "__main__":
    sys.exit(main())
