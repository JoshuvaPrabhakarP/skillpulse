from spark.lake import upsert_delta


def rows(spark, data):
    return spark.createDataFrame(data, "id long, part string, val string")


def test_first_write_creates_partitioned_table(spark, tmp_path):
    p = str(tmp_path / "t")
    upsert_delta(spark, rows(spark, [(1, "a", "x"), (2, "b", "y")]), p, keys=["id"], partition_by=["part"])
    assert spark.read.format("delta").load(p).count() == 2
    assert {f.name for f in (tmp_path / "t").iterdir() if f.name.startswith("part=")} == {"part=a", "part=b"}


def test_rerunning_same_batch_is_idempotent(spark, tmp_path):
    p = str(tmp_path / "t")
    batch = rows(spark, [(1, "a", "x"), (2, "b", "y")])
    for _ in range(3):
        upsert_delta(spark, batch, p, keys=["id"], partition_by=["part"])
    assert spark.read.format("delta").load(p).count() == 2


def test_upsert_updates_existing_keys(spark, tmp_path):
    p = str(tmp_path / "t")
    upsert_delta(spark, rows(spark, [(1, "a", "old")]), p, keys=["id"], partition_by=["part"])
    upsert_delta(spark, rows(spark, [(1, "a", "new"), (3, "a", "z")]), p, keys=["id"], partition_by=["part"])
    got = {r.id: r.val for r in spark.read.format("delta").load(p).collect()}
    assert got == {1: "new", 3: "z"}


def test_insert_only_mode_never_overwrites(spark, tmp_path):
    p = str(tmp_path / "t")
    upsert_delta(spark, rows(spark, [(1, "a", "first")]), p, keys=["id"], update=False)
    upsert_delta(spark, rows(spark, [(1, "a", "second"), (2, "a", "n")]), p, keys=["id"], update=False)
    got = {r.id: r.val for r in spark.read.format("delta").load(p).collect()}
    assert got == {1: "first", 2: "n"}
