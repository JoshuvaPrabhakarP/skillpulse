import pytest

from eval.retrieval import evaluate_retrieval, family_share, hit_at_k, reciprocal_rank, same_title_hit
from search.hybrid import rrf


def test_a_document_ranked_well_by_both_lists_beats_one_ranked_first_by_only_one():
    bm25 = ["a", "b", "c"]
    vector = ["d", "b", "e"]
    fused = rrf([bm25, vector])
    assert fused[0] == "b"                       # 2nd in both lists: 1/62 + 1/62 beats 1/61 alone
    assert set(fused) == {"a", "b", "c", "d", "e"}


def test_rrf_keeps_each_document_once_and_respects_the_cutoff():
    fused = rrf([["a", "b", "c"], ["c", "b", "a"]], limit=2)
    assert len(fused) == 2 and len(set(fused)) == 2


def test_rrf_with_one_empty_list_is_just_the_other_list():
    assert rrf([[], ["x", "y"]]) == ["x", "y"]


def test_hit_at_k_and_reciprocal_rank():
    ranking = ["a", "b", "c", "d"]
    assert hit_at_k(ranking, "c", 3) == 1 and hit_at_k(ranking, "d", 3) == 0 and hit_at_k(ranking, "z", 10) == 0
    assert reciprocal_rank(ranking, "a") == 1.0 and reciprocal_rank(ranking, "c") == pytest.approx(1 / 3)
    assert reciprocal_rank(ranking, "z") == 0.0
    assert reciprocal_rank(ranking, "d", cutoff=3) == 0.0       # beyond the cutoff counts as a miss


def test_evaluate_retrieval_averages_over_queries():
    cases = [(["a", "b"], "a"), (["x", "y", "z"], "z"), (["q"], "missing")]
    r = evaluate_retrieval(cases, k=2)
    assert r["queries"] == 3 and r["hit_at_k"] == pytest.approx(1 / 3)      # only the first query is a hit within 2
    assert r["mrr"] == pytest.approx(1 / 3)       # MRR@2: ranks 1, (3 is beyond the cutoff) and a miss -> (1 + 0 + 0) / 3


def test_weights_let_a_stronger_list_outvote_a_weaker_one():
    bm25, vector = ["a", "b"], ["c", "d"]
    assert rrf([bm25, vector])[0] == "a"                                  # equal weights: a tie on rank 1 goes to the first list
    assert rrf([bm25, vector], weights=[0.3, 1.0])[0] == "c"              # the vector list now wins rank 1
    assert rrf([bm25, vector], weights=[0.3, 1.0]) == ["c", "d", "a", "b"]


def test_weights_must_match_the_lists():
    with pytest.raises(ValueError):
        rrf([["a"], ["b"]], weights=[1.0])


def test_a_posting_with_the_same_title_counts_as_a_soft_hit_even_if_it_is_not_the_source():
    docs = [dict(title="Registered Nurse (RN)"), dict(title="Senior  QA Engineer!")]
    assert same_title_hit(docs, "senior qa engineer") is True
    assert same_title_hit(docs, "Data Engineer") is False and same_title_hit([], "x") is False


def test_family_share_is_the_fraction_of_results_in_the_sources_role_family():
    docs = [dict(role_family="Sales"), dict(role_family="Sales"), dict(role_family="Other"), dict(role_family="Healthcare")]
    assert family_share(docs, "Sales") == 0.5 and family_share([], "Sales") == 0.0
