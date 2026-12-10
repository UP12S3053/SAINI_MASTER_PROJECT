# -*- coding: utf-8 -*-
"""Environment configuration. Secret values are never given defaults."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigurationError
from .services.startup_guard import assert_development_root

TRIAL = "trial"
PRODUCTION = "production"
_FORBIDDEN_LOG_KEYS = frozenset(
    {
        "password",
        "secret",
        "session_secret",
        "trial_password",
        "token",
        "api_key",
        "client_secret",
        "id_token",
        "authorization_code",
        "code_verifier",
    }
)


@dataclass(frozen=True)
class EdunexaConfig:
    root: Path
    environment: str
    trial_password: str
    session_secret: str
    trial_days: int
    marker_path: Path
    question_image_root: Path
    trial_catalog: Path | None = None
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    google_auth_uri: str = ""
    google_token_uri: str = ""
    google_issuer: str = ""
    google_jwks: str = ""
    google_admin_emails: str = ""
    google_network: str = ""

    @property
    def secrets_configured(self) -> bool:
        return bool(self.trial_password) and bool(self.session_secret)


def load_config(environ: dict[str, str] | None = None) -> EdunexaConfig:
    source = os.environ if environ is None else environ
    root_text = source.get("EDUNEXA_ROOT", "").strip()
    if not root_text:
        raise ConfigurationError("EDUNEXA_ROOT is required. There is no default root.")
    environment = source.get("EDUNEXA_ENV", TRIAL).strip().lower()
    if environment not in {TRIAL, PRODUCTION}:
        raise ConfigurationError("EDUNEXA_ENV must be trial or production")
    try:
        trial_days = int(source.get("EDUNEXA_TRIAL_DAYS", "7"))
    except ValueError as exc:
        raise ConfigurationError("EDUNEXA_TRIAL_DAYS must be an integer") from exc
    if trial_days < 1 or trial_days > 365:
        raise ConfigurationError("EDUNEXA_TRIAL_DAYS is out of range")
    root = assert_development_root(Path(root_text))
    catalog_text = source.get("EDUNEXA_TRIAL_CATALOG", "").strip()
    config = EdunexaConfig(
        root=root,
        environment=environment,
        trial_password=source.get("EDUNEXA_TRIAL_PASSWORD", ""),
        session_secret=source.get("EDUNEXA_SESSION_SECRET", ""),
        trial_days=trial_days,
        marker_path=root / "06_CONFIG" / "RUNTIME" / ".edunexa_trial_started_utc",
        question_image_root=root / "06_MEDIA" / "QUESTION_IMAGES",
        trial_catalog=Path(catalog_text) if catalog_text else None,
        google_client_id=source.get("EDUNEXA_GOOGLE_CLIENT_ID", ""),
        google_client_secret=source.get("EDUNEXA_GOOGLE_CLIENT_SECRET", ""),
        google_redirect_uri=source.get("EDUNEXA_GOOGLE_REDIRECT_URI", ""),
        google_auth_uri=source.get("EDUNEXA_GOOGLE_AUTH_URI", ""),
        google_token_uri=source.get("EDUNEXA_GOOGLE_TOKEN_URI", ""),
        google_issuer=source.get("EDUNEXA_GOOGLE_ISSUER", ""),
        google_jwks=source.get("EDUNEXA_GOOGLE_JWKS", ""),
        google_admin_emails=source.get("EDUNEXA_GOOGLE_ADMIN_EMAILS", ""),
        google_network=source.get("EDUNEXA_GOOGLE_NETWORK", ""),
    )
    if environment == PRODUCTION and not config.secrets_configured:
        raise ConfigurationError("production requires a trial password and session secret")
    return config


def public_diagnostics(config: EdunexaConfig) -> dict[str, object]:
    """Return startup facts that are safe to show on an unauthenticated health check.

    Absolute paths stay off this response. Callers that already hold the
    config object can read them directly.
    """
    return {
        "environment": config.environment,
        "secrets_configured": config.secrets_configured,
        "trial_days": config.trial_days,
        "paths_configured": bool(config.root) and bool(config.question_image_root),
    }


def assert_log_safe(fields: dict[str, object]) -> None:
    for key in fields:
        if key.lower() in _FORBIDDEN_LOG_KEYS:
            raise ConfigurationError("log field is not allowed")
