# -*- coding: utf-8 -*-
"""A student belongs to one records-domain school. Paper-domain rows are not accepted."""
from __future__ import annotations

from .errors import ValidationError
from .school_master import DomainStore


def require_records_school(domains: DomainStore, school_code: object) -> str:
    if not isinstance(school_code, str):
        raise ValidationError("invalid field type")
    found = domains.get("records", school_code)
    if found is None:
        raise ValidationError("school is not in the records directory")
    return str(found["school_code"])
