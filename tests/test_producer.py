import json

import pytest

from producer.replay import read_rows, replay, row_to_message


class FakeProducer:
    """Stands in for confluent_kafka.Producer; delivers synchronously."""

    def __init__(self, fail_ids=(), buffer_full_times=0):
        self.messages = []
        self.fail_ids = set(fail_ids)
        self.buffer_full_times = buffer_full_times
        self.polls = 0
        self.flushed = False

    def produce(self, topic, key=None, value=None, on_delivery=None):
        if self.buffer_full_times > 0:
            self.buffer_full_times -= 1
            raise BufferError("queue full")
        self.messages.append((topic, key, value))
        if on_delivery:
            err = "boom" if key.decode() in self.fail_ids else None
            on_delivery(err, None)

    def poll(self, timeout=0):
        self.polls += 1

    def flush(self, timeout=None):
        self.flushed = True


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def rows(n):
    return [{"job_id": str(i), "title": f"Job {i}"} for i in range(n)]


def run(rs, producer, **kw):
    clock = FakeClock()
    stats = replay(rs, producer, "t", clock=clock.now, sleep=clock.sleep, **kw)
    return stats, clock


def test_message_key_is_job_id_and_value_is_json_with_all_columns():
    key, value = row_to_message({"job_id": "42", "title": "Données Engineer – café"})
    assert key == b"42"
    assert json.loads(value) == {"job_id": "42", "title": "Données Engineer – café"}


def test_read_rows_handles_multiline_quoted_fields(tmp_path):
    f = tmp_path / "p.csv"
    f.write_text('job_id,description\n1,"line one\nline two, with comma"\n2,plain\n', encoding="utf-8")
    got = list(read_rows(f))
    assert got[0] == {"job_id": "1", "description": "line one\nline two, with comma"}
    assert got[1]["job_id"] == "2"


def test_replay_publishes_every_row_keyed_by_job_id():
    p = FakeProducer()
    stats, _ = run(rows(5), p)
    assert [m[1] for m in p.messages] == [b"0", b"1", b"2", b"3", b"4"]
    assert stats.delivered == 5 and stats.failed == 0
    assert p.flushed


def test_limit_caps_messages():
    p = FakeProducer()
    stats, _ = run(rows(10), p, limit=3)
    assert len(p.messages) == 3 and stats.delivered == 3


def test_rate_paces_messages():
    p = FakeProducer()
    _, clock = run(rows(11), p, rate=10)  # 11 msgs at 10/s -> last one at t=1.0s
    assert clock.t == pytest.approx(1.0)


def test_rate_zero_means_no_sleeping():
    p = FakeProducer()
    _, clock = run(rows(50), p, rate=0)
    assert clock.t == 0


def test_buffer_full_is_retried_not_dropped():
    p = FakeProducer(buffer_full_times=2)
    stats, _ = run(rows(3), p)
    assert stats.delivered == 3
    assert p.polls >= 2  # polled to drain the queue before retrying


def test_delivery_failures_are_counted():
    p = FakeProducer(fail_ids={"1"})
    stats, _ = run(rows(3), p)
    assert stats.delivered == 2 and stats.failed == 1
