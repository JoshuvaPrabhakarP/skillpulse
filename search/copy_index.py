"""Copy the postings index from one Elasticsearch to another (for example local to the cloud cluster, through a
kubectl port-forward), so the deployment never needs warehouse credentials.

python -m search.copy_index --to http://localhost:9201 [--from http://localhost:9200] [--recreate]
"""
import argparse
import sys
import time

from search.es import ElasticClient


def copy_index(source, dest, recreate=False, batch=500, progress=None):
    dest.create_index(recreate=recreate)
    total = 0
    for docs in source.scan(batch=batch):
        total += dest.bulk(docs)
        if progress:
            progress(total)
    dest.refresh()
    return total


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from", dest="src", default="http://localhost:9200")
    ap.add_argument("--to", dest="dst", required=True)
    ap.add_argument("--recreate", action="store_true", help="drop and rebuild the destination index first")
    args = ap.parse_args(argv)
    src, dst = ElasticClient(args.src, timeout=300), ElasticClient(args.dst, timeout=300)
    t0 = time.monotonic()
    n = copy_index(src, dst, recreate=args.recreate, progress=lambda t: print(f"  copied {t}", flush=True) if t % 10000 < 500 else None)
    print(f"copied {n} postings in {time.monotonic() - t0:.0f}s; destination now holds {dst.count()}")


if __name__ == "__main__":
    sys.exit(main())
