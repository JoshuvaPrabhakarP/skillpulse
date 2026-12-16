"""Three ways to rank postings for a text query: keywords (BM25), meaning (vectors), or both fused."""
from search.hybrid import rrf

CANDIDATES = 50   # how deep each ranking is read before fusing
# Keyword results get 0.3 of the vector results' weight. Chosen on the first 100 evaluation queries (hybrid at equal weight
# scored 35% Hit@10 there, 44% at 0.3) and reported on the other 100: equal weights let the weaker list drag the fused one down.
BM25_WEIGHT, VECTOR_WEIGHT = 0.3, 1.0


class Searcher:
    def __init__(self, es, vectors, embedder):
        self.es, self.vectors, self.embedder = es, vectors, embedder

    def bm25(self, query, k):
        return self.es.search_ids(query, k)

    def vector(self, query, k):
        vec = self.embedder.embed_query(query)
        return [job_id for job_id, _ in self.vectors.nearest(vec, k)]

    def hybrid(self, query, k):
        return rrf([self.bm25(query, CANDIDATES), self.vector(query, CANDIDATES)], limit=k,
                   weights=[BM25_WEIGHT, VECTOR_WEIGHT])
