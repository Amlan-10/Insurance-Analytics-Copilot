"""
Structured logging using structlog.
Provides consistent, JSON-friendly logs across the application.
"""
import logging
import sys
import structlog
from backend.utils.config import get_settings


def configure_logging() -> None:
    """Configure structlog with stdlib backend for full compatibility."""
    settings = get_settings()
    is_dev = settings.app_env == "development"

    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)

    # Route structlog through stdlib so add_logger_name works correctly
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
    )

    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    if is_dev:
        processors = shared_processors + [
            structlog.dev.ConsoleRenderer(colors=False)
        ]
    else:
        processors = shared_processors + [
            structlog.processors.dict_tracebacks,
            structlog.processors.JSONRenderer(),
        ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.BoundLogger:
    """Get a named logger instance."""
    return structlog.get_logger(name)


# Configure on import
configure_logging()
