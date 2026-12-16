"""Minimal load tester (stdlib only): python -m api.loadtest --requests 2000 --concurrency 20"""
import argparse
import json
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROLE_SLUGS = ["data-engineering", "software-engineering", "devops-cloud-sre", "data-science", "security",
              "machine-learning-ai", "healthcare", "sales"]


def paths():
    yield "/roles"
    for slug in ROLE_SLUGS:
        yield f"/roles/{slug}/functions?limit=10"
        yield f"/roles/{slug}/companies?limit=10"


def timed_get(url):
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        status = e.code
    return (time.perf_counter() - t0) * 1000, status


def percentile(sorted_ms, p):
    return sorted_ms[min(len(sorted_ms) - 1, int(round(p / 100 * len(sorted_ms) + 0.5)) - 1)]


def run(base, requests, concurrency):
    cycle = list(paths())
    urls = [base + cycle[i % len(cycle)] for i in range(requests)]
    t0 = time.perf_counter()
    with ThreadPoolExecutor(concurrency) as ex:
        results = list(ex.map(timed_get, urls))
    wall = time.perf_counter() - t0
    ms = sorted(r[0] for r in results)
    ok = sum(1 for _, s in results if s == 200)
    return dict(requests=requests, concurrency=concurrency, ok=ok, errors=requests - ok,
                rps=round(requests / wall, 1), p50_ms=round(statistics.median(ms), 1),
                p95_ms=round(percentile(ms, 95), 1), p99_ms=round(percentile(ms, 99), 1), max_ms=round(ms[-1], 1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--requests", type=int, default=1000)
    ap.add_argument("--concurrency", type=int, default=10)
    a = ap.parse_args()
    print(json.dumps(run(a.base, a.requests, a.concurrency)))
