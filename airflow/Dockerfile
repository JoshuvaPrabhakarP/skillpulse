# Official Airflow + Java + the pinned project requirements, so DAG tasks can run
# the same Spark jobs that run on the host.
FROM apache/airflow:3.4.1

USER root
# Java needs a populated trust store to download Spark's connector jars over HTTPS. Two traps here:
# ca-certificates-java is only "recommended", and its install script calls `which`, which this
# base image lacks (it then skips the store with "No JRE found"). debianutils ships it only as
# which.debianutils, so link it. Order matters: `which` first, the JRE second, and the build
# fails if the store ends up empty.
RUN apt-get update \
    && apt-get install -y --no-install-recommends debianutils \
    && ln -sf /usr/bin/which.debianutils /usr/bin/which \
    && apt-get install -y --no-install-recommends default-jre-headless ca-certificates-java \
    && update-ca-certificates -f \
    && rm -rf /var/lib/apt/lists/* \
    && test "$(keytool -list -cacerts -storepass changeit | grep -c trustedCertEntry)" -gt 50

USER airflow
# Spark's jar cache (named volume mounts here). Compose runs containers as the host uid (1000),
# not the image's airflow uid (50000), so the directory must be writable by any uid.
RUN mkdir -p /home/airflow/.ivy2.5.2 && chmod 777 /home/airflow/.ivy2.5.2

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

# dbt lives in its own virtualenv: dbt-core needs pathspec<1.1, which conflicts with Airflow's pins.
COPY requirements-dbt.txt /tmp/requirements-dbt.txt
RUN python -m venv /home/airflow/dbt-venv \
    && /home/airflow/dbt-venv/bin/pip install --no-cache-dir -r /tmp/requirements-dbt.txt \
    && /home/airflow/dbt-venv/bin/dbt --version
