"""Per-client token bucket: a burst is allowed, then requests refill at a steady rate."""
import threading
import time


class TokenBucketLimiter:
    def __init__(self, rate_per_sec, burst, clock=time.monotonic, sweep_every=60.0):
        self.rate, self.burst, self._clock = rate_per_sec, burst, clock
        self._buckets = {}              # client -> (tokens, last_seen)
        self._sweep_every, self._last_sweep = sweep_every, clock()
        self._lock = threading.Lock()

    def allow(self, client):
        """Returns (allowed, seconds_until_next_token). Spends one token when allowed."""
        with self._lock:
            now = self._clock()
            self._sweep(now)
            tokens, last = self._buckets.get(client, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens >= 1:
                self._buckets[client] = (tokens - 1, now)
                return True, 0.0
            self._buckets[client] = (tokens, now)
            return False, (1 - tokens) / self.rate

    def _sweep(self, now):
        # A bucket idle long enough to be full again is the same as a new client: drop it,
        # so the table cannot grow without bound.
        if now - self._last_sweep < self._sweep_every:
            return
        full_after = self.burst / self.rate
        self._buckets = {c: (t, seen) for c, (t, seen) in self._buckets.items() if now - seen < full_after}
        self._last_sweep = now

    def tracked_clients(self):
        return len(self._buckets)
