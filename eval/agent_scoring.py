"""Programmatic checks for agent answers: what the data says the answer should contain."""
import re

from extraction.baseline import ALIASES

_BY_CANONICAL = {}
for _alias, _canonical in ALIASES.items():
    _BY_CANONICAL.setdefault(_canonical.casefold(), set()).add(_alias)

_REFUSAL = re.compile(r"can'?t|cannot|can not|unable|not able|not possible|isn'?t possible|no (historical|earlier|way)|"
                      r"(don'?t|doesn'?t|do not|does not) (have|contain|include)|not enough data|single (four-week )?snapshot", re.I)


def _mentioned(answer, skill):
    names = {skill.casefold(), *_BY_CANONICAL.get(skill.casefold(), ())}
    return any(re.search(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", answer, re.I) for n in names)


def skills_mentioned(answer, expected):
    """Share of the skills the data says matter most that the answer actually names (any spelling)."""
    return sum(_mentioned(answer, s) for s in expected) / len(expected) if expected else 1.0


def states_count(answer, count):
    """Does the answer state this exact number (with or without a thousands separator), not just a substring of one?"""
    for form in {str(count), f"{count:,}"}:
        if re.search(rf"(?<![0-9,.]){re.escape(form)}(?![0-9]|,\d)", answer):
            return True
    return False


def is_refusal(answer):
    return bool(_REFUSAL.search(answer))


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _percentile(values, p):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(p / 100 * len(ordered) + 0.5)) - 1)] if ordered else None


def summarize(rows):
    kinds = {}
    for r in rows:
        kinds.setdefault(r["kind"], []).append(r)
    return dict(
        n=len(rows), faithfulness=_mean(r["faithfulness"] for r in rows),
        faithfulness_n=sum(r["faithfulness"] is not None for r in rows), correct=_mean(r["correct"] for r in rows),
        tool_ok=_mean(1.0 if r["tool_ok"] else 0.0 for r in rows), cost_usd=sum(r["cost_usd"] for r in rows),
        latency_p50=_percentile([r["latency_s"] for r in rows], 50), latency_p95=_percentile([r["latency_s"] for r in rows], 95),
        steps=_mean(r["steps"] for r in rows),
        by_kind={k: dict(n=len(v), faithfulness=_mean(r["faithfulness"] for r in v), correct=_mean(r["correct"] for r in v),
                         faithfulness_n=sum(r["faithfulness"] is not None for r in v))
                 for k, v in kinds.items()})
