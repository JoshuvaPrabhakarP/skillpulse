"""Replay the LinkedIn postings CSV into a Kafka topic as a live stream."""
import argparse
import csv
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CSV = "data/raw/postings.csv"
DEFAULT_TOPIC = "job_postings"
PARTITIONS = 3

csv.field_size_limit(sys.maxsize)  # descriptions reach 23k chars


@dataclass
class Stats:
    delivered: int = 0
    failed: int = 0


def read_rows(path):
    """Yield one dict per posting. csv handles quoted multi-line descriptions."""
    with open(path, newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)


def row_to_message(row):
    """Key = job_id (same posting -> same partition); value = the raw row as JSON.

    Values stay strings: the raw layer is faithful, typing happens in Spark.
    """
    key = row["job_id"].encode("utf-8")
    value = json.dumps(row, ensure_ascii=False).encode("utf-8")
    return key, value


def replay(rows, producer, topic, rate=0, limit=None,
           clock=time.monotonic, sleep=time.sleep):
    """Publish rows at `rate` msgs/sec (0 = as fast as possible). Returns Stats."""
    stats = Stats()

    def on_delivery(err, _msg):
        if err is None:
            stats.delivered += 1
        else:
            stats.failed += 1

    start = clock()
    for i, row in enumerate(rows):
        if limit is not None and i >= limit:
            break
        if rate > 0:
            # schedule against a fixed start so sleep jitter doesn't accumulate
            wait = start + i / rate - clock()
            if wait > 0:
                sleep(wait)
        key, value = row_to_message(row)
        while True:
            try:
                producer.produce(topic, key=key, value=value, on_delivery=on_delivery)
                break
            except BufferError:
                producer.poll(0.5)  # local queue full: drain, then retry
        producer.poll(0)  # serve delivery callbacks
    producer.flush()
    return stats


def ensure_topic(bootstrap, topic, partitions=PARTITIONS):
    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient({"bootstrap.servers": bootstrap})
    if topic in admin.list_topics(timeout=10).topics:
        return
    for f in admin.create_topics([NewTopic(topic, partitions, 1)]).values():
        f.result()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    ap.add_argument("--topic", default=os.getenv("KAFKA_TOPIC", DEFAULT_TOPIC))
    ap.add_argument("--bootstrap", default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"))
    ap.add_argument("--rate", type=float, default=0, help="msgs/sec, 0 = unthrottled")
    ap.add_argument("--limit", type=int, default=None, help="stop after N postings")
    args = ap.parse_args(argv)

    from confluent_kafka import Producer

    ensure_topic(args.bootstrap, args.topic)
    producer = Producer({
        "bootstrap.servers": args.bootstrap,
        "enable.idempotence": True,  # broker dedupes producer retries; implies acks=all
        "compression.type": "lz4",
        "linger.ms": 20,
    })
    t0 = time.monotonic()
    stats = replay(read_rows(args.csv), producer, args.topic, args.rate, args.limit)
    secs = time.monotonic() - t0
    print(f"delivered={stats.delivered} failed={stats.failed} "
          f"in {secs:.1f}s ({stats.delivered / max(secs, 1e-9):.0f} msg/s)")
    return 1 if stats.failed else 0


if __name__ == "__main__":
    sys.exit(main())
