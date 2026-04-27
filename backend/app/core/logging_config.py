"""Centralised logging configuration.

A single place to tune log format and level. Structured output is kept
simple (plain text with timestamps and request IDs) — swapping to JSON
logs means changing only the `Formatter` used here.
"""
from __future__ import annotations

import logging
import sys


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    # Remove handlers attached by uvicorn so our format wins.
    for handler in list(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root.addHandler(handler)
    root.setLevel(level.upper())

    # Silence a couple of verbose third-party loggers unless we're debugging.
    for noisy in ("sqlalchemy.engine", "asyncpg", "passlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
