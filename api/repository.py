"""Reads the dbt marts in Snowflake. One lazily-opened connection, guarded by a lock: the
connector's connections are not safe for concurrent use, and the cache keeps traffic low."""
import threading
from decimal import Decimal

from api.settings import snowflake_params

SCHEMA = "SKILLPULSE.ANALYTICS"


def _rows(cursor):
    names = [c[0].lower() for c in cursor.description]
    return [{n: (float(v) if isinstance(v, Decimal) else v) for n, v in zip(names, row)} for row in cursor.fetchall()]


class SnowflakeRepository:
    def __init__(self, params=None):
        self._params, self._conn, self._lock = params, None, threading.Lock()

    def _query(self, sql, args=()):
        import snowflake.connector
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn is None:
                        self._conn = snowflake.connector.connect(**(self._params or snowflake_params()))
                    cur = self._conn.cursor()
                    cur.execute(sql, args)
                    return _rows(cur)
                except Exception:
                    self._conn = None       # stale or dropped connection: reconnect once, then give up
                    if attempt == 2:
                        raise

    def roles(self):
        return self._query(
            f"select role_family, postings, unique_postings, share_of_postings, median_salary_mid, remote_share "
            f"from {SCHEMA}.agg_role_summary order by postings desc")

    def functions(self, role_family, limit):
        return self._query(
            f"select function_code, function_name, postings, pct_of_role_postings from {SCHEMA}.agg_function_by_role "
            f"where role_family = %s order by postings desc limit %s", (role_family, limit))

    def companies(self, role_family, limit):
        return self._query(
            f"select company_id, company_name, postings, unique_postings from {SCHEMA}.agg_company_by_role "
            f"where role_family = %s order by postings desc, company_name limit %s", (role_family, limit))
