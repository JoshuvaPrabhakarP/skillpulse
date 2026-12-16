import pytest

from api.ratelimit import TokenBucketLimiter


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(rate=1.0, burst=3):
    c = Clock()
    return TokenBucketLimiter(rate_per_sec=rate, burst=burst, clock=c), c


def test_allows_a_burst_then_blocks():
    lim, _ = make(burst=3)
    assert [lim.allow("a")[0] for _ in range(4)] == [True, True, True, False]


def test_refills_over_time_at_the_configured_rate():
    lim, clock = make(rate=2.0, burst=2)
    lim.allow("a"); lim.allow("a")
    assert lim.allow("a")[0] is False
    clock.t += 0.5                      # 0.5s * 2/s = 1 token
    assert lim.allow("a")[0] is True
    assert lim.allow("a")[0] is False


def test_never_refills_beyond_the_burst():
    lim, clock = make(rate=10.0, burst=2)
    clock.t += 1000
    assert [lim.allow("a")[0] for _ in range(3)] == [True, True, False]


def test_clients_are_limited_independently():
    lim, _ = make(burst=1)
    assert lim.allow("a")[0] and lim.allow("b")[0]
    assert not lim.allow("a")[0] and not lim.allow("b")[0]


def test_retry_after_says_when_the_next_token_arrives():
    lim, clock = make(rate=0.5, burst=1)    # one token every 2s
    lim.allow("a")
    allowed, retry_after = lim.allow("a")
    assert allowed is False and retry_after == pytest.approx(2.0)
    clock.t += 1.5
    assert lim.allow("a")[1] == pytest.approx(0.5)


def test_idle_clients_are_evicted_so_memory_stays_bounded():
    lim, clock = make(rate=1.0, burst=1)
    for i in range(50):
        lim.allow(f"client{i}")
    clock.t += 3600
    lim.allow("fresh")
    assert lim.tracked_clients() == 1
