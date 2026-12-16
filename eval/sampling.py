"""Draw the stratified 200-posting evaluation sample, reproducibly (same seed, same sample).

python -m eval.sampling  ->  data/eval/sample.jsonl (gitignored: it contains dataset text)
"""
import hashlib
import json
import sys
from pathlib import Path

SEED = 20261216
SAMPLE_PATH = "data/eval/sample.jsonl"
POOL_PER_FAMILY = 80   # candidates pulled per family; the largest quota is 46

TECH = ["Machine Learning / AI", "Data Engineering", "Data Science", "Data Analytics / BI",
        "DevOps / Cloud / SRE", "Security", "QA / Test Automation", "Software Engineering"]
NON_TECH = ["Healthcare", "Sales", "Customer Service", "Retail & Food Service",
            "Management & Operations", "Finance & Accounting", "Trades & Logistics"]
# 112 tech + 42 non-tech + 46 'Other': tech roles are the product's focus, but the extractor
# must also hold up on the 90%+ of postings that are not tech.
QUOTAS = {**{f: 14 for f in TECH}, **{f: 6 for f in NON_TECH}, "Other": 46}
DEV_SHARE = 0.25


def _rank(seed, tag, job_id):
    return hashlib.sha256(f"{seed}:{tag}:{job_id}".encode()).hexdigest()


def select_sample(pool, quotas, seed, exclude=()):
    by_family = {}
    for r in pool:
        if r["job_id"] not in exclude:
            by_family.setdefault(r["role_family"], []).append(r)
    chosen = []
    for family, quota in quotas.items():
        candidates = sorted(by_family.get(family, []), key=lambda r: _rank(seed, "pick", r["job_id"]))
        if len(candidates) < quota:
            raise ValueError(f"'{family}' needs {quota} postings but the pool has {len(candidates)}")
        chosen += candidates[:quota]
    return sorted(chosen, key=lambda r: _rank(seed, "order", r["job_id"]))


def assign_split(chosen, seed=SEED):
    """job_id -> 'dev' | 'test'. About 25% dev overall (largest-remainder), every family in both."""
    by_family = {}
    for r in chosen:
        by_family.setdefault(r["role_family"], []).append(r["job_id"])
    families = list(by_family)
    base = {f: len(by_family[f]) // 4 for f in families}
    spare = round(len(chosen) * DEV_SHARE) - sum(base.values())
    canonical = {f: i for i, f in enumerate(QUOTAS)}   # fixed order: ties must not depend on input order
    for f in sorted(families, key=lambda f: (-(len(by_family[f]) % 4), canonical.get(f, len(canonical)), f))[:max(spare, 0)]:
        base[f] += 1
    split = {}
    for f, ids in by_family.items():
        ordered = sorted(ids, key=lambda j: _rank(seed, "split", j))
        for i, job_id in enumerate(ordered):
            split[job_id] = "dev" if i < max(base[f], 1) else "test"
    return split


def _env():
    return dict(line.rstrip("\n").split("=", 1) for line in open(".env") if "=" in line and not line.startswith("#"))


def fetch_pool(conn, per_family=POOL_PER_FAMILY):
    cur = conn.cursor()
    cur.execute(f"""
        select p.job_id, p.title, p.company_name, p.location, p.description, f.role_family
        from SKILLPULSE.RAW.POSTINGS p join SKILLPULSE.ANALYTICS.fact_postings f on f.job_id = p.job_id
        where not f.is_repost and p.has_description and length(p.description) between 600 and 8000
        qualify row_number() over (partition by f.role_family order by hash(p.job_id)) <= {per_family}""")
    names = [c[0].lower() for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def main(path=SAMPLE_PATH):
    import snowflake.connector
    from api.settings import snowflake_params

    with snowflake.connector.connect(**snowflake_params(_env())) as conn:
        pool = fetch_pool(conn)
    chosen = select_sample(pool, QUOTAS, SEED)
    split = assign_split(chosen)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for r in chosen:
            f.write(json.dumps({**r, "job_id": int(r["job_id"]), "split": split[r["job_id"]]}, ensure_ascii=False) + "\n")
    dev = sum(1 for r in chosen if split[r["job_id"]] == "dev")
    print(f"wrote {len(chosen)} postings to {path}: {dev} dev, {len(chosen) - dev} test")


if __name__ == "__main__":
    sys.exit(main())
