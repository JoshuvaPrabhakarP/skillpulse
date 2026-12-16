import json

import httpx
import pytest

from search.es import ElasticClient, bulk_body, build_search_body, to_explore_result


def clauses(body, kind):
    return [c for c in body["query"]["bool"].get(kind, [])]


def test_an_empty_search_matches_everything_that_is_not_a_repost():
    body = build_search_body(None, None, None, [], size=5)
    assert {"term": {"is_repost": False}} in clauses(body, "filter")
    assert "must" not in body["query"]["bool"] or clauses(body, "must") == [] or body["query"]["bool"]["must"] == [{"match_all": {}}]
    assert body["size"] == 5 and body["track_total_hits"] is True


def test_a_role_search_means_every_word_must_be_in_the_title_and_the_whole_phrase_ranks_higher():
    body = build_search_body("Data Engineer", None, None, [], size=10)
    assert clauses(body, "must") == [{"match": {"title": {"query": "data engineer", "operator": "and"}}}]
    assert {"match_phrase": {"title": {"query": "data engineer", "boost": 5}}} in clauses(body, "should")


def test_a_text_search_is_plain_bm25_over_title_and_description_and_keeps_long_queries_whole():
    q = "remote python developer for a fintech startup building payment APIs and data pipelines"
    body = build_search_body(q, None, None, [], size=10, scope="text")
    mm = clauses(body, "must")[0]["multi_match"]
    assert mm["fields"] == ["title^3", "description"] and "operator" not in mm        # any word may match; more matches rank higher
    assert mm["query"].endswith("data pipelines") and len(mm["query"].split()) == 13   # not cut at six words


def test_salary_filters_mean_range_overlap_and_skills_are_each_required():
    body = build_search_body("qa", 100000, 150000, ["Python", "SQL"], size=10)
    f = clauses(body, "filter")
    assert {"range": {"salary_max_yearly": {"gte": 100000}}} in f
    assert {"range": {"salary_min_yearly": {"lte": 150000}}} in f
    assert {"term": {"skills": "Python"}} in f and {"term": {"skills": "SQL"}} in f


def test_user_text_is_data_not_query_syntax():
    for scope in ("title", "text"):
        body = build_search_body('data AND (engineer OR title:"x") *', None, None, [], size=3, scope=scope)
        assert "query_string" not in json.dumps(body)                  # operators and wildcards are never parsed
        sent = json.dumps(clauses(body, "must")[0])
        assert "data and engineer or title x" in sent            # quotes, parentheses and the asterisk are gone
        assert "*" not in json.dumps(body) and "(" not in json.dumps(body)


def test_the_skill_counts_come_from_an_aggregation_over_the_same_matches():
    body = build_search_body("qa", None, None, [], size=10)
    assert body["aggs"]["skills"]["terms"] == {"field": "skills", "size": 25}
    assert body["aggs"]["with_salary"]["filter"]["exists"] == {"field": "salary_min_yearly"}


def test_bulk_body_is_newline_delimited_action_and_document_pairs():
    ndjson = bulk_body([dict(job_id=1, title="a"), dict(job_id=2, title="b")], index="postings")
    lines = ndjson.strip().split("\n")
    assert ndjson.endswith("\n") and len(lines) == 4
    assert json.loads(lines[0]) == {"index": {"_index": "postings", "_id": 1}}
    assert json.loads(lines[1])["title"] == "a"


RESPONSE = {
    "hits": {"total": {"value": 212}, "hits": [{"_source": dict(
        job_id=1, title="Data Engineer", company_name="Acme", location="Austin", role_family="Data Engineering",
        salary_min_yearly=120000.0, salary_max_yearly=150000.0, job_posting_url="https://e.com/1", skills=["SQL", "Python"])}]},
    "aggregations": {"with_salary": {"doc_count": 61},
                     "skills": {"buckets": [{"key": "Python", "doc_count": 170}, {"key": "SQL", "doc_count": 150}]}},
}


def test_an_es_response_becomes_the_explorer_result_shape():
    out = to_explore_result(RESPONSE)
    assert out["matched"] == 212 and out["with_salary"] == 61
    assert out["postings"][0]["skills"] == ["Python", "SQL"] and out["postings"][0]["company_name"] == "Acme"
    assert out["skills"] == [dict(skill_name="Python", postings=170), dict(skill_name="SQL", postings=150)]


def test_the_client_posts_the_query_to_the_index_and_raises_on_errors():
    seen = {}

    def handler(request):
        seen["path"], seen["body"] = request.url.path, json.loads(request.content)
        return httpx.Response(200, json=RESPONSE)

    es = ElasticClient("http://es:9200", transport=httpx.MockTransport(handler))
    out = es.explore("data engineer", 100000, None, [], 5)
    assert seen["path"] == "/postings/_search" and seen["body"]["size"] == 5 and out["matched"] == 212
    bad = ElasticClient("http://es:9200", transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom")))
    with pytest.raises(RuntimeError, match="500"):
        bad.explore("x", None, None, [], 5)


def test_describe_returns_the_requested_postings_in_the_requested_order_and_skips_missing_ones():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        docs = [dict(_id="2", found=True, _source=dict(job_id=2, title="B", company_name="Y", role_family="Other")),
                dict(_id="9", found=False),
                dict(_id="1", found=True, _source=dict(job_id=1, title="A", company_name="X", role_family="Sales"))]
        return httpx.Response(200, json={"docs": docs})

    es = ElasticClient("http://es:9200", transport=httpx.MockTransport(handler))
    out = es.describe([2, 9, 1])
    assert seen["body"]["ids"] == ["2", "9", "1"] and [d["job_id"] for d in out] == [2, 1]
    assert es.describe([]) == []
