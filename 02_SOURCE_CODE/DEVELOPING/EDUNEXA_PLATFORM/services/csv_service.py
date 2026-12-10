# -*- coding: utf-8 -*-
"""Platform adapter for the development CSV engine.

This module does not import or run the frozen live sync script.
"""
from __future__ import annotations

import sys
from pathlib import Path

from ..errors import AuthorizationError, ConfigurationError, PathRefusal, ValidationError

# Prefer DEVELOPING vendor path. RUNTIME/CSV_SYNC is never activated by this adapter.
_DEVELOPING = Path(__file__).resolve().parents[2] / "CSV_SYNC"
_RUNTIME_FALLBACK = Path(__file__).resolve().parents[3] / "RUNTIME" / "CSV_SYNC"


def _package_dir() -> Path:
    developing = _DEVELOPING / "edunexa_csv"
    if developing.is_dir():
        return _DEVELOPING
    runtime = _RUNTIME_FALLBACK / "edunexa_csv"
    if runtime.is_dir():
        return _RUNTIME_FALLBACK
    raise ConfigurationError(
        "edunexa_csv package is missing from DEVELOPING/CSV_SYNC "
        "(RUNTIME path is not required and is not activated here)"
    )


def _engine():
    package = _package_dir()
    if str(package) not in sys.path:
        sys.path.insert(0, str(package))
    from edunexa_csv.projection import mode_e_development_fallback
    from edunexa_csv.safety import PathRefusal as CsvPathRefusal
    from edunexa_csv.safety import ValidationError as CsvValidationError
    from edunexa_csv.safety import assert_safe_root, sha256_bytes
    from edunexa_csv.sync_writer import publish_projection

    return {
        "read": mode_e_development_fallback,
        "publish": publish_projection,
        "refuse": assert_safe_root,
        "digest": sha256_bytes,
        "PathRefusal": CsvPathRefusal,
        "ValidationError": CsvValidationError,
    }


class CsvService:
    """Read and, in development mode only, publish school projections."""

    def __init__(self, root: Path, *, development: bool) -> None:
        self.root = Path(root).resolve()
        self.csv_root = self.root / "06_CONFIG" / "CSV"
        self.development = development
        engine = _engine()
        try:
            engine["refuse"](self.csv_root)
        except engine["PathRefusal"] as exc:
            raise PathRefusal("CSV root is not an authorized development root") from exc

    def projection_status(self, school_code: str) -> dict[str, object]:
        engine = _engine()
        try:
            payload = engine["read"](self.csv_root, school_code)
        except engine["ValidationError"]:
            return {"school_code": str(school_code or "").strip().upper(), "availability": "unavailable", "sha256": ""}
        except engine["PathRefusal"] as exc:
            raise PathRefusal("CSV root is not an authorized development root") from exc
        return {
            "school_code": str(school_code).strip().upper(),
            "availability": "verified",
            "sha256": engine["digest"](payload),
            "byte_count": len(payload),
        }

    def read_projection(self, school_code: str) -> dict[str, object]:
        engine = _engine()
        try:
            payload = engine["read"](self.csv_root, school_code)
        except engine["ValidationError"] as exc:
            raise ValidationError("projection is not valid") from exc
        except engine["PathRefusal"] as exc:
            raise PathRefusal("CSV root is not an authorized development root") from exc
        return {
            "school_code": str(school_code).strip().upper(),
            "sha256": engine["digest"](payload),
            "body": payload,
        }

    def publish(self, school_code: str, payload: bytes) -> dict[str, object]:
        if not self.development:
            raise AuthorizationError("projection publish is limited to development mode")
        if not isinstance(payload, bytes):
            raise ValidationError("projection payload must be bytes")
        engine = _engine()
        try:
            result = engine["publish"](self.csv_root, school_code, payload)
        except engine["ValidationError"] as exc:
            raise ValidationError(str(exc)) from exc
        except engine["PathRefusal"] as exc:
            raise PathRefusal("CSV root is not an authorized development root") from exc
        return result
