# -*- coding: utf-8 -*-
"""Resolve a question asset inside one configured root.

A file name is not a question id. Nothing outside the root is accepted.
"""
from __future__ import annotations

from pathlib import Path

from .errors import ValidationError

_ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg"}
MAX_ASSET_BYTES = 20 * 1024 * 1024
MAX_EDGE_PIXELS = 10000
MAX_IMAGE_PIXELS = 20_000_000
DISPLAY_WIDTH_INCHES = 7.1


def classify_asset(question: dict[str, object], asset_root: str | None) -> str:
    """Return not_declared, resolved, unresolved, or unsupported."""
    name = question.get("asset_name")
    if not isinstance(name, str) or not name.strip():
        return "not_declared"
    suffix = Path(name).suffix.lower()
    if suffix not in _ALLOWED_SUFFIXES:
        return "unsupported"
    raw = Path(name)
    if raw.is_absolute() or ".." in raw.parts or raw.drive:
        raise ValidationError("asset path is not valid")
    if not asset_root:
        return "unresolved"
    resolved = resolve_asset(asset_root, name)
    if not resolved.is_file():
        return "unresolved"
    inspect_image(resolved)
    return "resolved"


def resolve_asset(asset_root: str, name: str) -> Path:
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("asset path is not valid")
    root = Path(asset_root).resolve()
    raw = Path(name)
    if raw.is_absolute() or ".." in raw.parts or raw.drive:
        raise ValidationError("asset path is not valid")
    candidate = (root / raw).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValidationError("asset path is not valid")
    if candidate.suffix.lower() not in _ALLOWED_SUFFIXES:
        raise ValidationError("asset format is not supported")
    return candidate


def inspect_image(path: Path) -> tuple[int, int]:
    """Open one image and reject a corrupt, unsupported, or oversized file."""
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ValidationError("question image is corrupt") from exc
    if size <= 0 or size > MAX_ASSET_BYTES:
        raise ValidationError("question image is oversized")
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValidationError("question image is corrupt") from exc
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(path) as image:
            image.load()
            if image.format not in {"PNG", "JPEG"}:
                raise ValidationError("asset format is not supported")
            width, height = image.size
    except ValidationError:
        raise
    except Image.DecompressionBombError as exc:
        raise ValidationError("question image is oversized") from exc
    except Exception as exc:
        raise ValidationError("question image is corrupt") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit
    if width < 1 or height < 1 or width > MAX_EDGE_PIXELS or height > MAX_EDGE_PIXELS:
        raise ValidationError("question image is oversized")
    return width, height
