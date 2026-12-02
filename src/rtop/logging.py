"""Queued structured logging with platform-specific rotating log files."""

from __future__ import annotations

import logging
import logging.handlers
import queue
import sys
from typing import TYPE_CHECKING, cast

import structlog
from platformdirs import user_log_path, user_state_path

if TYPE_CHECKING:
    from pathlib import Path

MAX_LOG_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 3

_logger = logging.getLogger("rtop")
_queue_handler: logging.handlers.QueueHandler | None = None
_listener: logging.handlers.QueueListener | None = None
_file_handler: logging.handlers.RotatingFileHandler | None = None


def log_directory(platform: str | None = None) -> Path:
    """Return the platform log path, using application state storage off macOS."""
    current_platform = sys.platform if platform is None else platform
    if current_platform == "darwin":
        return user_log_path("rtop")
    return user_state_path("rtop")


def init_logging() -> structlog.stdlib.BoundLogger:
    """Start queued JSON logging and return the application logger."""
    global _queue_handler, _listener, _file_handler
    if _listener is not None:
        shutdown_logging()

    directory = log_directory()
    directory.mkdir(parents=True, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        directory / "rtop.log",
        maxBytes=MAX_LOG_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
    queue_handler = logging.handlers.QueueHandler(log_queue)
    queue_handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                structlog.processors.JSONRenderer(),
            ],
            foreign_pre_chain=[
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.processors.TimeStamper(fmt="iso", utc=True),
                structlog.processors.format_exc_info,
            ],
        )
    )
    listener = logging.handlers.QueueListener(
        log_queue, file_handler, respect_handler_level=True
    )

    _logger.setLevel(logging.INFO)
    _logger.addHandler(queue_handler)
    _logger.propagate = False
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    listener.start()

    _queue_handler = queue_handler
    _listener = listener
    _file_handler = file_handler
    return get_logger()


def get_logger() -> structlog.stdlib.BoundLogger:
    """Return the application logger for composition and Textual error handling."""
    return cast("structlog.stdlib.BoundLogger", structlog.get_logger("rtop"))


def shutdown_logging() -> None:
    """Drain queued records and close the rotating file handler."""
    global _queue_handler, _listener, _file_handler
    if _listener is None or _queue_handler is None or _file_handler is None:
        return

    _logger.removeHandler(_queue_handler)
    try:
        _listener.stop()
    finally:
        _file_handler.flush()
        _file_handler.close()
        _queue_handler = None
        _listener = None
        _file_handler = None
