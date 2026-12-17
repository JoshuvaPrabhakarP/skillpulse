import json
import logging

from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry

from api.logs import JsonFormatter
from api.main import create_app


def record(msg="hello", **extra):
    r = logging.LogRecord("api.access", logging.INFO, __file__, 1, msg, None, None)
    for k, v in extra.items():
        setattr(r, k, v)
    return r


def test_a_log_line_is_one_json_object_with_time_level_logger_message_and_extra_fields():
    line = JsonFormatter().format(record("request", route="/roles", status=200, duration_ms=12.5))
    d = json.loads(line)
    assert d["message"] == "request" and d["level"] == "INFO" and d["logger"] == "api.access"
    assert d["route"] == "/roles" and d["status"] == 200 and d["duration_ms"] == 12.5 and "ts" in d
    assert "\n" not in line


def test_exceptions_are_included_without_breaking_the_one_line_format():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        r = logging.LogRecord("x", logging.ERROR, __file__, 1, "failed", None, sys.exc_info())
    d = json.loads(JsonFormatter().format(r))
    assert "ValueError: boom" in d["exception"]


class Repo:
    def roles(self): return []


def test_every_request_is_logged_with_its_route_template_status_and_duration_but_not_the_visitor(caplog):
    app = create_app(repository=Repo(), metrics_registry=CollectorRegistry())
    with caplog.at_level(logging.INFO, logger="api.access"):
        TestClient(app).get("/roles")
    rec = next(r for r in caplog.records if r.name == "api.access")
    assert (rec.method, rec.route, rec.status) == ("GET", "/roles", 200) and rec.duration_ms >= 0
    assert not any(hasattr(rec, a) for a in ("client", "client_ip", "ip", "remote_addr", "user_agent"))
