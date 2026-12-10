# -*- coding: utf-8 -*-
"""Basic image operations. AI face detection and background removal stay blocked."""
from __future__ import annotations

from pathlib import Path

from ..errors import PathRefusal, ValidationError
from .engine_context import EngineContext
from .startup_guard import assert_development_root

_RUNTIME = Path(__file__).resolve().parents[3] / "RUNTIME"
_STUDIO = _RUNTIME / "PHOTO_ENGINE" / "ID_CARD_AI_STUDIO"
_WEIGHTS = (_STUDIO / "models" / "yolo_face.onnx", _STUDIO / "models" / "birefnet.onnx")
_BLOCKED = ("face_detection", "background_removal", "full_workflow")


def _ai_ready() -> bool:
    return all(path.is_file() for path in _WEIGHTS) and (_STUDIO / "src" / "models").is_dir()


def describe() -> dict[str, object]:
    ready = _ai_ready()
    return {
        "name": "photo",
        "version": "development-copy",
        "entry_point": "services/photo_adapter.py",
        "availability": "AVAILABLE",
        "dependencies": ("Pillow",),
        "configuration": ("explicit output directory",),
        "operations": ("inspect_image", "resize_image"),
        "blocked_operations": () if ready else _BLOCKED,
        "safety": "no-ai-without-weights",
        "integration": "callable-limited",
        "reason": "" if ready else "Model weights and src.models are not in the project. No background removal is available.",
    }


class PhotoAdapter:
    def __init__(self, context: EngineContext) -> None:
        self.context = context
        assert_development_root(context.root)

    def capabilities(self) -> dict[str, str]:
        ready = _ai_ready()
        return {
            "basic_image": "AVAILABLE",
            "face_detection": "AVAILABLE" if ready else "BLOCKED",
            "background_removal": "AVAILABLE" if ready else "BLOCKED",
            "full_workflow": "AVAILABLE" if ready else "BLOCKED",
        }

    def inspect_image(self, path: Path) -> dict[str, object]:
        image = _open(path)
        try:
            self.context.log("photo", "inspect")
            return {"width": image.size[0], "height": image.size[1], "mode": image.mode, "ai": self.capabilities()}
        finally:
            image.close()

    def resize_image(self, path: Path, output: Path, size: tuple[int, int]) -> dict[str, object]:
        if len(size) != 2 or any(not isinstance(edge, int) or edge < 1 or edge > 2000 for edge in size):
            raise ValidationError("resize dimensions are invalid")
        destination = Path(output).resolve()
        if self.context.root not in destination.parents and destination != self.context.root:
            raise PathRefusal("photo output is outside the configured root")
        image = _open(path)
        try:
            resized = image.resize(size)
            destination.parent.mkdir(parents=True, exist_ok=True)
            resized.save(destination)
        finally:
            image.close()
        self.context.log("photo", "resize")
        return {"path": str(destination), "width": size[0], "height": size[1], "background_removed": False}


def _open(path: Path):
    from PIL import Image

    from .startup_guard import assert_development_root

    candidate = assert_development_root(Path(path))
    if not candidate.is_file():
        raise ValidationError("image is missing")
    try:
        image = Image.open(candidate)
        image.load()
    except (OSError, ValueError) as exc:
        raise ValidationError("image is unreadable") from exc
    return image
