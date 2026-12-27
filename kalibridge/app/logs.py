"""Structured logging: one JSON object per line, to stderr and to logs/server.jsonl."""

import json
import logging
import sys
from datetime import datetime
from logging.handlers import RotatingFileHandler

from .config import Config


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created).astimezone().isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(config: Config) -> None:
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    handlers = [
        logging.StreamHandler(sys.stderr),
        RotatingFileHandler(config.logs_dir / "server.jsonl", maxBytes=10_000_000, backupCount=5, encoding="utf-8"),
    ]
    for handler in handlers:
        handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=config.log_level, handlers=handlers, force=True)
    # Per-request chatter from the libraries; tool calls have their own audit log.
    for noisy in ("uvicorn.access", "mcp", "httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
