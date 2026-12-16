"""Raw Delta -> cleaned Delta (typed, deduplicated, partitioned by listed_date)."""
import argparse
import time

from spark.lake import upsert_delta
from spark.raw_ingest import RAW_PATH
from spark.session import get_spark
from spark.transforms import clean_postings, dedupe_latest, parse_raw_postings

CLEANED_PATH = "data/lake/cleaned/postings"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw-path", default=RAW_PATH)
    ap.add_argument("--cleaned-path", default=CLEANED_PATH)
    args = ap.parse_args(argv)

    spark = get_spark("clean")
    t0 = time.monotonic()
    raw = spark.read.format("delta").load(args.raw_path)
    cleaned = dedupe_latest(clean_postings(parse_raw_postings(raw)))
    # upsert on job_id: running twice, or replaying the topic again, leaves one row per posting
    upsert_delta(spark, cleaned, args.cleaned_path, keys=["job_id"], partition_by=["listed_date"])
    out = spark.read.format("delta").load(args.cleaned_path)
    print(f"raw rows={raw.count()} cleaned rows={out.count()} in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    main()
