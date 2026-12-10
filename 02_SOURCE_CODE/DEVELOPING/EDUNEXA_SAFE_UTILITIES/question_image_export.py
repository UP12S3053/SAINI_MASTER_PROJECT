# -*- coding: utf-8 -*-
"""Owner-operated export of stored question image paths.

The utility is disabled unless the caller sets enabled=True and passes an
explicit source file. It has no default database path and no HTTP entry.
A live export is not authorized.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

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
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
_SOURCE_TABLE = "questions"
_SOURCE_FIELD = "image_path"
_DERIVATION = "image_path column, or images/ plus content_json.image when image_path is blank"
CSV_NAME = "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.csv"
PROVENANCE_NAME = "EDUNEXA_QUESTION_IMAGE_MAPPING_SOURCE.provenance.json"


def open_read_only_source(path: Path) -> sqlite3.Connection:
    """Open an existing database without creating it and without writing."""
    uri = path.resolve().as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def export_question_image_mapping(
    *,
    enabled: bool = False,
    source_path: str | None = None,
    asset_root: str | None = None,
    output_dir: str | None = None,
    exported_at: str | None = None,
    after_read=None,
    fail_before_publish: bool = False,
) -> dict[str, object]:
    """Export stored image paths. Returns a result and publishes nothing on failure."""
    if enabled is not True:
        return _stopped("disabled", "question image export is disabled")
    source = _configured_file(source_path, "question image source is not configured")
    if isinstance(source, dict):
        return source
    assets = _configured_dir(asset_root, "question image asset root is not configured")
    if isinstance(assets, dict):
        return assets
    destination = _configured_dir(output_dir, "question image output is not configured")
    if isinstance(destination, dict):
        return destination
    if source.suffix.lower() != ".sqlite":
        return _stopped("refused", "question source is not a verified export")
    if not source.is_file():
        return _stopped("refused", "question source was not found")
    before = _sha256(source)
    try:
        connection = open_read_only_source(source)
    except sqlite3.Error:
        return _stopped("refused", "question source is not a verified export", before, _sha256(source))
    try:
        loaded = _load(connection)
    except sqlite3.Error:
        loaded = _problem("question source is not a verified export")
    finally:
        connection.close()
    if after_read is not None:
        after_read(source)
    after = _sha256(source)
    if before != after:
        return _stopped("refused", "source file changed during reading", before, after)
    if loaded["problem"]:
        return _stopped("refused", str(loaded["problem"]), before, after, dict(loaded))
    checked = _validate_rows(loaded["rows"], assets)
    if checked["problem"]:
        return _stopped("refused", str(checked["problem"]), before, after, dict(checked))
    return _publish(
        destination,
        checked["export_rows"],
        checked,
        before,
        after,
        _timestamp(exported_at),
        fail_before_publish,
    )


def main(environ: dict[str, str] | None = None) -> int:
    """Run from the owner environment. Missing variables leave the utility disabled."""
    env = os.environ if environ is None else environ
    result = export_question_image_mapping(
        enabled=env.get("EDUNEXA_QUESTION_IMAGE_EXPORT") == "1",
        source_path=env.get("EDUNEXA_QUESTION_IMAGE_SOURCE"),
        asset_root=env.get("EDUNEXA_QUESTION_IMAGE_ASSET_ROOT"),
        output_dir=env.get("EDUNEXA_QUESTION_IMAGE_OUTPUT"),
    )
    return 0 if result["status"] == "passed" else 1


def _configured_file(value: str | None, missing: str) -> Path | dict[str, object]:
    if not isinstance(value, str) or not value.strip():
        return _stopped("refused", missing)
    return Path(value)


def _configured_dir(value: str | None, missing: str) -> Path | dict[str, object]:
    if not isinstance(value, str) or not value.strip():
        return _stopped("refused", missing)
    path = Path(value)
    if not path.is_dir():
        return _stopped("refused", missing)
    return path


def _load(connection: sqlite3.Connection) -> dict[str, object]:
    names = [str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    if _SOURCE_TABLE not in names:
        return _problem("question source table is missing")
    found = [str(row[1]) for row in connection.execute("PRAGMA table_info(questions)")]
    missing = [name for name in REQUIRED_QUESTION_COLUMNS if name not in found]
    unknown = [name for name in found if name not in REQUIRED_QUESTION_COLUMNS]
    if missing:
        return _problem("question source schema is missing a column", missing_columns=missing)
    if unknown:
        return _problem("question source schema has an unknown field", unknown_columns=unknown)
    fetched = connection.execute(
        "SELECT id, question_type, content_json, image_path FROM questions"
    ).fetchall()
    rows = []
    for record in fetched:
        question_id = _question_id(record["id"])
        if question_id is None:
            return _problem("question identity is not valid")
        derived = _derive(record["question_type"], record["image_path"], record["content_json"])
        if derived["problem"]:
            return _problem(str(derived["problem"]), blocked_ids=[question_id])
        rows.append(
            {
                "question_id": question_id,
                "relative_path": derived["relative_path"],
                "method": derived["method"],
            }
        )
    return {"problem": "", "rows": rows, "questions_seen": len(fetched)}


def _validate_rows(rows: list[dict[str, object]], asset_root: Path) -> dict[str, object]:
    grouped: dict[int, list[str | None]] = {}
    methods: dict[int, str] = {}
    for row in rows:
        question_id = int(row["question_id"])
        path = row["relative_path"] if isinstance(row["relative_path"], str) else None
        grouped.setdefault(question_id, []).append(path)
        methods[question_id] = str(row["method"])
    export_rows: list[tuple[int, str, str]] = []
    omitted = 0
    from_column = 0
    from_content = 0
    for question_id in sorted(grouped):
        paths = grouped[question_id]
        if len(paths) > 1:
            distinct = {item for item in paths}
            reason = "conflicting image paths" if len(distinct) > 1 else "question identity is duplicated"
            return _problem(reason, blocked_ids=[question_id])
        relative = paths[0]
        if relative is None:
            omitted += 1
            continue
        lexical = _lexical_path(relative)
        if lexical:
            return _problem(lexical, blocked_ids=[question_id])
        location = _location(asset_root, relative)
        if location:
            return _problem(location, blocked_ids=[question_id])
        method = methods[question_id]
        if method == "image_path":
            from_column += 1
        elif method == "content_image":
            from_content += 1
        export_rows.append((question_id, relative, method))
    export_rows.sort(key=lambda item: item[0])
    return {
        "problem": "",
        "export_rows": export_rows,
        "questions_seen": len(rows),
        "omitted_without_path": omitted,
        "rows_from_image_path_column": from_column,
        "rows_from_content_image_name": from_content,
    }


def _derive(question_type: object, column: object, content_json: object) -> dict[str, object]:
    content, problem = _content(content_json)
    if problem:
        return {"problem": problem, "relative_path": None, "method": ""}
    if isinstance(column, str) and column.strip():
        return {"problem": "", "relative_path": column.strip(), "method": "image_path"}
    if column not in (None, "") and not isinstance(column, str):
        return {"problem": "question record is not valid", "relative_path": None, "method": ""}
    image_name = content.get("image")
    if isinstance(image_name, str) and image_name.strip():
        return {"problem": "", "relative_path": "images/" + image_name.strip(), "method": "content_image"}
    if isinstance(question_type, str) and question_type.strip().lower() == "image":
        return {"problem": "image path is missing", "relative_path": None, "method": ""}
    return {"problem": "", "relative_path": None, "method": "not_required"}


def _content(value: object) -> tuple[dict[str, object], str]:
    if value is None:
        return {}, ""
    if not isinstance(value, str) or not value.strip():
        return {}, ""
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}, "question record is not valid"
    if not isinstance(parsed, dict):
        return {}, "question record is not valid"
    if any(key not in _CONTENT_KEYS for key in parsed):
        return {}, "question record is not valid"
    return parsed, ""


def _question_id(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _lexical_path(relative: str) -> str:
    raw = Path(relative)
    if raw.is_absolute():
        return "absolute paths are rejected"
    if raw.drive:
        return "drive prefixes are rejected"
    if ".." in raw.parts:
        return "path traversal is rejected"
    if raw.suffix.lower() not in _IMAGE_SUFFIXES:
        return "question record is not valid"
    return ""


def _location(asset_root: Path, relative: str) -> str:
    root = asset_root.resolve()
    candidate = (root / Path(relative)).resolve()
    if candidate != root and root not in candidate.parents:
        return "asset path leaves the asset root"
    if not candidate.is_file():
        return "image reference is missing"
    return ""


def _publish(
    destination: Path,
    export_rows: list[tuple[int, str, str]],
    checked: dict[str, object],
    before: str,
    after: str,
    exported_at: str,
    fail_before_publish: bool,
) -> dict[str, object]:
    csv_final = destination / CSV_NAME
    provenance_final = destination / PROVENANCE_NAME
    csv_partial = destination / (CSV_NAME + ".partial")
    provenance_partial = destination / (PROVENANCE_NAME + ".partial")
    occupied = (csv_final, provenance_final, csv_partial, provenance_partial)
    if any(path.exists() for path in occupied):
        return _stopped("refused", "output file already exists", before, after)
    payload = _csv_bytes([(question_id, relative) for question_id, relative, _method in export_rows])
    digest = hashlib.sha256(payload).hexdigest()
    provenance = _provenance(checked, digest, before, after, exported_at, len(export_rows))
    try:
        _write_bytes(csv_partial, payload)
        if fail_before_publish:
            raise OSError("export was not published")
        encoded = json.dumps(provenance, indent=2, sort_keys=True).encode("utf-8") + b"\n"
        _write_bytes(provenance_partial, encoded)
        if _sha256(csv_partial) != digest:
            raise OSError("export was not published")
        confirmed = json.loads(provenance_partial.read_text(encoding="utf-8"))
        if confirmed.get("sha256") != digest or confirmed.get("exported_row_count") != len(export_rows):
            raise OSError("export was not published")
        os.replace(csv_partial, csv_final)
        try:
            os.replace(provenance_partial, provenance_final)
        except OSError:
            if csv_final.exists() and not provenance_final.exists():
                csv_final.unlink()
            raise
    except OSError:
        for partial in (csv_partial, provenance_partial):
            if partial.exists():
                partial.unlink()
        return _stopped("refused", "export was not published", before, after)
    return {
        "status": "passed",
        "validation_result": "passed",
        "reason": "",
        "published": True,
        "csv_path": str(csv_final),
        "provenance_path": str(provenance_final),
        "exported_row_count": len(export_rows),
        "sha256": digest,
        "source_sha256_before": before,
        "source_sha256_after": after,
        "source_hash_changed": False,
        "questions_seen": checked["questions_seen"],
        "omitted_without_path": checked["omitted_without_path"],
    }


def _provenance(
    checked: dict[str, object],
    digest: str,
    before: str,
    after: str,
    exported_at: str,
    exported_row_count: int,
) -> dict[str, object]:
    return {
        "source_table": _SOURCE_TABLE,
        "export_timestamp": exported_at,
        "exported_row_count": exported_row_count,
        "sha256": digest,
        "source_image_path_field": _SOURCE_FIELD,
        "path_derivation_method": _DERIVATION,
        "relative_path_from_stored_record": True,
        "source_sha256_before": before,
        "source_sha256_after": after,
        "validation_result": "passed",
        "filename_scan": False,
        "questions_seen": checked["questions_seen"],
        "omitted_without_path": checked["omitted_without_path"],
        "rows_from_image_path_column": checked["rows_from_image_path_column"],
        "rows_from_content_image_name": checked["rows_from_content_image_name"],
    }


def _csv_bytes(rows: list[tuple[int, str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(["question_id", "relative_path"])
    for question_id, relative in rows:
        writer.writerow([question_id, relative])
    return buffer.getvalue().encode("utf-8")


def _write_bytes(path: Path, payload: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def _problem(
    reason: str,
    *,
    missing_columns: list[str] | None = None,
    unknown_columns: list[str] | None = None,
    blocked_ids: list[int] | None = None,
) -> dict[str, object]:
    return {
        "problem": reason,
        "rows": [],
        "questions_seen": 0,
        "missing_columns": missing_columns or [],
        "unknown_columns": unknown_columns or [],
        "blocked_ids": blocked_ids or [],
        "export_rows": [],
        "omitted_without_path": 0,
        "rows_from_image_path_column": 0,
        "rows_from_content_image_name": 0,
    }


def _stopped(
    status: str,
    reason: str,
    before: str = "",
    after: str = "",
    details: dict[str, object] | None = None,
) -> dict[str, object]:
    extra = details or {}
    return {
        "status": status,
        "validation_result": "refused" if status == "refused" else status,
        "reason": reason,
        "published": False,
        "csv_path": "",
        "provenance_path": "",
        "exported_row_count": 0,
        "sha256": "",
        "source_sha256_before": before,
        "source_sha256_after": after,
        "source_hash_changed": bool(before and after and before != after),
        "missing_columns": list(extra.get("missing_columns", [])),
        "unknown_columns": list(extra.get("unknown_columns", [])),
        "blocked_ids": list(extra.get("blocked_ids", [])),
    }


def _timestamp(value: str | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    if not isinstance(value, str) or not value.strip():
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return value.strip()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
