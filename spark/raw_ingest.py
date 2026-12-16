"""Kafka topic -> raw Delta table. Incremental and re-runnable.

Raw = exactly what came off the wire plus its Kafka position; no parsing, no cleaning.
"""
import argparse
import json
import os
import time
from datetime import date

from delta.tables import DeltaTable
from pyspark.sql import functions as F

from spark.lake import upsert_delta
from spark.session import get_spark

RAW_PATH = "data/lake/raw/postings"


def kafka_to_raw(kafka_df, ingest_date):
    return kafka_df.select(
        F.col("key").cast("string").alias("job_id"),
        F.col("value").cast("string").alias("value_json"),
        F.col("partition").alias("kafka_partition"),
        F.col("offset").alias("kafka_offset"),
        F.col("timestamp").alias("kafka_timestamp"),
        F.lit(ingest_date).cast("date").alias("ingest_date"),
    )


def starting_offsets(spark, raw_path, topic, partitions):
    """Resume just after the highest offset already stored; 'earliest' on first run."""
    if not DeltaTable.isDeltaTable(spark, raw_path):
        return "earliest"
    seen = {r.kafka_partition: r.m for r in
            spark.read.format("delta").load(raw_path).groupBy("kafka_partition")
            .agg(F.max("kafka_offset").alias("m")).collect()}
    return json.dumps({topic: {str(p): (seen[p] + 1 if p in seen else -2) for p in range(partitions)}})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw-path", default=RAW_PATH)
    ap.add_argument("--topic", default=os.getenv("KAFKA_TOPIC", "job_postings"))
    ap.add_argument("--bootstrap", default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"))
    ap.add_argument("--partitions", type=int, default=3)
    args = ap.parse_args(argv)

    spark = get_spark("raw_ingest", with_kafka=True)
    t0 = time.monotonic()
    kafka_df = (spark.read.format("kafka")
                .option("kafka.bootstrap.servers", args.bootstrap)
                .option("subscribe", args.topic)
                .option("startingOffsets", starting_offsets(spark, args.raw_path, args.topic, args.partitions))
                .option("endingOffsets", "latest")
                .load())
    # insert-only on (partition, offset): re-reading the same offsets can never duplicate a row
    upsert_delta(spark, kafka_to_raw(kafka_df, date.today()), args.raw_path,
                 keys=["kafka_partition", "kafka_offset"], partition_by=["ingest_date"], update=False)
    total = spark.read.format("delta").load(args.raw_path).count()
    print(f"raw rows={total} in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    main()
