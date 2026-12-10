# -*- coding: utf-8 -*-
"""Path resolver. Every project-owned path stays inside a declared root."""
from __future__ import annotations

from pathlib import Path

from .errors import PathRefusal


class EdunexaPaths:
    """Resolve relative paths under one root and reject escapes."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def inside(self, relative: str | Path) -> Path:
        raw = Path(relative)
        if raw.is_absolute() or ".." in raw.parts:
            raise PathRefusal("path escaped the configured root")
        candidate = (self.root / raw).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise PathRefusal("path escaped the configured root")
        return candidate

    def asset(self, asset_root: str | Path, relative: str | Path) -> Path:
        root = Path(asset_root).resolve()
        if root != self.root and self.root not in root.parents:
            raise PathRefusal("asset root is outside EDUNEXA")
        raw = Path(relative)
        if raw.is_absolute() or ".." in raw.parts:
            raise PathRefusal("asset path escaped its root")
        candidate = (root / raw).resolve()
        if candidate != root and root not in candidate.parents:
            raise PathRefusal("asset path escaped its root")
        return candidate
