"""Combine keyword (BM25) and meaning-based (vector) rankings with reciprocal rank fusion."""

RRF_K = 60   # the usual constant: damps the lead of rank 1 so that agreement between lists matters


def rrf(rankings, limit=None, k=RRF_K, weights=None):
    """Each document scores the sum of weight / (k + rank) over the lists it appears in; best score first.
    Weights let a stronger ranking outvote a weaker one (equal weights if omitted)."""
    weights = weights or [1.0] * len(rankings)
    if len(weights) != len(rankings):
        raise ValueError("one weight per ranking is required")
    scores = {}
    for weight, ranking in zip(weights, rankings):
        for rank, doc in enumerate(ranking, 1):
            scores[doc] = scores.get(doc, 0.0) + weight / (k + rank)
    return sorted(scores, key=lambda d: (-scores[d], str(d)))[:limit]
