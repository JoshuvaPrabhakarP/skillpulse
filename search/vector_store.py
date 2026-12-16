"""Posting embeddings in Postgres with the pgvector extension (cosine distance, HNSW index)."""
import hashlib
import os
import re

DIM = 384                                  # BAAI/bge-small-en-v1.5, run locally (no serverless embedding model on the Together account)
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
MAX_EMBED_CHARS = 800                      # title plus the opening of the description: its summary, and half the compute of 1,200


def embedding_text(title, description, max_chars=MAX_EMBED_CHARS):
    body = re.sub(r"\s+", " ", description or "").strip()[:max_chars]
    return f"{(title or '').strip()}\n{body}"


def text_hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def to_vector_literal(vec):
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def connect(env=None):
    import psycopg
    env = env or os.environ
    return psycopg.connect(host=env.get("POSTGRES_HOST", "localhost"), port=env.get("POSTGRES_PORT", "5432"),
                           dbname=env["POSTGRES_DB"], user=env["POSTGRES_USER"], password=env["POSTGRES_PASSWORD"])


class VectorStore:
    def __init__(self, conn):
        self.conn = conn

    def ensure_schema(self):
        with self.conn.cursor() as cur:
            cur.execute("create extension if not exists vector")
            cur.execute(f"create table if not exists posting_embeddings (job_id bigint primary key, "
                        f"embedding vector({DIM}) not null, model text not null, text_hash text not null)")
            cur.execute("create index if not exists posting_embeddings_hnsw on posting_embeddings "
                        "using hnsw (embedding vector_cosine_ops)")
        self.conn.commit()

    def hashes(self):
        with self.conn.cursor() as cur:
            cur.execute("select job_id, text_hash from posting_embeddings")
            return dict(cur.fetchall())

    def upsert(self, rows):
        """rows: (job_id, vector, model, text_hash). Re-running replaces, so it is safe to repeat."""
        with self.conn.cursor() as cur:
            cur.executemany(
                "insert into posting_embeddings (job_id, embedding, model, text_hash) values (%s, %s::vector, %s, %s) "
                "on conflict (job_id) do update set embedding = excluded.embedding, model = excluded.model, "
                "text_hash = excluded.text_hash",
                [(j, to_vector_literal(v), m, h) for j, v, m, h in rows])
        self.conn.commit()

    def count(self):
        with self.conn.cursor() as cur:
            cur.execute("select count(*) from posting_embeddings")
            return cur.fetchone()[0]

    def nearest(self, vector, k):
        """(job_id, cosine similarity) for the k closest postings."""
        lit = to_vector_literal(vector)
        with self.conn.cursor() as cur:
            cur.execute("select job_id, 1 - (embedding <=> %s::vector) from posting_embeddings "
                        "order by embedding <=> %s::vector limit %s", (lit, lit, k))
            return [(int(j), float(s)) for j, s in cur.fetchall()]
