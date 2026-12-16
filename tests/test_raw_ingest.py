from datetime import date

from spark.raw_ingest import kafka_to_raw, starting_offsets


def test_kafka_to_raw_keeps_key_payload_and_position(spark):
    kdf = spark.createDataFrame(
        [(b"42", b'{"job_id": "42"}', "job_postings", 1, 7, __import__("datetime").datetime(2026, 12, 15))],
        "key binary, value binary, topic string, partition int, offset long, timestamp timestamp")
    r = kafka_to_raw(kdf, date(2026, 12, 15)).collect()[0]
    assert (r.job_id, r.value_json, r.kafka_partition, r.kafka_offset) == ("42", '{"job_id": "42"}', 1, 7)
    assert r.ingest_date == date(2026, 12, 15)


def test_starting_offsets_earliest_when_no_table(spark, tmp_path):
    assert starting_offsets(spark, str(tmp_path / "missing"), "job_postings", partitions=3) == "earliest"


def test_starting_offsets_resume_after_max_stored_offset(spark, tmp_path):
    from spark.lake import upsert_delta
    p = str(tmp_path / "raw")
    df = spark.createDataFrame([("1", "{}", 0, 9), ("2", "{}", 0, 10), ("3", "{}", 1, 4)],
                               "job_id string, value_json string, kafka_partition int, kafka_offset long")
    upsert_delta(spark, df, p, keys=["kafka_partition", "kafka_offset"], update=False)
    import json
    got = json.loads(starting_offsets(spark, p, "job_postings", partitions=3))
    assert got == {"job_postings": {"0": 11, "1": 5, "2": -2}}  # -2 = earliest for a partition not seen yet
