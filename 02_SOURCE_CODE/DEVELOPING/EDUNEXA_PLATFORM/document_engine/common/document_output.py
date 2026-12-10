# -*- coding: utf-8 -*-
"""Write and reopen generated files inside one output directory."""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4

from ...errors import ConflictError, ValidationError

_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")


def require_directory(root: object) -> Path:
    if not isinstance(root, Path) or not root.is_dir():
        raise ValidationError("output directory is not configured")
    return root.resolve()


def safe_name(name: str) -> str:
    if not name or len(name) > 80 or any(char not in _SAFE for char in name):
        raise ValidationError("output name is invalid")
    if name.startswith(".") or ".." in name:
        raise ValidationError("filesystem paths are not accepted")
    return name


def allocate(root: Path, name: str) -> Path:
    safe_name(name)
    path = (root / name).resolve()
    if path.parent != root.resolve():
        raise ValidationError("filesystem paths are not accepted")
    if path.exists():
        raise ConflictError("output already exists")
    return path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_png(path: Path, size: tuple[int, int]) -> None:
    if not path.is_file() or path.stat().st_size < 32:
        raise ValidationError("output image is invalid")
    with Image.open(path) as image:
        image.verify()
    with Image.open(path) as image:
        if image.format != "PNG" or image.size != size:
            raise ValidationError("output image is invalid")


def verify_pdf(path: Path, pages: int) -> None:
    if not path.is_file() or path.stat().st_size < 100:
        raise ValidationError("output document is invalid")
    reader = PdfReader(str(path))
    if len(reader.pages) != pages:
        raise ValidationError("output document is invalid")
    box = reader.pages[0].mediabox
    if abs(float(box.width) - A4[0]) > 1 or abs(float(box.height) - A4[1]) > 1:
        raise ValidationError("output document is invalid")


def cleanup(paths: list[Path]) -> None:
    for path in paths:
        if path.is_file():
            path.unlink()
