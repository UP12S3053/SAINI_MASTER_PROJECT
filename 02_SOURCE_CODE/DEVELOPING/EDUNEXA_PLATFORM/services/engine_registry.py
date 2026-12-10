# -*- coding: utf-8 -*-
"""Engine inventory. Building it does not import or run an engine."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

_SOURCE = Path(__file__).resolve().parents[3]
_RUNTIME = _SOURCE / "RUNTIME"


@dataclass(frozen=True)
class EngineRecord:
    name: str
    version: str
    entry_point: str
    availability: str
    dependencies: tuple[str, ...]
    configuration: tuple[str, ...]
    operations: tuple[str, ...]
    blocked_operations: tuple[str, ...]
    safety: str
    integration: str
    reason: str


def _record(described: dict[str, object]) -> EngineRecord:
    return EngineRecord(
        name=str(described["name"]),
        version=str(described["version"]),
        entry_point=str(described["entry_point"]),
        availability=str(described["availability"]),
        dependencies=tuple(described["dependencies"]),  # type: ignore[arg-type]
        configuration=tuple(described["configuration"]),  # type: ignore[arg-type]
        operations=tuple(described["operations"]),  # type: ignore[arg-type]
        blocked_operations=tuple(described["blocked_operations"]),  # type: ignore[arg-type]
        safety=str(described["safety"]),
        integration=str(described["integration"]),
        reason=str(described["reason"]),
    )


def register_engines() -> tuple[EngineRecord, ...]:
    """Return capability records. This does not construct or run an adapter."""
    from .assistant_adapter import describe as assistant_describe
    from .id_card_adapter import describe as id_card_describe
    from .option_c_adapter import describe as option_c_describe
    from .photo_adapter import describe as photo_describe
    from .print_adapter import describe as print_describe

    csv_present = (_RUNTIME / "CSV_SYNC" / "edunexa_csv" / "sync_writer.py").is_file()
    csv = EngineRecord(
        name="csv",
        version="development-copy",
        entry_point="services/csv_service.py",
        availability="AVAILABLE" if csv_present else "UNAVAILABLE",
        dependencies=("edunexa_csv",),
        configuration=("explicit non-production EDUNEXA_ROOT",),
        operations=("projection_status", "read_projection", "publish"),
        blocked_operations=(),
        safety="development-root-only",
        integration="platform-adapter",
        reason="",
    )
    return (
        csv,
        _record(assistant_describe()),
        _record(option_c_describe()),
        _record(photo_describe()),
        _record(id_card_describe()),
        _record(print_describe()),
    )


def registry_snapshot() -> list[dict[str, object]]:
    return [asdict(record) for record in register_engines()]
