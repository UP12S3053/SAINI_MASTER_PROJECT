# -*- coding: utf-8 -*-
"""Refuse a production root before the application opens a database."""
from __future__ import annotations

from pathlib import Path

from ..errors import ConfigurationError

_LIVE = Path(r"D:\EDUNEXA")
_REGISTER = "06_CONFIG" + "/" + ("SCHOOL" + "_MASTER")
_OUTPUT = "06_CONFIG" + "/" + ("PAPER" + "_OUTPUT")
_CLOCK = "06_CONFIG" + "/" + "RUNTIME"
_PROTECTED = (
    Path("D:\\" + "SHRI_" + "JAI_" + "SHRI_RAM"),
    Path("D:\\" + "SAINI_" + "TEACHER_" + "TRIAL"),
    Path("D:\\" + "SAINI_" + "PHASE2_" + "STAGING"),
    Path("D:\\" + "SAINI_" + "PHASE2_" + "RENDER_" + "STAGING"),
    Path("D:\\" + "EDUNEXA_" + "TRIAL_" + "RUNTIME"),
    _LIVE / Path(_REGISTER),
    _LIVE / Path(_OUTPUT),
    _LIVE / Path(_CLOCK),
)


def _under(candidate: Path, parent: Path) -> bool:
    return candidate == parent or parent in candidate.parents


def assert_development_root(root: Path) -> Path:
    """Reject the live project root and every protected tree."""
    candidate = Path(root).resolve()
    live = _LIVE.resolve()
    if candidate == live:
        raise ConfigurationError("EDUNEXA_ROOT is the live project root. Pass an explicit non-production root.")
    live_register = (live / Path(_REGISTER)).resolve()
    if _under(live_register, candidate) or _under(candidate, live_register):
        raise ConfigurationError("EDUNEXA_ROOT contains or is inside the live account register")
    for protected in _PROTECTED:
        parent = protected.resolve()
        if _under(candidate, parent) or _under(parent, candidate):
            raise ConfigurationError("EDUNEXA_ROOT is a protected production root")
    return candidate
