"""Embed every non-repost posting locally and store the vectors in Postgres (pgvector).

python -m search.embed_postings [--limit N]

Resumable and idempotent: a posting is only re-embedded when its text changed (hash comparison).
"""
import argparse
import sys
import time

from eval.run_eval import _env
from search.local_embedder import LocalEmbedder
from search.vector_store import EMBED_MODEL, VectorStore, connect, embedding_text, text_hash

CHUNK = 256
SQL = """select f.job_id, f.title, p.description from SKILLPULSE.ANALYTICS.fact_postings f
         join SKILLPULSE.RAW.POSTINGS p on p.job_id = f.job_id where not f.is_repost order by f.job_id"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int)
    args = ap.parse_args(argv)
    env = _env()

    import snowflake.connector
    from api.settings import snowflake_params

    store = VectorStore(connect(env))
    store.ensure_schema()
    existing = store.hashes()
    with snowflake.connector.connect(**snowflake_params(env)) as conn:
        cur = conn.cursor()
        cur.execute(SQL)
        rows = cur.fetchall()
    todo = []
    for job_id, title, description in rows:
        text = embedding_text(title, description)
        h = text_hash(text)
        if existing.get(int(job_id)) != h:
            todo.append((int(job_id), text, h))
    print(f"{len(rows)} postings: {len(rows) - len(todo)} already embedded, {len(todo)} need embedding", flush=True)
    todo = todo[: args.limit]

    embedder, t0 = LocalEmbedder(), time.monotonic()
    for i in range(0, len(todo), CHUNK):
        part = todo[i:i + CHUNK]
        vectors = embedder.embed_documents([t for _, t, _ in part])
        store.upsert([(j, v, EMBED_MODEL, h) for (j, _, h), v in zip(part, vectors)])
        done = i + len(part)
        print(f"  {done}/{len(todo)}  {done / (time.monotonic() - t0):.0f}/s", flush=True)
    print(f"embedded {len(todo)} postings in {time.monotonic() - t0:.0f}s; table holds {store.count()} vectors")


if __name__ == "__main__":
    sys.exit(main())
