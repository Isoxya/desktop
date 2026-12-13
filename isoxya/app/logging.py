# -*- coding: utf-8 -*-
"""Application logging with local rotation and secret redaction.

The application keeps one logger hierarchy.  Records are redacted before they
reach disk, and rotation is bounded so a long-running session never fills the
user's state directory.  A logging failure is never allowed to break a run.
"""

import logging
import logging.handlers
import os

from isoxya.app.paths import app_state_dir
from isoxya.secrets import redact_text

DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_LOG_MAX_BYTES = 2_000_000
DEFAULT_LOG_RETAIN_FILES = 5
LOGGER_NAME = "isoxya"


class RedactingFormatter(logging.Formatter):
    """Format a record, then redact the final text (including tracebacks)."""

    def format(self, record):
        text = super().format(record)
        try:
            return redact_text(text)
        except Exception:
            return text


def log_dir():
    override = os.environ.get("ISOXYA_LOG_DIR", "").strip()
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(app_state_dir(), "logs")


def log_file():
    return os.path.join(log_dir(), "isoxya.log")


def configure_logging(level=DEFAULT_LOG_LEVEL, max_bytes=DEFAULT_LOG_MAX_BYTES,
                      retain_files=DEFAULT_LOG_RETAIN_FILES, path=None):
    """Configure the application logger once.

    Calling it again replaces the handlers, which keeps tests and a settings
    change deterministic.  A failure to create the log file leaves logging
    unconfigured rather than raising into application startup.
    """
    logger = logging.getLogger(LOGGER_NAME)
    try:
        value = getattr(logging, str(level or "").upper(),
                        logging.INFO)
    except Exception:
        value = logging.INFO
    logger.setLevel(value)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass
    destination = path or log_file()
    try:
        os.makedirs(os.path.dirname(os.path.abspath(destination)),
                    exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            destination,
            maxBytes=max(1024, int(max_bytes or DEFAULT_LOG_MAX_BYTES)),
            backupCount=max(1, int(retain_files or DEFAULT_LOG_RETAIN_FILES)),
            encoding="utf-8",
        )
        handler.setFormatter(RedactingFormatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
    except Exception:
        logger.addHandler(logging.NullHandler())
    return logger


def get_logger(name=None):
    if not name:
        return logging.getLogger(LOGGER_NAME)
    if name == LOGGER_NAME or str(name).startswith(LOGGER_NAME + "."):
        return logging.getLogger(name)
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


LOG = get_logger("app")
