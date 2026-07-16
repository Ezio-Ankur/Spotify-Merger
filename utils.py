"""Shared utilities: logging setup, retry/backoff decorator, batching."""

from __future__ import annotations

import functools
import logging
import random
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, TypeVar

import spotipy

T = TypeVar("T")

_LOGGER_CONFIGURED = False


def setup_logging(log_dir: Path, level: str = "INFO") -> logging.Logger:
    """Configure application-wide logging to ``<log_dir>/app.log`` and console.

    Args:
        log_dir: Directory in which to write ``app.log``.
        level: Logging level name, e.g. ``"INFO"`` or ``"DEBUG"``.

    Returns:
        The configured root application logger.
    """
    global _LOGGER_CONFIGURED
    logger = logging.getLogger("spotify_merger")

    if _LOGGER_CONFIGURED:
        return logger

    logger.setLevel(getattr(logging, level, logging.INFO))
    log_dir.mkdir(parents=True, exist_ok=True)

    file_formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    )
    console_formatter = logging.Formatter("%(levelname)-8s | %(message)s")

    file_handler = logging.FileHandler(log_dir / "app.log", encoding="utf-8")
    file_handler.setFormatter(file_formatter)
    file_handler.setLevel(logging.DEBUG)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(console_formatter)
    console_handler.setLevel(logging.WARNING)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.propagate = False

    _LOGGER_CONFIGURED = True
    return logger


def get_logger() -> logging.Logger:
    """Return the application's shared logger (must call setup_logging first)."""
    return logging.getLogger("spotify_merger")


def chunked(items: list[T], size: int) -> Iterator[list[T]]:
    """Yield successive chunks of ``size`` items from ``items``.

    Used to satisfy Spotify's 100-item-per-request limits.
    """
    for i in range(0, len(items), size):
        yield items[i : i + size]


class RetryExhaustedError(RuntimeError):
    """Raised when an operation still fails after all retry attempts."""


def retry_with_backoff(
    max_attempts: int = 5,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retry_exceptions: tuple[type[BaseException], ...] = (
        spotipy.exceptions.SpotifyException,
        ConnectionError,
        TimeoutError,
    ),
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator that retries a function with exponential backoff + jitter.

    Honors the ``Retry-After`` header on HTTP 429 responses from Spotipy's
    ``SpotifyException`` when available, otherwise backs off
    exponentially: ``base_delay * 2**attempt`` (capped at ``max_delay``),
    with random jitter to avoid thundering-herd retries.

    Args:
        max_attempts: Maximum number of attempts before giving up.
        base_delay: Initial delay in seconds.
        max_delay: Maximum delay in seconds between attempts.
        retry_exceptions: Exception types that should trigger a retry.

    Raises:
        RetryExhaustedError: If all attempts are exhausted.
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            logger = get_logger()
            last_exc: BaseException | None = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except retry_exceptions as exc:  # noqa: PERF203
                    last_exc = exc
                    if attempt == max_attempts:
                        break

                    delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                    retry_after = getattr(exc, "headers", None)
                    if isinstance(retry_after, dict) and "Retry-After" in retry_after:
                        try:
                            delay = float(retry_after["Retry-After"])
                        except (TypeError, ValueError):
                            pass
                    delay += random.uniform(0, 0.5)

                    logger.warning(
                        "Attempt %d/%d for %s failed (%s). Retrying in %.1fs.",
                        attempt,
                        max_attempts,
                        func.__name__,
                        exc,
                        delay,
                    )
                    time.sleep(delay)

            logger.error(
                "All %d attempts for %s failed: %s", max_attempts, func.__name__, last_exc
            )
            raise RetryExhaustedError(
                f"{func.__name__} failed after {max_attempts} attempts"
            ) from last_exc

        return wrapper

    return decorator


def safe_filename(name: str) -> str:
    """Sanitize a string for safe use as a filename on Windows/macOS/Linux."""
    invalid = '<>:"/\\|?*'
    cleaned = "".join("_" if c in invalid else c for c in name)
    cleaned = cleaned.strip().strip(".")
    return cleaned or "untitled"
