"""Structured logs: one JSON object per line, with the case id and never invoice contents."""

import json
import logging
from datetime import UTC, datetime

FIELDS = ("case_id", "kind", "cause", "error", "step", "status")


class JsonLines(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "message": record.getMessage(),
        }
        line |= {name: getattr(record, name) for name in FIELDS if hasattr(record, name)}
        if record.exc_info:
            # Where it broke, without the error text, which could quote an invoice.
            frame = record.exc_info[2]
            while frame.tb_next:
                frame = frame.tb_next
            line["where"] = f"{frame.tb_frame.f_code.co_filename}:{frame.tb_lineno}"
        return json.dumps(line)


def set_up_logs() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLines())
    log = logging.getLogger("split174")
    log.handlers = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False
