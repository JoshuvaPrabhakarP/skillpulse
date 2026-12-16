"""One place to build a Delta-enabled SparkSession (local mode)."""
from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

KAFKA_PACKAGE = "org.apache.spark:spark-sql-kafka-0-10_2.13:4.3.0"


def get_spark(app_name, with_kafka=False, shuffle_partitions=8):
    builder = (
        SparkSession.builder.master("local[*]").appName(app_name)
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.sql.session.timeZone", "UTC")  # listed_date must not depend on the host TZ
        .config("spark.sql.shuffle.partitions", str(shuffle_partitions))
        .config("spark.driver.memory", "4g")
        .config("spark.ui.showConsoleProgress", "false")
    )
    spark = configure_spark_with_delta_pip(
        builder, extra_packages=[KAFKA_PACKAGE] if with_kafka else []).getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    return spark
