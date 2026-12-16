from search.searcher import Searcher
from search.vector_store import embedding_text, text_hash, to_vector_literal


def test_the_text_that_is_embedded_is_the_title_plus_a_bounded_slice_of_the_description():
    t = embedding_text("Data Engineer", "Build   pipelines.\n\nWith Python. " * 200, max_chars=100)
    assert t.startswith("Data Engineer\nBuild pipelines. With Python.") and len(t) <= len("Data Engineer\n") + 100


def test_the_hash_changes_when_the_text_changes_so_only_changed_postings_are_re_embedded():
    assert text_hash("a") == text_hash("a") and text_hash("a") != text_hash("b") and len(text_hash("a")) == 40


def test_a_vector_is_sent_to_postgres_as_a_bracketed_literal():
    assert to_vector_literal([0.5, -1, 2.25]) == "[0.5,-1.0,2.25]"


class FakeEs:
    def __init__(self, ids): self.ids = ids
    def search_ids(self, query, k): return self.ids[:k]


class FakeVectors:
    def __init__(self, ids): self.ids = ids
    def nearest(self, vector, k): return [(j, 0.9) for j in self.ids[:k]]


class FakeEmbedder:
    def embed_query(self, text): return [0.1, 0.2]


def searcher(bm25_ids, vec_ids):
    return Searcher(FakeEs(bm25_ids), FakeVectors(vec_ids), FakeEmbedder())


def test_each_mode_returns_its_own_ranking_and_hybrid_fuses_them():
    s = searcher([1, 2, 3], [9, 2, 8])
    assert s.bm25("q", 3) == [1, 2, 3] and s.vector("q", 3) == [9, 2, 8]
    assert s.hybrid("q", 3)[0] == 2                      # found by both
    assert set(s.hybrid("q", 10)) == {1, 2, 3, 8, 9}


def test_the_query_is_embedded_once_per_vector_or_hybrid_search():
    calls = []

    class Counting(FakeEmbedder):
        def embed_query(self, text):
            calls.append(text)
            return super().embed_query(text)

    Searcher(FakeEs([1]), FakeVectors([2]), Counting()).hybrid("data engineer", 5)
    assert calls == ["data engineer"]


def test_hybrid_gives_keyword_results_less_weight_than_vector_results():
    s = searcher([1, 2], [9, 8])
    assert s.hybrid("q", 2) == [9, 8]                                     # vector order wins when the two lists disagree entirely
