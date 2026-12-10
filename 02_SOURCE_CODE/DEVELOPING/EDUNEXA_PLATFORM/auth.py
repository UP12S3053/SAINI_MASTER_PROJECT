# -*- coding: utf-8 -*-
"""Teacher-trial authentication and the trial clock.

The clock writes only the marker path it is given. It does not know the
legacy wizard marker.
"""
from __future__ import annotations

import hmac
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .errors import AuthorizationError, ConfigurationError


def passwords_match(expected: str, presented: str) -> bool:
    if not expected or not presented:
        return False
    return hmac.compare_digest(expected, presented)


def read_or_create_marker(path: Path, now: datetime | None = None) -> datetime:
    """Return the existing marker, or create it once with an exclusive write."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise ConfigurationError("trial clock requires a timezone-aware time")
    if path.exists():
        return _parse_marker(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = moment.isoformat()
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        return _parse_marker(path)
    return moment


def _parse_marker(path: Path) -> datetime:
    """Read a marker without returning its contents in an error."""
    try:
        text = path.read_text(encoding="utf-8").strip()
        parsed = datetime.fromisoformat(text)
    except (OSError, ValueError) as exc:
        raise ConfigurationError("trial clock is unreadable") from exc
    if parsed.tzinfo is None:
        raise ConfigurationError("trial clock is unreadable")
    return parsed


def trial_expired(started: datetime, *, now: datetime, days: int) -> bool:
    if started.tzinfo is None or now.tzinfo is None:
        raise ConfigurationError("trial clock requires timezone-aware times")
    return now >= started + timedelta(days=days)


def require_teacher(session: dict[str, object]) -> None:
    if session.get("edunexa_teacher") is not True:
        raise AuthorizationError("teacher session required")


def require_school(session: dict[str, object]) -> str:
    code = session.get("edunexa_school")
    if not isinstance(code, str) or not code:
        raise AuthorizationError("school session required")
    return code


def new_session_token() -> str:
    return secrets.token_hex(16)


def tokens_match(expected: object, presented: object) -> bool:
    if not isinstance(expected, str) or not isinstance(presented, str):
        return False
    if not expected or len(expected) != len(presented):
        return False
    return hmac.compare_digest(expected, presented)


def require_csrf(session: dict[str, object], presented: str, *, key: str = "edunexa_csrf") -> None:
    if not tokens_match(session.get(key), presented):
        raise AuthorizationError("security token expired")


def begin_teacher_session(session: dict[str, object]) -> None:
    """Start a teacher session and drop any customer or school session."""
    session.clear()
    session["edunexa_actor"] = "teacher"
    session["edunexa_teacher"] = True
    session["edunexa_session_id"] = new_session_token()
    session["edunexa_csrf"] = new_session_token()
    session.permanent = False


def begin_school_session(session: dict[str, object], school_code: str) -> str:
    """Start a password school session and drop any teacher or customer session."""
    token = new_session_token()
    session.clear()
    session["edunexa_actor"] = "school"
    session["edunexa_school"] = school_code
    session["edunexa_school_csrf"] = token
    session.permanent = False
    return token


def begin_admin_session(session: dict[str, object]) -> str:
    """Start an admin session and drop every customer, school, and teacher key."""
    csrf = new_session_token()
    session.clear()
    session["edunexa_actor"] = "admin"
    session["edunexa_admin"] = True
    session["edunexa_session_id"] = new_session_token()
    session["edunexa_admin_csrf"] = csrf
    session.permanent = False
    return csrf


def require_admin(session: dict[str, object]) -> None:
    if session.get("edunexa_actor") != "admin" or session.get("edunexa_admin") is not True:
        raise AuthorizationError("admin session required")


def begin_customer_session(session: dict[str, object], school_code: str) -> str:
    """Start a permanent-link customer session. This is not a teacher or admin session."""
    token = new_session_token()
    session.clear()
    session["edunexa_actor"] = "customer"
    session["edunexa_customer"] = school_code
    session["edunexa_school"] = school_code
    session["edunexa_school_csrf"] = token
    session.permanent = False
    return token
