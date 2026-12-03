"""Structured logging with secret redaction and optional JSON output."""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from domogotchi.config.model import LoggingConfig


class SecretFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str] = ()):
        super().__init__()
        self.secrets = [secret for secret in secrets if secret]

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.secrets:
            return True
        message = record.getMessage()
        for secret in self.secrets:
            if secret in message:
                message = message.replace(secret, "<redacted>")
        if message != record.getMessage():
            record.msg = message
            record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if hasattr(record, "context"):
            payload["context"] = record.context
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(
    config: Optional[LoggingConfig] = None,
    *,
    secrets: Iterable[str] = (),
    level_override: Optional[str] = None,
    container: Optional[bool] = None,
) -> None:
    """Configure the root logger.

    ``container`` (default: ``DOMOGOTCHI_CONTAINER=1`` in the environment)
    disables the configured log file so the container logs to stdout/stderr
    only, which Docker captures into the systemd journal; a read-only
    filesystem would otherwise warn about an unwritable /var/log on every
    start.
    """
    if container is None:
        container = os.environ.get("DOMOGOTCHI_CONTAINER") == "1"
    config = config or LoggingConfig()
    level_name = level_override or config.level
    level = getattr(logging, str(level_name).upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
    formatter: logging.Formatter
    if config.format == "json":
        formatter = JsonFormatter()
    else:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)-8s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    secret_filter = SecretFilter(secrets)
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(formatter)
    stream.addFilter(secret_filter)
    root.addHandler(stream)
    if config.file and not container:
        path = Path(config.file)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = logging.handlers.RotatingFileHandler(
                path,
                maxBytes=config.max_bytes,
                backupCount=config.backup_count,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            file_handler.addFilter(secret_filter)
            root.addHandler(file_handler)
        except OSError as exc:
            root.warning("cannot open log file %s: %s", path, exc)
    # Paho's own logger should never emit credentials; keep it quiet unless debug.
    logging.getLogger("paho.mqtt.client").setLevel(max(level, logging.WARNING))
    logging.getLogger("PIL").setLevel(logging.WARNING)


def redact(text: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text
