# Official Airflow + Java + the pinned project requirements, so DAG tasks can run
# the same Spark jobs that run on the host.
FROM apache/airflow:3.4.1

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-jre-headless \
    && rm -rf /var/lib/apt/lists/*

USER airflow
# Named volume mounts here; creating it as `airflow` keeps it writable (Spark's jar cache).
RUN mkdir -p /home/airflow/.ivy2.5.2

COPY requirements.txt /tmp/requirements.txt
# Airflow's constraints stop our extra packages from changing Airflow's own dependencies.
# The constraints file must match the image's Python version, so it is derived, not typed.
RUN PYV="$(python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')" \
    && grep -v '^delta-spark' /tmp/requirements.txt > /tmp/requirements-core.txt \
    && pip install --no-cache-dir -r /tmp/requirements-core.txt \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-${PYV}.txt"
# delta-spark caps importlib_metadata<=8.7.1 but Airflow pins 10.x. Delta only uses it to read
# its own version, so install it without deps (pyspark is already in) and prove it imports.
RUN pip install --no-cache-dir --no-deps "$(grep '^delta-spark' /tmp/requirements.txt)" \
    && python -c "import delta, pyspark; from delta import configure_spark_with_delta_pip; print('delta ok, pyspark', pyspark.__version__)"
