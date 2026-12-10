# -*- coding: utf-8 -*-
"""Read-only question-source preview and synthetic commit.

The connector is disabled unless the caller passes enabled=True. It opens
only the path it is given. A live import is not authorized.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

from .errors import ValidationError
from .question_bank import displayed_difficulty
from .question_bank_adapter import adapt_records, school_scope_block
from .question_image_manifest import build_image_mapping_manifest

REQUIRED_QUESTION_COLUMNS = (
    "id",
    "board_id",
    "class_level",
    "subject",
    "topic",
    "question_type",
    "content_json",
    "marks",
    "difficulty",
    "answer_key_json",
    "image_path",
)
_CONTENT_KEYS = {"stem", "options", "image"}
_SOURCE_SUFFIXES = {".sqlite", ".json"}
_BATCH_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{7,63}")
_CATEGORIES = (
    "NEW_QUESTION",
    "EXISTING_UNCHANGED",
    "EXISTING_CHANGED",
    "DUPLICATE_ID",
    "INVALID_RECORD",
    "MISSING_REQUIRED_FIELD",
    "UNKNOWN_SCHEMA_FIELD",
    "IMAGE_PATH_UNRESOLVED",
    "SOURCE_SCHEMA_MISMATCH",
)
_COMPARED = (
    "board_id",
    "class_level",
    "subject",
    "topic",
    "question_type",
    "stem",
    "bank_marks",
    "difficulty",
    "asset_name",
    "options",
)


def live_import_block() -> dict[str, str]:
    return {
        "status": "BLOCKED",
        "reason": "a live question import is not authorized",
        "required_evidence": "an explicit verified export path and a separate authorization to read it",
    }


def open_read_only_source(path: Path) -> sqlite3.Connection:
    """Open one existing source without creating it and without writing."""
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def build_question_preview(
    path: str,
    destination_rows: list[dict[str, object]],
    *,
    enabled: bool = False,
    asset_root: str | None = None,
    asset_root_id: str = "configured-question-source",
) -> dict[str, object]:
    """Classify one source. The destination rows are not modified."""
    source = _source_path(path, enabled=enabled)
    if source.suffix.lower() == ".json":
        schema_status, missing, unknown, raw_rows = _read_json(source)
    else:
        schema_status, missing, unknown, raw_rows = _read_sqlite(source)
    fingerprint = hashlib.sha256(
        json.dumps({"columns": missing + unknown, "rows": raw_rows}, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    records: list[dict[str, object]] = []
    importable: list[dict[str, object]] = []
    if schema_status == "accepted":
        records, importable = _classify(raw_rows, destination_rows, asset_root, asset_root_id)
    counts = {name: 0 for name in _CATEGORIES}
    if schema_status == "SOURCE_SCHEMA_MISMATCH":
        counts["SOURCE_SCHEMA_MISMATCH"] = 1
    elif schema_status == "UNKNOWN_SCHEMA_FIELD":
        counts["UNKNOWN_SCHEMA_FIELD"] = 1
    for record in records:
        counts[str(record["classification"])] += 1
    return {
        "schema_status": schema_status,
        "missing_columns": missing,
        "unknown_columns": unknown,
        "source_name": source.name,
        "fingerprint": fingerprint,
        "live_import": live_import_block(),
        "school_scope": school_scope_block(),
        "counts": counts,
        "records": records,
        "importable_ids": [int(row["id"]) for row in importable],
        "importable_rows": importable,
    }


class ImportHistory:
    """Remember completed batches. A failed batch is not reported as completed."""

    def __init__(self) -> None:
        self.fail_next = False
        self.attempts: list[dict[str, object]] = []
        self.current: dict[str, dict[str, object]] = {}

    def commit(self, bank: object, preview: dict[str, object], import_id: str) -> dict[str, object]:
        batch = _batch_id(import_id)
        fingerprint = str(preview.get("fingerprint") or "")
        latest = self.current.get(batch)
        if latest and latest["status"] == "completed":
            if latest["fingerprint"] != fingerprint:
                raise ValidationError("import batch does not match the completed batch")
            return _result(preview, batch, "completed", True, list(latest["identities"]))
        if preview.get("schema_status") != "accepted":
            self._store(batch, fingerprint, "refused", [])
            return _result(preview, batch, "refused", False, [])
        if self.fail_next:
            self.fail_next = False
            self._store(batch, fingerprint, "failed", [])
            raise ValidationError("question import did not finish")
        rows = preview.get("importable_rows")
        if not isinstance(rows, list):
            raise ValidationError("question record is not valid")
        try:
            bank.import_prepared(rows)  # type: ignore[attr-defined]
        except Exception:
            self._store(batch, fingerprint, "failed", [])
            raise
        identities = [
            {"source_id": int(row["id"]), "destination_id": int(row["id"])}
            for row in rows
        ]
        self._store(batch, fingerprint, "completed", identities)
        return _result(preview, batch, "completed", False, identities)

    def _store(self, batch: str, fingerprint: str, status: str, identities: list[dict[str, int]]) -> None:
        attempt = {
            "import_id": batch,
            "fingerprint": fingerprint,
            "status": status,
            "identities": identities,
        }
        self.attempts.append(attempt)
        self.current[batch] = attempt


def public_question_preview(preview: dict[str, object]) -> dict[str, object]:
    """Return the preview without the internal adapted rows."""
    body = dict(preview)
    body.pop("importable_rows", None)
    return body


def _source_path(path: str, *, enabled: bool) -> Path:
    if enabled is not True:
        raise ValidationError("question import is disabled")
    if not isinstance(path, str) or not path.strip():
        raise ValidationError("question import is disabled")
    source = Path(path)
    if source.suffix.lower() not in _SOURCE_SUFFIXES:
        raise ValidationError("question source is not a verified export")
    if not source.is_file():
        raise ValidationError("question source was not found")
    return source


def _read_sqlite(source: Path) -> tuple[str, list[str], list[str], list[dict[str, object]]]:
    connection = open_read_only_source(source)
    try:
        found = [str(row[1]) for row in connection.execute("PRAGMA table_info(questions)")]
        missing = [name for name in REQUIRED_QUESTION_COLUMNS if name not in found]
        unknown = [name for name in found if name not in REQUIRED_QUESTION_COLUMNS]
        if missing:
            return "SOURCE_SCHEMA_MISMATCH", missing, unknown, []
        if unknown:
            return "UNKNOWN_SCHEMA_FIELD", [], unknown, []
        selected = ", ".join(REQUIRED_QUESTION_COLUMNS)
        fetched = connection.execute(f"SELECT {selected} FROM questions").fetchall()
    except sqlite3.Error as exc:
        raise ValidationError("question source is not a verified export") from exc
    finally:
        connection.close()
    rows = [{name: record[name] for name in REQUIRED_QUESTION_COLUMNS} for record in fetched]
    return "accepted", [], [], rows


def _read_json(source: Path) -> tuple[str, list[str], list[str], list[dict[str, object]]]:
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValidationError("question source is not a verified export") from None
    if not isinstance(payload, dict) or "records" not in payload:
        return "SOURCE_SCHEMA_MISMATCH", ["records"], [], []
    unknown = [key for key in payload if key != "records"]
    if unknown:
        return "UNKNOWN_SCHEMA_FIELD", [], unknown, []
    records = payload["records"]
    if not isinstance(records, list):
        return "SOURCE_SCHEMA_MISMATCH", ["records"], [], []
    return "accepted", [], [], [record if isinstance(record, dict) else {"id": None} for record in records]


def _classify(
    raw_rows: list[dict[str, object]],
    destination_rows: list[dict[str, object]],
    asset_root: str | None,
    asset_root_id: str,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    destination = {int(row["id"]): row for row in destination_rows if isinstance(row.get("id"), int)}
    seen: dict[int, int] = {}
    for raw in raw_rows:
        question_id = _raw_id(raw)
        if question_id is None:
            continue
        seen[question_id] = seen.get(question_id, 0) + 1
    records: list[dict[str, object]] = []
    importable: list[dict[str, object]] = []
    for raw in raw_rows:
        question_id = _raw_id(raw)
        if question_id is None:
            records.append(_view(None, "MISSING_REQUIRED_FIELD", "question identity is not valid", "", "NOT_REQUIRED", []))
            continue
        if seen[question_id] > 1:
            records.append(_view(question_id, "DUPLICATE_ID", "question identity is duplicated", _raw_path(raw), "not_checked", []))
            continue
        adapted, failure, reason = _adapt_one(raw)
        if adapted is None:
            records.append(_view(question_id, failure, reason, _raw_path(raw), "not_checked", []))
            continue
        mapping = _mapping(adapted, asset_root, asset_root_id)
        existing = destination.get(question_id)
        if existing is None:
            if mapping in {"MISSING", "UNRESOLVED"}:
                kind = "IMAGE_PATH_UNRESOLVED"
            elif mapping == "INVALID":
                kind = "INVALID_RECORD"
                reason = "question image is not valid"
            else:
                kind = "NEW_QUESTION"
            records.append(_view(question_id, kind, reason, str(adapted["asset_name"]), mapping, [], adapted))
            if kind == "NEW_QUESTION":
                importable.append(adapted)
            continue
        changed = _changed_fields(existing, adapted)
        kind = "EXISTING_CHANGED" if changed else "EXISTING_UNCHANGED"
        records.append(_view(question_id, kind, reason, str(adapted["asset_name"]), mapping, changed, adapted))
    return records, importable


def _adapt_one(raw: dict[str, object]) -> tuple[dict[str, object] | None, str, str]:
    if "content_json" in raw:
        record, failure, reason = _from_sqlite_row(raw)
    else:
        record, failure, reason = _from_export_row(raw)
    if record is None:
        return None, failure, reason
    try:
        adapted = adapt_records([record], "question-source")[0]
    except ValidationError as exc:
        text = str(exc)
        if "question text is missing" in text or "question identity" in text:
            return None, "MISSING_REQUIRED_FIELD", text
        return None, "INVALID_RECORD", text
    return adapted, "", ""


def _from_sqlite_row(raw: dict[str, object]) -> tuple[dict[str, object] | None, str, str]:
    if _missing(raw.get("board_id")) or _missing(raw.get("class_level")) or _missing(raw.get("subject")):
        return None, "MISSING_REQUIRED_FIELD", "question scope is missing"
    content, failure, reason = _content(raw.get("content_json"))
    if content is None:
        return None, failure, reason
    record: dict[str, object] = {
        "id": raw.get("id"),
        "board": raw.get("board_id"),
        "class": raw.get("class_level"),
        "subject": raw.get("subject"),
        "topic": "" if _missing(raw.get("topic")) else raw.get("topic"),
        "type": "" if _missing(raw.get("question_type")) else raw.get("question_type"),
        "text": content.get("stem", ""),
    }
    if not _missing(raw.get("marks")):
        record["marks"] = raw.get("marks")
    if not _missing(raw.get("difficulty")):
        record["difficulty"] = raw.get("difficulty")
    stored = _stored_path(raw.get("image_path"), content)
    if stored:
        record["image_path"] = stored
    options = content.get("options")
    if isinstance(options, list) and options:
        record["options"] = options
    answer = raw.get("answer_key_json")
    if isinstance(answer, str) and answer.strip():
        record["answer_key"] = answer.strip()
    elif not _missing(answer):
        return None, "INVALID_RECORD", "question record is not valid"
    return record, "", ""


def _from_export_row(raw: dict[str, object]) -> tuple[dict[str, object] | None, str, str]:
    from .question_bank_adapter import _ALLOWED_KEYS

    unknown = [key for key in raw if key not in _ALLOWED_KEYS]
    if unknown:
        return None, "UNKNOWN_SCHEMA_FIELD", "question record is not valid"
    if _missing(raw.get("id")):
        return None, "MISSING_REQUIRED_FIELD", "question identity is not valid"
    if _missing(raw.get("stem")) and _missing(raw.get("text")):
        return None, "MISSING_REQUIRED_FIELD", "question text is missing"
    if _missing(raw.get("board")) and _missing(raw.get("board_id")):
        return None, "MISSING_REQUIRED_FIELD", "question scope is missing"
    if _missing(raw.get("class")) and _missing(raw.get("class_level")):
        return None, "MISSING_REQUIRED_FIELD", "question scope is missing"
    if _missing(raw.get("subject")):
        return None, "MISSING_REQUIRED_FIELD", "question scope is missing"
    return dict(raw), "", ""


def _content(value: object) -> tuple[dict[str, object] | None, str, str]:
    if _missing(value):
        return None, "MISSING_REQUIRED_FIELD", "question text is missing"
    if not isinstance(value, str):
        return None, "INVALID_RECORD", "question record is not valid"
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None, "INVALID_RECORD", "question record is not valid"
    if not isinstance(parsed, dict):
        return None, "INVALID_RECORD", "question record is not valid"
    unknown = [key for key in parsed if key not in _CONTENT_KEYS]
    if unknown:
        return None, "UNKNOWN_SCHEMA_FIELD", "question record is not valid"
    return parsed, "", ""


def _stored_path(column: object, content: dict[str, object]) -> str:
    if isinstance(column, str) and column.strip():
        return column
    name = content.get("image")
    if isinstance(name, str) and name.strip():
        return "images/" + name.strip()
    return ""


def _mapping(adapted: dict[str, object], asset_root: str | None, asset_root_id: str) -> str:
    manifest = build_image_mapping_manifest(
        [adapted],
        asset_root=asset_root,
        asset_root_id=asset_root_id,
        verified_at="2026-11-10T06:00:00+00:00",
    )
    rows = manifest["rows"]
    if not isinstance(rows, list) or not rows:
        return "UNRESOLVED"
    return str(rows[0]["mapping_status"])


def _changed_fields(existing: dict[str, object], adapted: dict[str, object]) -> list[str]:
    current = _comparable(existing)
    incoming = _comparable(adapted)
    return [name for name in _COMPARED if current[name] != incoming[name]]


def _comparable(row: dict[str, object]) -> dict[str, object]:
    options = row.get("options")
    return {
        "board_id": int(row["board_id"]) if isinstance(row.get("board_id"), int) else row.get("board_id"),
        "class_level": str(row.get("class_level") or ""),
        "subject": str(row.get("subject") or ""),
        "topic": str(row.get("topic") or ""),
        "question_type": str(row.get("question_type") or ""),
        "stem": str(row.get("stem") or ""),
        "bank_marks": row.get("bank_marks"),
        "difficulty": displayed_difficulty(row.get("difficulty")),
        "asset_name": row.get("asset_name") if isinstance(row.get("asset_name"), str) else "",
        "options": tuple(options) if isinstance(options, list) else (),
    }


def _view(
    question_id: int | None,
    classification: str,
    reason: str,
    stored_path: str,
    mapping_status: str,
    changed_fields: list[str],
    adapted: dict[str, object] | None = None,
) -> dict[str, object]:
    difficulty = "UNKNOWN"
    chapter = "UNKNOWN"
    if adapted is not None:
        difficulty = str(adapted.get("difficulty") or "UNKNOWN")
        chapter = str(adapted.get("chapter") or "UNKNOWN")
    return {
        "question_id": question_id,
        "classification": classification,
        "reason": reason,
        "stored_path": stored_path,
        "mapping_status": mapping_status,
        "difficulty": difficulty,
        "chapter": chapter,
        "changed_fields": changed_fields,
    }


def _result(
    preview: dict[str, object],
    batch: str,
    status: str,
    idempotent: bool,
    identities: list[dict[str, int]],
) -> dict[str, object]:
    return {
        "commit_status": status,
        "idempotent": idempotent,
        "import_id": batch,
        "imported_ids": [item["destination_id"] for item in identities] if not idempotent else [],
        "identities": identities,
        "counts": preview.get("counts", {}),
        "schema_status": preview.get("schema_status"),
        "live_import": live_import_block(),
    }


def _store_path_from_raw_for_view(raw: dict[str, object]) -> str:
    value = raw.get("image_path") or raw.get("asset_name") or ""
    return value if isinstance(value, str) else ""


def _raw_path(raw: dict[str, object]) -> str:
    return _store_path_from_raw_for_view(raw)


def _raw_id(raw: dict[str, object]) -> int | None:
    value = raw.get("id")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _missing(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().upper() in {"", "NAN", "NONE", "NULL", "NAT"}
    return False


def _batch_id(value: str) -> str:
    if not isinstance(value, str) or not _BATCH_ID.fullmatch(value):
        raise ValidationError("import batch is not valid")
    return value
