# -*- coding: utf-8 -*-
"""EDUNEXA application factory.

This module does not import the legacy wizard, the student-master writer,
or any live workbook.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from html import escape

from flask import Flask, jsonify, redirect, request, session
from werkzeug.exceptions import HTTPException

from .accounts import AccountStore, register as register_accounts
from .auth import begin_teacher_session, passwords_match, read_or_create_marker, trial_expired
from .config import EdunexaConfig, load_config, public_diagnostics
from .errors import ConfigurationError, ValidationError
from .home import register as register_home
from .logging_setup import log_event
from .pages import json_error, shell
from .paper import PaperStore, register as register_paper
from .paper_output_manifest import OutputManifest
from .paper_register import PaperRegister
from .registry import FeatureRegistry
from .document_engine.common.document_audit import GenerationLog
from .document_engine.desks import register as register_documents
from .engine_http import register as register_engine_http
from .customer_links import CustomerLinkService
from .customer_links import register as register_customer_links
from .school_master import DomainStore, register as register_domains
from .school_portal import SchoolPortalStore, register as register_portal
from .school_register.register import open_account_register
from .student_master import StudentDirectory, register as register_students
from .subject_wizard_pages import register as register_subjects

FOUNDATION_FEATURES = (
    ("LF-001", "IMPLEMENTED"),
    ("LF-002", "IMPLEMENTED"),
    ("LF-003", "ATTACHED"),
    ("LF-007", "SYNTHETIC"),
    ("LF-013", "SYNTHETIC"),
    ("LF-014", "SYNTHETIC"),
    ("LF-015", "SYNTHETIC"),
    ("LF-005", "SYNTHETIC"),
    ("LF-006", "SYNTHETIC"),
    ("LF-008", "SYNTHETIC"),
    ("LF-009", "SYNTHETIC"),
    ("LF-010", "SYNTHETIC"),
    ("LF-026", "SYNTHETIC"),
)


def _login_form(message: str = "") -> str:
    note = f'<p class="error">{escape(message)}</p>' if message else ""
    body = (
        f"{note}"
        "<p>Enter the trial password configured for this server. It is not shown on this page.</p>"
        '<form class="stack" method="post" action="/login">'
        '<input type="hidden" name="login_page" value="1">'
        '<label for="password">Trial password</label>'
        '<input id="password" name="password" type="password" autocomplete="current-password">'
        '<button type="submit">Sign in</button></form>'
    )
    return shell("Teacher login", body, csrf=None, mode="public")


def _login_result(message: str, status: int, page: bool):
    if page:
        shown = "The password was refused." if message == "refused" else message
        return _login_form(shown), status
    return jsonify({"error": message}), status


def _load_trial_catalog(app: Flask, config: EdunexaConfig) -> None:
    catalog = config.trial_catalog
    if catalog is None:
        return
    if not catalog.is_file():
        raise ConfigurationError("trial question catalog is missing")
    try:
        payload = json.loads(catalog.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError("trial question catalog is unreadable") from exc
    try:
        app.config["EDUNEXA_PAPER"].bank.replace_with_catalog(payload, "trial-question-catalog")
    except ValidationError as exc:
        raise ConfigurationError("trial question catalog is not valid") from exc


def create_app(config: EdunexaConfig | None = None) -> Flask:
    from .config import assert_development_root
    from .services.csv_service import CsvService
    from .services.engine_context import EngineContext
    from .services.engine_registry import register_engines
    from .services.assistant_adapter import AssistantAdapter
    from .services.id_card_adapter import IdCardAdapter
    from .services.option_c_adapter import OptionCAdapter
    from .services.photo_adapter import PhotoAdapter
    from .services.print_adapter import PrintAdapter

    active = config or load_config()
    assert_development_root(active.root)
    if active.environment == "production" and not active.secrets_configured:
        raise ConfigurationError("production requires a trial password and session secret")
    app = Flask("edunexa")
    app.config["EDUNEXA_CONFIG"] = active
    if active.question_image_root.is_dir():
        app.config["EDUNEXA_PAPER_ASSETS"] = str(active.question_image_root)
    registry = FeatureRegistry()
    for feature_id, status in FOUNDATION_FEATURES:
        registry.add(feature_id, status)
    app.config["EDUNEXA_REGISTRY"] = registry
    if active.session_secret:
        app.secret_key = active.session_secret
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = active.environment == "production"
    app.config["EDUNEXA_PAPER"] = PaperStore()
    _load_trial_catalog(app, active)
    app.config["EDUNEXA_PAPER_REGISTER"] = PaperRegister()
    app.config["EDUNEXA_PAPER_MANIFEST"] = OutputManifest()
    context = EngineContext.from_root(active.root)
    app.config["EDUNEXA_ENGINE_CONTEXT"] = context
    app.config["EDUNEXA_ENGINES"] = register_engines()
    app.config["EDUNEXA_CSV"] = CsvService(active.root, development=active.environment != "production")
    app.config["EDUNEXA_ASSISTANT"] = AssistantAdapter(context)
    app.config["EDUNEXA_OPTION_C"] = OptionCAdapter(context)
    app.config["EDUNEXA_PHOTO"] = PhotoAdapter(context)
    app.config["EDUNEXA_ID_CARD"] = IdCardAdapter(context)
    app.config["EDUNEXA_PRINT"] = PrintAdapter(context)
    app.config["EDUNEXA_ACCOUNTS"] = AccountStore(open_account_register(active.root))
    app.config["EDUNEXA_CUSTOMER_LINKS"] = CustomerLinkService(
        app.config["EDUNEXA_ACCOUNTS"]._register,
        app.config["EDUNEXA_ACCOUNTS"],
    )
    app.config["EDUNEXA_DOMAINS"] = DomainStore()
    app.config["EDUNEXA_STUDENTS"] = StudentDirectory()
    app.config["EDUNEXA_DOCUMENTS"] = GenerationLog()
    app.config["EDUNEXA_PORTAL"] = SchoolPortalStore()
    register_home(app)
    register_portal(app)
    register_paper(app)
    register_accounts(app)
    register_domains(app)
    register_subjects(app)
    register_students(app)
    register_documents(app)
    register_engine_http(app)
    register_customer_links(app)

    @app.get("/health")
    def health():
        body = public_diagnostics(active)
        body["status"] = "ok"
        body["registered_features"] = registry.snapshot()
        return jsonify(body)

    @app.get("/login")
    def login_page():
        if session.get("edunexa_teacher") is True:
            return redirect("/")
        return _login_form()

    @app.post("/login")
    def login():
        page = request.form.get("login_page") == "1"
        accounts = app.config["EDUNEXA_ACCOUNTS"]

        def refuse(message: str, status: int, reason: str):
            accounts.record_trial_login("FAILED", reason)
            return _login_result(message, status, page)

        if not active.secrets_configured:
            return refuse("trial setup incomplete", 503, "setup")
        if active.marker_path.exists():
            try:
                started = read_or_create_marker(active.marker_path)
            except ConfigurationError:
                return refuse("trial clock is unreadable", 503, "unreadable")
            if trial_expired(started, now=datetime.now(timezone.utc), days=active.trial_days):
                return refuse("trial expired", 403, "expired")
        presented = request.form.get("password", "")
        if not isinstance(presented, str) or not passwords_match(active.trial_password, presented):
            log_event("login_refused")
            return refuse("refused", 401, "refused")
        try:
            started = read_or_create_marker(active.marker_path)
        except ConfigurationError:
            return refuse("trial clock is unreadable", 503, "unreadable")
        if trial_expired(started, now=datetime.now(timezone.utc), days=active.trial_days):
            return refuse("trial expired", 403, "expired")
        begin_teacher_session(session)
        accounts.record_trial_login("SUCCESS", "accepted")
        log_event("login_accepted", environment=active.environment)
        if page:
            return redirect("/")
        return jsonify({"status": "accepted"})

    @app.errorhandler(404)
    def missing(_error):
        return json_error("not found", 404)

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return json_error("method not allowed", 405)

    @app.errorhandler(Exception)
    def unexpected(exc: Exception):
        if isinstance(exc, HTTPException):
            return exc
        log_event("unhandled_error", error_type=type(exc).__name__)
        return json_error("request failed", 500)

    return app
