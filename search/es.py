"""Elasticsearch access with plain httpx: index definition, query builder, bulk format and result mapping.

User text is reduced to a safe alphabet (same as the SQL explorer) and goes only into `match` queries, never
`query_string`, so operators, wildcards and field names typed by a user are just words.
"""
import json

import httpx

from api.explore import MAX_TOKENS, role_tokens

INDEX = "postings"
MAX_TEXT_TOKENS = 40                      # a free-text query can be a sentence; a role box stays short
SKILL_BUCKETS = 25

MAPPING = {
    "settings": {"number_of_shards": 1, "number_of_replicas": 0},
    "mappings": {"properties": {
        "job_id": {"type": "long"},
        "title": {"type": "text", "analyzer": "english"},
        "description": {"type": "text", "analyzer": "english"},
        "company_name": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 256}}},
        "location": {"type": "keyword", "ignore_above": 256},
        "role_family": {"type": "keyword"},
        "skills": {"type": "keyword"},
        "salary_min_yearly": {"type": "float"},
        "salary_max_yearly": {"type": "float"},
        "listed_date": {"type": "date"},
        "is_repost": {"type": "boolean"},
        "job_posting_url": {"type": "keyword", "index": False, "ignore_above": 2048},
    }},
}


def build_search_body(role, salary_min, salary_max, skills, size, scope="title", role_family=None):
    """scope='title': every word must be in the title (a job-role search, as the explorer uses it).
    scope='text': words may be anywhere in title or description (a broader free-text search)."""
    text = " ".join(role_tokens(role, limit=MAX_TEXT_TOKENS if scope == "text" else MAX_TOKENS))
    bool_q = {"filter": [{"term": {"is_repost": False}}]}
    if text:
        if scope == "title":
            bool_q["must"] = [{"match": {"title": {"query": text, "operator": "and"}}}]
        else:
            bool_q["must"] = [{"multi_match": {"query": text, "fields": ["title^3", "description"]}}]
        if len(text.split()) > 1:
            bool_q["should"] = [{"match_phrase": {"title": {"query": text, "boost": 5}}}]
    if salary_min is not None:                    # the posted range overlaps the wanted range
        bool_q["filter"].append({"range": {"salary_max_yearly": {"gte": salary_min}}})
    if salary_max is not None:
        bool_q["filter"].append({"range": {"salary_min_yearly": {"lte": salary_max}}})
    if role_family:
        bool_q["filter"].append({"term": {"role_family": role_family}})
    bool_q["filter"] += [{"term": {"skills": s}} for s in skills]
    return {
        "size": size, "track_total_hits": True, "query": {"bool": bool_q},
        "sort": [{"_score": "desc"}, {"salary_max_yearly": {"order": "desc", "missing": "_last"}}],
        "_source": ["job_id", "title", "company_name", "location", "role_family", "salary_min_yearly",
                    "salary_max_yearly", "job_posting_url", "skills"],
        "aggs": {"skills": {"terms": {"field": "skills", "size": SKILL_BUCKETS}},
                 "with_salary": {"filter": {"exists": {"field": "salary_min_yearly"}}}},
    }


def bulk_body(docs, index=INDEX):
    lines = []
    for doc in docs:
        lines.append(json.dumps({"index": {"_index": index, "_id": doc["job_id"]}}))
        lines.append(json.dumps(doc, ensure_ascii=False, default=str))
    return "\n".join(lines) + "\n"


def to_explore_result(resp):
    postings = []
    for h in resp["hits"]["hits"]:
        src = dict(h["_source"])
        src["skills"] = sorted(src.get("skills") or [])
        postings.append(src)
    aggs = resp.get("aggregations", {})
    return dict(
        matched=resp["hits"]["total"]["value"],
        with_salary=aggs.get("with_salary", {}).get("doc_count", 0),
        postings=postings,
        skills=[dict(skill_name=b["key"], postings=b["doc_count"]) for b in aggs.get("skills", {}).get("buckets", [])])


class ElasticClient:
    def __init__(self, url="http://localhost:9200", transport=None, timeout=60):
        self._http = httpx.Client(base_url=url, transport=transport, timeout=timeout)

    def _check(self, resp):
        if resp.status_code >= 300:
            raise RuntimeError(f"Elasticsearch returned {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    def create_index(self, recreate=False):
        if recreate:
            self._http.delete(f"/{INDEX}")
        if self._http.head(f"/{INDEX}").status_code == 404:
            self._check(self._http.put(f"/{INDEX}", json=MAPPING))

    def bulk(self, docs):
        resp = self._check(self._http.post("/_bulk", content=bulk_body(docs), headers={"Content-Type": "application/x-ndjson"}))
        if resp.get("errors"):
            first = next(i["index"]["error"] for i in resp["items"] if "error" in i["index"])
            raise RuntimeError(f"bulk indexing had errors, first: {first}")
        return len(docs)

    def refresh(self):
        self._check(self._http.post(f"/{INDEX}/_refresh"))

    def count(self):
        return self._check(self._http.get(f"/{INDEX}/_count"))["count"]

    def search(self, body):
        return self._check(self._http.post(f"/{INDEX}/_search", json=body))

    def search_ids(self, query, k):
        """job_ids of the best free-text matches (words may be in the title or the description)."""
        body = build_search_body(query, None, None, [], k, scope="text")
        body.update(_source=False, aggs={}, track_total_hits=False)
        return [int(h["_id"]) for h in self.search(body)["hits"]["hits"]]

    def describe(self, ids):
        """Short descriptions of postings by job_id, in the order asked; unknown ids are skipped."""
        if not ids:
            return []
        resp = self._check(self._http.post(f"/{INDEX}/_mget", json={"ids": [str(i) for i in ids]},
                                           params={"_source_includes": "job_id,title,company_name,location,role_family,salary_min_yearly,salary_max_yearly"}))
        return [d["_source"] for d in resp["docs"] if d.get("found")]

    def explore(self, role, salary_min, salary_max, skills, limit):
        return to_explore_result(self.search(build_search_body(role, salary_min, salary_max, skills, limit)))
