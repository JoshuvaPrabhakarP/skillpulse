"""TTL cache around any repository. Trends change daily, so serving the same answer for a few
minutes saves Snowflake credits and keeps latency flat (and avoids waking a suspended warehouse)."""
import threading
import time


class CachedRepository:
    def __init__(self, repository, ttl_seconds=300, clock=time.monotonic):
        self._repo, self._ttl, self._clock = repository, ttl_seconds, clock
        self._store, self._lock = {}, threading.Lock()
        self.on_result = None            # optional callback(hit: bool), used to count cache hits and misses

    def _get(self, key, load):
        now = self._clock()
        with self._lock:
            hit = self._store.get(key)
            if hit and now - hit[0] < self._ttl:
                if self.on_result:
                    self.on_result(True)
                return hit[1]
        if self.on_result:
            self.on_result(False)
        value = load()  # outside the lock: a slow query must not block cached reads
        with self._lock:
            self._store[key] = (now, value)
        return value

    def roles(self):
        return self._get(("roles",), self._repo.roles)

    def functions(self, role_family, limit):
        return self._get(("functions", role_family, limit), lambda: self._repo.functions(role_family, limit))

    def companies(self, role_family, limit):
        return self._get(("companies", role_family, limit), lambda: self._repo.companies(role_family, limit))

    def explore(self, role, salary_min, salary_max, skills, limit):
        key = ("explore", (role or "").strip().lower(), salary_min, salary_max, tuple(sorted(skills)), limit)
        return self._get(key, lambda: self._repo.explore(role, salary_min, salary_max, skills, limit))
