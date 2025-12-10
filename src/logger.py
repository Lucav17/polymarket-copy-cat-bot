"""Structured logging configuration for the Polymarket Copy Cat Bot."""

import logging
import sys
from typing import Any

import structlog

from src.config import LogLevel, load_settings


def setup_logging(log_level: LogLevel = LogLevel.INFO) -> structlog.BoundLogger:
    """Configure structured logging for the application.

    Args:
        log_level: The logging level to use.

    Returns:
        Configured structlog logger.
    """
    # Set up standard logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, log_level.value),
    )

    # Configure structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(colors=True),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.value)
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    return structlog.get_logger()


def get_logger(name: str = "copycat") -> structlog.BoundLogger:
    """Get a logger instance with the given name.

    Args:
        name: Logger name for context.

    Returns:
        Bound logger instance.
    """
    return structlog.get_logger(name)


class LoggerMixin:
    """Mixin class to add logging capability to any class."""

    @property
    def logger(self) -> structlog.BoundLogger:
        """Get logger bound to this class."""
        if not hasattr(self, "_logger"):
            self._logger = get_logger(self.__class__.__name__)
        return self._logger

    def log_trade(
        self,
        action: str,
        token_id: str,
        side: str,
        size: float,
        price: float,
        **kwargs: Any
    ) -> None:
        """Log a trade action with consistent formatting.

        Args:
            action: The action being performed (e.g., "detected", "copying", "executed").
            token_id: The token ID being traded.
            side: BUY or SELL.
            size: Trade size.
            price: Trade price.
            **kwargs: Additional context to log.
        """
        self.logger.info(
            f"Trade {action}",
            token_id=token_id[:16] + "..." if len(token_id) > 16 else token_id,
            side=side,
            size=f"{size:.4f}",
            price=f"{price:.4f}",
            **kwargs
        )

    def log_error(self, message: str, error: Exception, **kwargs: Any) -> None:
        """Log an error with exception details.

        Args:
            message: Error message.
            error: The exception that occurred.
            **kwargs: Additional context.
        """
        self.logger.error(
            message,
            error_type=type(error).__name__,
            error_message=str(error),
            **kwargs
        )
