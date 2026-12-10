# -*- coding: utf-8 -*-
"""Shared logger. Event names only, never secret or student values."""
from __future__ import annotations

import logging

from .config import assert_log_safe

LOGGER_NAME = "edunexa"


def get_logger() -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def log_event(event: str, **fields: object) -> None:
    assert_log_safe(fields)
    suffix = " ".join(f"{key}={fields[key]}" for key in sorted(fields))
    get_logger().info(event if not suffix else event + " " + suffix)
