# -*- coding: utf-8 -*-
"""Audit events. Values of student fields are not stored."""
from __future__ import annotations

from datetime import datetime, timezone


def audit_event(
    *,
    action: str,
    result: str,
    actor: str,
    school_code: str,
    synthetic_id: str,
    request_id: str,
) -> dict[str, object]:
    return {
        "action": action,
        "result": result,
        "actor": actor,
        "school_code": school_code,
        "synthetic_id": synthetic_id,
        "request_id": request_id,
        "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "synthetic": True,
    }
