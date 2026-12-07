"""Logging filters for the production Uvicorn configuration."""
import logging


class BelowWarning(logging.Filter):
    """Send INFO/DEBUG records to stdout, leaving warnings and errors on stderr."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno < logging.WARNING
