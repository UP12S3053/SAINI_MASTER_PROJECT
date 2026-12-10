# -*- coding: utf-8 -*-
"""EDUNEXA-owned application foundation. Not the live port 5001 process."""

__all__ = ["create_app", "load_config"]


def create_app(config=None):
    from .app import create_app as build

    return build(config)


def load_config(environ=None):
    from .config import load_config as read

    return read(environ)
