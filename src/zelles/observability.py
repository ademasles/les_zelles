"""Logging setup: human-readable by default, JSON lines for production.

A server also keeps a log file in its data folder, so an administrator can send what
explains a failure. The file never takes debug lines: those may quote a value read from a
tender, and a log must not hold tender text.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message"}


class JsonFormatter(logging.Formatter):
    """Format records as one JSON object per line, keeping `extra=` fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        payload.update({k: v for k, v in record.__dict__.items() if k not in _RESERVED})
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


LOG_FILE = "zelles.log"
LOG_FILE_BYTES = 5_000_000
LOG_FILES_KEPT = 5


def configure_logging(
    level: str = "INFO", *, json_output: bool = False, folder: Path | None = None
) -> None:
    """Configure the root logger once; with ``folder``, also keep a rotating file there."""
    handler = logging.StreamHandler(sys.stderr)
    if json_output:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
        )
    root = logging.getLogger()
    for old in root.handlers:
        old.close()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    if folder is not None:
        folder.mkdir(parents=True, exist_ok=True)
        kept = logging.handlers.RotatingFileHandler(
            folder / LOG_FILE,
            maxBytes=LOG_FILE_BYTES,
            backupCount=LOG_FILES_KEPT,
            encoding="utf-8",
        )
        kept.setFormatter(JsonFormatter())
        kept.setLevel(logging.INFO)
        root.addHandler(kept)
    for noisy in ("httpx", "httpcore", "multipart", "alembic.runtime.plugins"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
