"""Accuracy of an extractor against the hand-labeled set.

Failed extractions (unusable model replies) count as empty predictions, so an extractor cannot look good by
failing quietly on the hard postings.
"""
import re

from eval.sampling import TECH
from extraction.baseline import ALIASES

ANNUAL = {"YEARLY": 1, "MONTHLY": 12, "BIWEEKLY": 26, "WEEKLY": 52, "HOURLY": 2080}   # same factors as the pipeline
SALARY_TOLERANCE = 0.01


def skill_key(skill):
    """Spellings of one known skill compare equal (k8s = Kubernetes); unknown skills ignore case and punctuation."""
    known = ALIASES.get(skill.casefold().strip())
    return known.casefold() if known else re.sub(r"[^a-z0-9+#]", "", skill.casefold())


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    return p, r, (2 * p * r / (p + r) if p + r else 0.0)


def skill_scores(pred_lists, gold_lists):
    tp = fp = fn = 0
    per_posting = []
    for pred, gold in zip(pred_lists, gold_lists):
        p, g = {skill_key(s) for s in pred}, {skill_key(s) for s in gold}
        tp, fp, fn = tp + len(p & g), fp + len(p - g), fn + len(g - p)
        per_posting.append(_prf(len(p & g), len(p - g), len(g - p))[2])
    precision, recall, f1 = _prf(tp, fp, fn)
    return dict(tp=tp, fp=fp, fn=fn, precision=precision, recall=recall, f1=f1,
                posting_f1=sum(per_posting) / len(per_posting) if per_posting else 1.0)


def _yearly(s):
    f = ANNUAL[s["period"]]
    return s["min"] * f, s["max"] * f


def _close(a, b):
    return abs(a - b) <= SALARY_TOLERANCE * abs(b)


def salary_scores(pred, gold):
    pred_has = sum(p is not None for p in pred)
    gold_has = sum(g is not None for g in gold)
    both = [(p, g) for p, g in zip(pred, gold) if p is not None and g is not None]
    correct = sum(all(_close(a, b) for a, b in zip(_yearly(p), _yearly(g))) for p, g in both)
    return dict(presence_precision=len(both) / pred_has if pred_has else 1.0,
                presence_recall=len(both) / gold_has if gold_has else 1.0,
                both_stated=len(both), value_accuracy=correct / len(both) if both else None)


def _score(rows):
    preds = [r["pred"] or dict(skills=[], role_family=None, salary=None) for r in rows]
    return dict(
        n=len(rows),
        skills=skill_scores([p["skills"] for p in preds], [r["gold"]["skills"] for r in rows]),
        role_family_accuracy=sum(p["role_family"] == r["gold"]["role_family"] for p, r in zip(preds, rows)) / len(rows),
        salary=salary_scores([p["salary"] for p in preds], [r["gold"]["salary"] for r in rows]))


def evaluate(rows):
    """rows: dicts with job_id, gold {skills, role_family, salary}, pred (same shape, or None) and ok."""
    report = _score(rows)
    failures = sum(not r["ok"] for r in rows)
    report.update(failures=failures, failure_rate=failures / len(rows))
    tech = [r for r in rows if r["gold"]["role_family"] in TECH]
    non_tech = [r for r in rows if r["gold"]["role_family"] not in TECH]
    report["by_group"] = {name: _score(group) for name, group in (("tech", tech), ("non_tech", non_tech)) if group}
    return report
