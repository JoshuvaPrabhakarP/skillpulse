"""Delta helpers shared by the raw and cleaned jobs."""
from delta.tables import DeltaTable


def upsert_delta(spark, df, path, keys, partition_by=None, update=True):
    """Write df into the Delta table at `path`, keyed on `keys`.

    MERGE (not append) is what makes a re-run safe: the same batch twice leaves
    the same table. update=False is insert-only, used for the immutable raw layer.
    """
    if not DeltaTable.isDeltaTable(spark, path):
        writer = df.write.format("delta")
        if partition_by:
            writer = writer.partitionBy(*partition_by)
        writer.save(path)
        return
    cond = " AND ".join(f"t.{k} = s.{k}" for k in keys)
    merge = DeltaTable.forPath(spark, path).alias("t").merge(df.alias("s"), cond)
    if update:
        merge = merge.whenMatchedUpdateAll()
    merge.whenNotMatchedInsertAll().execute()
