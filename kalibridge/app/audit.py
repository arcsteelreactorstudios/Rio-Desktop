"""Audit log: every tool call, kept in memory for the dashboard and in data/audit.jsonl."""

import json
import logging
import time
from collections import deque
from logging.handlers import RotatingFileHandler
from typing import Any

from fastmcp.server.dependencies import get_http_headers
from fastmcp.server.middleware import Middleware, MiddlewareContext

from .config import Config
from .session_manager import now

ARGUMENT_CHARS = 2000


def _shorten(value: Any) -> Any:
    if isinstance(value, str) and len(value) > ARGUMENT_CHARS:
        return f"{value[:ARGUMENT_CHARS]}... [{len(value)} characters]"
    if isinstance(value, dict):
        return {k: _shorten(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shorten(v) for v in value[:100]]
    return value


class AuditLog(Middleware):
    def __init__(self, config: Config, keep: int = 500) -> None:
        config.data_dir.mkdir(parents=True, exist_ok=True)
        path = config.data_dir / "audit.jsonl"
        self.recent: deque[dict[str, Any]] = deque(maxlen=keep)
        if path.exists():
            with path.open(encoding="utf-8") as f:
                for line in deque(f, maxlen=keep):
                    try:
                        self.recent.append(json.loads(line))
                    except ValueError:
                        pass  # a line cut short by a crash
        handler = RotatingFileHandler(path, maxBytes=10_000_000, backupCount=5, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        self._file = logging.getLogger("kalibridge.audit")
        self._file.propagate = False
        self._file.setLevel(logging.INFO)
        self._file.handlers = [handler]

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        started = time.monotonic()
        entry: dict[str, Any] = {
            "time": now(),
            "tool": context.message.name,
            "arguments": _shorten(context.message.arguments or {}),
            "client": get_http_headers().get("user-agent", "unknown"),
        }
        try:
            result = await call_next(context)
        except BaseException as error:
            self._record(entry, started, ok=False, error=str(error) or type(error).__name__)
            raise
        content = result.structured_content or {}
        outcome = {k: content[k] for k in ("status", "exit_code", "session_id") if content.get(k) is not None}
        self._record(entry, started, ok=True, **outcome)
        return result

    def _record(self, entry: dict[str, Any], started: float, **outcome: Any) -> None:
        entry.update(duration_ms=round((time.monotonic() - started) * 1000), **outcome)
        self.recent.append(entry)
        self._file.info(json.dumps(entry, ensure_ascii=False, default=str))
