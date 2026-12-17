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


# --- aggregates that replace the warehouse queries (roles, job functions, companies) ---------------------------

from search.es import build_companies_body, build_functions_body, build_roles_body, to_companies, to_functions, to_roles  # noqa: E402


def test_the_role_overview_is_one_aggregation_per_family_with_unique_median_and_remote_figures():
    body = build_roles_body()
    fam = body["aggs"]["families"]
    assert body["size"] == 0 and fam["terms"]["field"] == "role_family"
    assert fam["aggs"]["unique"]["filter"] == {"term": {"is_repost": False}}
    assert fam["aggs"]["median"]["percentiles"] == {"field": "salary_mid_yearly", "percents": [50], "tdigest": {"compression": 1000}}   # the default (100) was 1.3% off the exact median for Sales
    assert fam["aggs"]["remote"]["filter"] == {"term": {"remote_allowed": True}}


def test_role_buckets_become_the_roles_table_biggest_first_with_shares_of_the_whole():
    resp = {"hits": {"total": {"value": 1000}}, "aggregations": {"families": {"buckets": [
        {"key": "Sales", "doc_count": 100, "unique": {"doc_count": 90}, "median": {"values": {"50.0": 74500.0}}, "remote": {"doc_count": 25}},
        {"key": "Other", "doc_count": 600, "unique": {"doc_count": 540}, "median": {"values": {"50.0": None}}, "remote": {"doc_count": 60}}]}}}
    out = to_roles(resp)
    assert [r["role_family"] for r in out] == ["Other", "Sales"]
    sales = out[1]
    assert (sales["postings"], sales["unique_postings"], sales["share_of_postings"], sales["median_salary_mid"], sales["remote_share"]) \
        == (100, 90, 0.1, 74500.0, 0.25)
    assert out[0]["median_salary_mid"] is None


def test_job_function_counts_are_a_share_of_the_role_s_postings_with_codes_and_names_split_out():
    body = build_functions_body("Data Engineering", 5)
    assert body["query"] == {"term": {"role_family": "Data Engineering"}} and body["aggs"]["functions"]["terms"]["field"] == "job_functions"
    resp = {"hits": {"total": {"value": 200}}, "aggregations": {"functions": {"buckets": [
        {"key": "IT|Information Technology", "doc_count": 150}, {"key": "ENG|Engineering", "doc_count": 40}, {"key": "BD|Business Development", "doc_count": 5}]}}}
    out = to_functions(resp, limit=2)
    assert out == [dict(function_code="IT", function_name="Information Technology", postings=150, pct_of_role_postings=0.75),
                   dict(function_code="ENG", function_name="Engineering", postings=40, pct_of_role_postings=0.2)]


def test_company_counts_exclude_the_unknown_company_and_report_unique_postings():
    body = build_companies_body("Data Engineering", 3)
    assert {"term": {"role_family": "Data Engineering"}} in body["query"]["bool"]["filter"]
    assert {"term": {"company_id": -1}} in body["query"]["bool"]["must_not"]
    assert body["aggs"]["companies"]["terms"] == {"field": "company_id", "size": 3}
    resp = {"aggregations": {"companies": {"buckets": [
        {"key": 6849, "doc_count": 36, "unique": {"doc_count": 34}, "name": {"hits": {"hits": [{"_source": {"company_name": "Dice"}}]}}}]}}}
    assert to_companies(resp) == [dict(company_id=6849, company_name="Dice", postings=36, unique_postings=34)]


def test_the_client_runs_the_three_aggregate_queries():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, json={"hits": {"total": {"value": 0}}, "aggregations": {"families": {"buckets": []}, "functions": {"buckets": []}, "companies": {"buckets": []}}})

    es = ElasticClient("http://es:9200", transport=httpx.MockTransport(handler))
    assert es.roles() == [] and es.functions("Sales", 5) == [] and es.companies("Sales", 5) == []
    assert paths == ["/postings/_search"] * 3


def test_scanning_pages_through_every_document_with_a_scroll_and_cleans_up():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/postings/_search":
            return httpx.Response(200, json={"_scroll_id": "s1", "hits": {"hits": [{"_source": {"job_id": 1}}, {"_source": {"job_id": 2}}]}})
        if request.url.path == "/_search/scroll" and request.method == "POST":
            n = sum(1 for m, p in calls if p == "/_search/scroll" and m == "POST")
            hits = [{"_source": {"job_id": 3}}] if n == 1 else []
            return httpx.Response(200, json={"_scroll_id": "s2", "hits": {"hits": hits}})
        return httpx.Response(200, json={})                                     # DELETE /_search/scroll

    es = ElasticClient("http://es:9200", transport=httpx.MockTransport(handler))
    batches = list(es.scan(batch=2))
    assert [[d["job_id"] for d in b] for b in batches] == [[1, 2], [3]]
    assert ("DELETE", "/_search/scroll") in calls                               # the server-side cursor is released


def test_copy_index_moves_every_document_and_reports_the_count():
    from search.copy_index import copy_index

    class Source:
        def scan(self, batch): yield [dict(job_id=1), dict(job_id=2)]; yield [dict(job_id=3)]

    class Dest:
        def __init__(self): self.docs, self.refreshed, self.created = [], False, None
        def create_index(self, recreate=False): self.created = recreate
        def bulk(self, docs): self.docs += docs; return len(docs)
        def refresh(self): self.refreshed = True
        def count(self): return len(self.docs)

    dest = Dest()
    assert copy_index(Source(), dest, recreate=True) == 3
    assert [d["job_id"] for d in dest.docs] == [1, 2, 3] and dest.created is True and dest.refreshed
