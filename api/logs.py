"""Structured logging: one JSON object per line on stdout, which Kubernetes and Grafana can parse without regexes."""
import json
import logging
import sys
import time

_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record):
        out = dict(ts=time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
                   level=record.levelname, logger=record.name, message=record.getMessage())
        out.update({k: v for k, v in vars(record).items() if k not in _STANDARD})     # fields passed with extra={...}
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def setup_logging(level=logging.INFO):
    """Add the JSON handler to the root logger once; handlers someone else installed (for example a test harness) stay."""
    root = logging.getLogger()
    if not any(isinstance(h.formatter, JsonFormatter) for h in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    root.setLevel(level)
