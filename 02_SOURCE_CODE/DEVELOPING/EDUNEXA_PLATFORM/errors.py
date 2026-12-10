# -*- coding: utf-8 -*-
"""Errors for the EDUNEXA-owned application foundation."""


class EdunexaError(Exception):
    """Base error. Messages must not contain secrets or student fields."""


class ConfigurationError(EdunexaError):
    """Required configuration is missing or inconsistent."""


class AuthorizationError(EdunexaError):
    """The caller is not allowed to perform the action."""


class PathRefusal(EdunexaError):
    """A path escaped the EDUNEXA root or the configured asset root."""


class ValidationError(EdunexaError):
    """The submitted fields are not acceptable."""


class ConflictError(EdunexaError):
    """The record already exists. Nothing was overwritten."""
