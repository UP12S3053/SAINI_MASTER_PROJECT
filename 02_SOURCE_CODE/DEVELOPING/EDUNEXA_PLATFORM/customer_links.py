# -*- coding: utf-8 -*-
"""Customer permanent links.

The raw token is returned once to the issuer. The register stores only its
SHA-256 hash. Redemption opens a customer session and never a teacher session.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, request, session

from .auth import begin_customer_session, require_csrf, require_teacher
from .errors import AuthorizationError, ConflictError, ValidationError
from .logging_setup import log_event
from .pages import json_error, presented_token

_MAX_BODY = 4096
_RATE_LIMIT = 8
_RATE_WINDOW = 60.0


def new_link_token() -> str:
    return secrets.token_urlsafe(32)


def hash_link_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class CustomerLinkService:
    def __init__(self, register, accounts, *, limit: int = _RATE_LIMIT, window: float = _RATE_WINDOW) -> None:
        self._register = register
        self._accounts = accounts
        self._limit = limit
        self._window = window
        self._hits: dict[str, list[float]] = {}

    def issue(self, school_code: str, *, days: int = 30, now: datetime | None = None) -> dict[str, object]:
        code = _school(school_code)
        if not self._accounts.entry_allowed(code):
            raise ValidationError("school cannot enter")
        lifetime = _days(days)
        moment = _aware(now)
        secret = new_link_token()
        link_id = secrets.token_hex(8)
        stored = self._register.insert_customer_link(
            link_id,
            code,
            hash_link_token(secret),
            (moment + timedelta(days=lifetime)).isoformat(),
        )
        log_event("customer_link_issued", school_code=code)
        stored["credential"] = secret
        return stored

    def revoke(self, link_id: str, school_code: str) -> dict[str, object]:
        code = _school(school_code)
        current = self._owned(link_id, code)
        saved = self._register.revoke_customer_link(str(current["link_id"]))
        log_event("customer_link_revoked", school_code=code)
        return saved

    def replace(self, link_id: str, school_code: str, *, days: int = 30, now: datetime | None = None) -> dict[str, object]:
        code = _school(school_code)
        current = self._owned(link_id, code)
        if current["revoked_at"]:
            raise ValidationError("customer link is revoked")
        secret = new_link_token()
        new_id = secrets.token_hex(8)
        moment = _aware(now)
        saved = self._register.replace_customer_link(
            str(current["link_id"]),
            new_id,
            hash_link_token(secret),
            (moment + timedelta(days=_days(days))).isoformat(),
        )
        log_event("customer_link_replaced", school_code=code)
        saved["credential"] = secret
        return saved

    def redeem(self, token: object, school_code: str, *, now: datetime | None = None) -> str:
        if not isinstance(token, str) or not token or len(token) > 128:
            log_event("customer_link_refused", result="invalid")
            raise AuthorizationError("invalid link")
        digest = hash_link_token(token)
        self._limit_hits(digest)
        row = self._register.customer_link_by_hash(digest)
        if row is None or not hmac.compare_digest(str(row["token_hash"]), digest):
            log_event("customer_link_refused", result="invalid")
            raise AuthorizationError("invalid link")
        code = _school(school_code)
        if row["revoked_at"]:
            log_event("customer_link_refused", result="revoked", school_code=str(row["school_code"]))
            raise AuthorizationError("revoked link")
        expires = datetime.fromisoformat(str(row["expires_at"]))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if _aware(now) >= expires:
            log_event("customer_link_refused", result="expired", school_code=str(row["school_code"]))
            raise AuthorizationError("expired link")
        if str(row["school_code"]) != code:
            log_event("customer_link_refused", result="wrong-school")
            raise AuthorizationError("link is not valid for this school")
        if not self._accounts.entry_allowed(code):
            log_event("customer_link_refused", result="inactive", school_code=code)
            raise AuthorizationError("school cannot enter")
        self._register.mark_customer_link_redeemed(str(row["link_id"]))
        log_event("customer_link_redeemed", school_code=code)
        return code

    def _owned(self, link_id: object, school_code: str) -> dict[str, object]:
        if not isinstance(link_id, str) or not link_id or len(link_id) > 32:
            raise ValidationError("customer link was not found")
        current = self._register.customer_link_by_id(link_id)
        if current is None or current["school_code"] != school_code:
            raise ValidationError("customer link was not found")
        return current

    def _limit_hits(self, digest: str) -> None:
        now = time.monotonic()
        recent = [stamp for stamp in self._hits.get(digest, []) if now - stamp < self._window]
        if len(recent) >= self._limit:
            log_event("customer_link_refused", result="rate-limit")
            raise AuthorizationError("rate limit exceeded")
        recent.append(now)
        self._hits[digest] = recent


def register(app: Flask) -> None:
    def links() -> CustomerLinkService:
        return app.config["EDUNEXA_CUSTOMER_LINKS"]

    def teacher_write() -> None:
        require_teacher(session)
        require_csrf(session, presented_token(request))

    def body() -> dict[str, object]:
        if request.args.get("credential") or request.args.get("token"):
            raise ValidationError("link must be presented in the request body")
        if request.content_length is not None and request.content_length > _MAX_BODY:
            raise ValidationError("request is too large")
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValidationError("invalid payload")
        return payload

    def guard(action):
        try:
            return action()
        except AuthorizationError as exc:
            text = str(exc)
            if text == "teacher session required":
                return json_error(text, 401)
            if text == "rate limit exceeded":
                return json_error(text, 429)
            if text == "security token expired":
                return json_error(text, 403)
            status = 401 if text == "invalid link" else 403
            return json_error(text, status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        except ConflictError as exc:
            return json_error(str(exc), 409)

    @app.post("/api/customer-links")
    def issue_customer_link():
        def action():
            teacher_write()
            payload = body()
            days = payload.get("days", 30)
            if isinstance(days, bool) or not isinstance(days, int):
                raise ValidationError("link lifetime is invalid")
            saved = links().issue(_text(payload.get("school_code")), days=days)
            return jsonify(_issued(saved)), 201

        return guard(action)

    @app.post("/api/customer-links/<link_id>/revoke")
    def revoke_customer_link(link_id: str):
        def action():
            teacher_write()
            payload = body()
            saved = links().revoke(link_id, _text(payload.get("school_code")))
            return jsonify(saved)

        return guard(action)

    @app.post("/api/customer-links/<link_id>/replace")
    def replace_customer_link(link_id: str):
        def action():
            teacher_write()
            payload = body()
            days = payload.get("days", 30)
            if isinstance(days, bool) or not isinstance(days, int):
                raise ValidationError("link lifetime is invalid")
            saved = links().replace(link_id, _text(payload.get("school_code")), days=days)
            return jsonify(_issued(saved))

        return guard(action)

    @app.post("/api/customer-link/redeem")
    def redeem_customer_link():
        def action():
            payload = body()
            code = links().redeem(payload.get("credential"), _text(payload.get("school_code")))
            csrf = begin_customer_session(session, code)
            return jsonify({"status": "accepted", "role": "customer", "school_code": code, "csrf_token": csrf})

        return guard(action)

    @app.get("/api/session-actor")
    def session_actor():
        actor = session.get("edunexa_actor")
        if actor not in {"customer", "school", "teacher", "admin"}:
            return json_error("session required", 401)
        if actor == "teacher" and session.get("edunexa_teacher") is not True:
            return json_error("session required", 401)
        if actor == "admin" and session.get("edunexa_admin") is not True:
            return json_error("session required", 401)
        if actor in {"customer", "school"} and not session.get("edunexa_school"):
            return json_error("session required", 401)
        if session.get("edunexa_teacher") is True and actor != "teacher":
            return json_error("session required", 401)
        if session.get("edunexa_admin") is True and actor != "admin":
            return json_error("session required", 401)
        return jsonify(
            {
                "actor": actor,
                "school_code": session.get("edunexa_school", ""),
                "teacher": session.get("edunexa_teacher") is True,
                "admin": actor == "admin",
            }
        )


def _issued(saved: dict[str, object]) -> dict[str, object]:
    return {
        "link_id": saved["link_id"],
        "school_code": saved["school_code"],
        "expires_at": saved["expires_at"],
        "credential": saved["credential"],
    }


def _school(value: object) -> str:
    code = str(value or "").strip().upper()
    if not code or len(code) > 12 or not code.isalnum():
        raise ValidationError("school code is not valid")
    return code


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid payload")
    return value


def _days(days: int) -> int:
    if days < 1 or days > 90:
        raise ValidationError("link lifetime is invalid")
    return days


def _aware(now: datetime | None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise ValidationError("link clock is invalid")
    return moment
