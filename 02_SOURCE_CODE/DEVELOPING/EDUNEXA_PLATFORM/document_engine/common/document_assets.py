# -*- coding: utf-8 -*-
"""Load one declared photo token from a controlled asset directory."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from ...errors import ValidationError

_SUFFIXES = {".png", ".jpg", ".jpeg"}
_MAX_BYTES = 2_000_000
_MAX_EDGE = 2000


def load_photo(asset_root: object, token: object) -> Image.Image:
    if not isinstance(asset_root, Path) or not asset_root.is_dir():
        raise ValidationError("photo asset directory is not configured")
    if not isinstance(token, str) or not _token(token):
        raise ValidationError("filesystem paths are not accepted")
    path = (asset_root / token).resolve()
    if path.parent != asset_root.resolve() or not path.is_file():
        raise ValidationError("photo was not found")
    if path.suffix.lower() not in _SUFFIXES:
        raise ValidationError("unsupported image")
    if path.stat().st_size > _MAX_BYTES:
        raise ValidationError("image is too large")
    try:
        with Image.open(path) as probe:
            probe.verify()
        with Image.open(path) as source:
            image = source.convert("RGB")
    except (OSError, ValueError) as exc:
        raise ValidationError("image is unreadable") from exc
    if max(image.size) > _MAX_EDGE:
        raise ValidationError("image is too large")
    return image


def _token(value: str) -> bool:
    if not value or len(value) > 64 or ".." in value or "/" in value or "\\" in value:
        return False
    stem = value.replace(".", "").replace("_", "").replace("-", "")
    return stem.isalnum() and "." in value
