from __future__ import annotations

import logging
import sys
import threading
from collections import deque
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any


class RingBufferLogHandler(logging.Handler):
    """Thread-safe in-memory log buffer for instant Web UI inspection with zero disk IO."""

    def __init__(self, maxlen: int = 1500) -> None:
        super().__init__()
        self._entries: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._buf_lock = threading.Lock()
        self._seq = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record) if self.formatter else record.getMessage()
            ts = datetime.fromtimestamp(record.created, tz=timezone.utc).astimezone().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
            with self._buf_lock:
                self._seq += 1
                self._entries.append(
                    {
                        "id": self._seq,
                        "ts": ts,
                        "level": record.levelname,
                        "logger": record.name,
                        "message": msg,
                    }
                )
        except Exception:
            self.handleError(record)

    def query(
        self,
        *,
        level: str = "",
        q: str = "",
        limit: int = 300,
    ) -> tuple[list[dict[str, Any]], int]:
        lvl = (level or "").strip().upper()
        needle = (q or "").strip().lower()
        with self._buf_lock:
            snapshot = list(self._entries)

        if lvl and lvl != "ALL":
            if lvl == "ERROR":
                allowed = {"ERROR", "CRITICAL"}
            elif lvl == "WARNING":
                allowed = {"WARNING", "ERROR", "CRITICAL"}
            else:
                allowed = {lvl}
            snapshot = [e for e in snapshot if e["level"] in allowed]

        if needle:
            snapshot = [
                e
                for e in snapshot
                if needle in e["message"].lower() or needle in e["logger"].lower()
            ]

        total = len(snapshot)
        cap = max(1, min(int(limit or 300), 1500))
        # Return newest first so the Web UI shows latest activity at the top immediately
        return list(reversed(snapshot[-cap:])), total

    def clear(self) -> int:
        with self._buf_lock:
            n = len(self._entries)
            self._entries.clear()
            return n


_RING_HANDLER = RingBufferLogHandler(maxlen=1500)
_RING_HANDLER.setFormatter(logging.Formatter("%(message)s"))
_LOG_FILE_PATH: str = ""
_CONFIGURED = False


def _resolve_log_file(database_url: str) -> Path | None:
    raw = (database_url or "").strip()
    if ":memory:" in raw:
        return None
    for prefix in ("sqlite+aiosqlite:///", "sqlite:///"):
        if raw.startswith(prefix):
            db_path = Path(raw[len(prefix) :])
            return db_path.parent / "logs" / "ani_radar.log"
    return Path("./data/logs/ani_radar.log")


def setup_app_logging(database_url: str = "") -> str:
    """Configure structured INFO logging for `app.*` to stdout, rotating log file, and ring buffer."""
    global _CONFIGURED, _LOG_FILE_PATH

    app_logger = logging.getLogger("app")
    app_logger.setLevel(logging.INFO)
    app_logger.propagate = False

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if not _CONFIGURED:
        # 1. Stream handler -> always visible in `docker logs ani-radar`
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setLevel(logging.INFO)
        stream_handler.setFormatter(fmt)
        app_logger.addHandler(stream_handler)

        # 2. In-memory ring buffer -> powers Web UI「运行日志」panel
        _RING_HANDLER.setLevel(logging.INFO)
        app_logger.addHandler(_RING_HANDLER)

        # 3. Rotating file handler -> persists logs in data/logs/ani_radar.log (5MB x 3)
        log_path = _resolve_log_file(database_url)
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                file_handler = RotatingFileHandler(
                    log_path,
                    maxBytes=5 * 1024 * 1024,
                    backupCount=3,
                    encoding="utf-8",
                )
                file_handler.setLevel(logging.INFO)
                file_handler.setFormatter(fmt)
                app_logger.addHandler(file_handler)
                _LOG_FILE_PATH = str(log_path)
            except OSError:
                _LOG_FILE_PATH = ""

        _CONFIGURED = True

    return _LOG_FILE_PATH


def get_recent_logs(
    *,
    level: str = "",
    q: str = "",
    limit: int = 300,
) -> dict[str, Any]:
    items, total = _RING_HANDLER.query(level=level, q=q, limit=limit)
    return {
        "items": items,
        "total": total,
        "log_file": _LOG_FILE_PATH,
    }


def clear_recent_logs() -> int:
    return _RING_HANDLER.clear()
