-- Airflow keeps its metadata in its own database, apart from application data.
-- Runs only when the Postgres volume is first created.
CREATE DATABASE airflow;
