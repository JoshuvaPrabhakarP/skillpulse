"""Retrieval metrics: did the search put the posting a query was written for near the top?"""
import re


def hit_at_k(ranking, truth, k):
    return 1 if truth in ranking[:k] else 0


def reciprocal_rank(ranking, truth, cutoff=None):
    for rank, doc in enumerate(ranking[:cutoff], 1):
        if doc == truth:
            return 1 / rank
    return 0.0


def evaluate_retrieval(cases, k=10):
    """cases: (ranked job_ids, the one relevant job_id). Returns Hit@k and MRR@k over all queries."""
    n = len(cases)
    return dict(queries=n, k=k, hit_at_k=sum(hit_at_k(r, t, k) for r, t in cases) / n,
                mrr=sum(reciprocal_rank(r, t, k) for r, t in cases) / n)


def _norm(title):
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def same_title_hit(docs, source_title):
    """Soft relevance: some result has the source's title. Near-duplicate postings are equally good answers."""
    return any(_norm(d["title"]) == _norm(source_title) for d in docs)


def family_share(docs, source_family):
    """Share of the results that belong to the source posting's role family."""
    return sum(d["role_family"] == source_family for d in docs) / len(docs) if docs else 0.0
