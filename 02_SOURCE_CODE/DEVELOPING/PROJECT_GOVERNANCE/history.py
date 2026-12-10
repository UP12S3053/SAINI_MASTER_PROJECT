# -*- coding: utf-8 -*-
"""Append-only change history and drift audit.

A scan can report a change. It cannot approve one. Baseline hashes change
only when register_change accepts a record.
"""
from __future__ import annotations

import csv
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

from .scan import discover

HISTORY_NAME = "EDUNEXA_CHANGE_HISTORY.csv"
BASELINE_NAME = "EDUNEXA_FILE_BASELINE.csv"
RELATION_BASELINE_NAME = "EDUNEXA_RELATION_BASELINE.csv"
HISTORY_COLUMNS = (
    "change_id",
    "file_id",
    "old_path",
    "new_path",
    "change_type",
    "previous_sha256",
    "new_sha256",
    "timestamp",
    "reason",
    "dependency_review",
    "predicted_impact",
    "actual_impact",
    "test_results",
    "registration_status",
)
_EMIT_OUTPUTS = frozenset(
    {
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/EDUNEXA_FILE_INDEX.csv",
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/EDUNEXA_FILE_DEPENDENCY_RELATIONSHIPS.csv",
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/EDUNEXA_FILE_CHANGE_IMPACT.csv",
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/EDUNEXA_MASTER_FILE_DEPENDENCY_IMPACT_REGISTER.md",
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/EDUNEXA_DEPENDENCY_GOVERNANCE_IMPLEMENTATION_REPORT.md",
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/" + HISTORY_NAME,
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/" + BASELINE_NAME,
        "01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION/" + RELATION_BASELINE_NAME,
    }
)


class GovernanceError(Exception):
    """The history store refused a write."""


class DuplicateChangeError(GovernanceError):
    """The change id is already present."""


class DuplicateFileIdError(GovernanceError):
    """The file id is already bound to another path."""


class HistoryIntegrityError(GovernanceError):
    """The history file is truncated or contradictory."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_history(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        raise HistoryIntegrityError("history is truncated")
    rows = list(csv.DictReader(text.splitlines()))
    if rows and tuple(rows[0].keys()) != HISTORY_COLUMNS:
        raise HistoryIntegrityError("history columns are not the required set")
    seen: set[str] = set()
    for row in rows:
        if any(row.get(column) is None or row.get(column) == "" and column == "change_id" for column in ("change_id",)):
            raise HistoryIntegrityError("history row is incomplete")
        if len(row) != len(HISTORY_COLUMNS) or any(row.get(column) is None for column in HISTORY_COLUMNS):
            raise HistoryIntegrityError("history row is incomplete")
        if row["change_id"] in seen:
            raise HistoryIntegrityError("duplicate change id in history")
        seen.add(row["change_id"])
    return rows


def append_change(path: Path, record: dict[str, str]) -> None:
    normalized = {column: str(record.get(column, "")) for column in HISTORY_COLUMNS}
    if not normalized["change_id"] or not normalized["file_id"] or not normalized["change_type"]:
        raise GovernanceError("change id, file id, and change type are required")
    if normalized["registration_status"] == "APPROVED":
        raise GovernanceError("a scan cannot approve a change")
    existing = load_history(path)
    if any(row["change_id"] == normalized["change_id"] for row in existing):
        raise DuplicateChangeError("duplicate change id")
    if normalized["change_type"] == "CREATE":
        for row in existing:
            if row["file_id"] == normalized["file_id"] and row["change_type"] == "CREATE" and row["new_path"] != normalized["new_path"]:
                raise DuplicateFileIdError("duplicate file id")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".csv.partial")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=HISTORY_COLUMNS, lineterminator="\n")
            writer.writeheader()
            for row in existing:
                writer.writerow({column: row[column] for column in HISTORY_COLUMNS})
            writer.writerow(normalized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        if temporary.exists():
            temporary.unlink()
        raise


def claim_file_id(assigned: dict[str, str], file_id: str, path: str) -> None:
    current = assigned.get(file_id)
    if current is not None and current != path:
        raise DuplicateFileIdError("duplicate file id")
    assigned[file_id] = path


def establish_baseline(root: Path, docs: Path) -> bool:
    """Write the first snapshot. A second call does not append another baseline row."""
    history_path = docs / HISTORY_NAME
    existing = load_history(history_path) if history_path.exists() else []
    if any(row["change_id"] == "GOV-BASELINE" for row in existing) and (docs / BASELINE_NAME).exists():
        return False
    rows, relations = _snapshot(root, docs)
    _write_rows(docs / BASELINE_NAME, ("file_id", "path", "sha256"), rows)
    _write_rows(docs / RELATION_BASELINE_NAME, ("source_path", "target_path", "relationship_type"), relations)
    append_change(
        history_path,
        _record(
            change_id="GOV-BASELINE",
            file_id="BASELINE",
            old_path="",
            new_path="",
            change_type="BASELINE",
            previous_sha256="",
            new_sha256="",
            reason="Initial snapshot of file hashes. This is not feature approval.",
            dependency_review="direct imports snapshotted",
            predicted_impact="none",
            actual_impact="baseline written",
            test_results="not run",
            registration_status="REGISTERED",
        ),
    )
    return True


def register_change(root: Path, docs: Path, record: dict[str, str]) -> None:
    """Append one change and move the baseline to the registered hash or path."""
    rows = _read_rows(docs / BASELINE_NAME)
    kind = record.get("change_type", "")
    file_id = record.get("file_id", "")
    if kind == "CREATE" and any(row["file_id"] == file_id and row["path"] != record.get("new_path", "") for row in rows):
        raise DuplicateFileIdError("duplicate file id")
    append_change(docs / HISTORY_NAME, _record(**record))
    if kind == "CREATE":
        rows.append({"file_id": file_id, "path": record.get("new_path", ""), "sha256": record.get("new_sha256", "")})
    elif kind == "MODIFY":
        for row in rows:
            if row["path"] == record.get("new_path", record.get("old_path", "")):
                row["sha256"] = record.get("new_sha256", "")
    elif kind == "DELETE":
        rows = [row for row in rows if row["path"] != record.get("old_path", "")]
    elif kind == "RENAME":
        for row in rows:
            if row["path"] == record.get("old_path", ""):
                row["path"] = record.get("new_path", "")
                row["sha256"] = record.get("new_sha256", row["sha256"])
    _write_rows(docs / BASELINE_NAME, ("file_id", "path", "sha256"), rows)


def audit_changes(root: Path, docs: Path) -> list[dict[str, str]]:
    """Compare the tree with the baseline. Nothing returned here is approved."""
    if not (docs / BASELINE_NAME).exists():
        raise HistoryIntegrityError("baseline is missing")
    load_history(docs / HISTORY_NAME)
    baseline = _read_rows(docs / BASELINE_NAME)
    relations = _read_rows(docs / RELATION_BASELINE_NAME) if (docs / RELATION_BASELINE_NAME).exists() else []
    current_files, current_relations = _snapshot(root, docs)
    by_path = {row["path"]: row for row in baseline}
    disk = {row["path"]: row for row in current_files}
    findings: list[dict[str, str]] = []
    consumed_new: set[str] = set()
    consumed_old: set[str] = set()
    for path, row in by_path.items():
        if path in disk:
            continue
        matches = [candidate for candidate, item in disk.items() if item["sha256"] == row["sha256"] and candidate not in by_path]
        if len(matches) == 1:
            findings.append(_finding("RENAMED_CANDIDATE", row["path"], matches[0], row["sha256"], disk[matches[0]]["sha256"], row["file_id"], "RENAME"))
            consumed_old.add(path)
            consumed_new.add(matches[0])
        elif len(matches) > 1:
            findings.append(_finding("UNKNOWN_CHANGE", path, "", row["sha256"], "", row["file_id"], "AMBIGUOUS"))
            consumed_old.add(path)
        else:
            findings.append(_finding("DELETED_FILE", path, "", row["sha256"], "", row["file_id"], "DELETE"))
            consumed_old.add(path)
    registered = {
        (row["new_path"], row["new_sha256"])
        for row in load_history(docs / HISTORY_NAME)
        if row["registration_status"] == "REGISTERED"
    }
    for path, row in disk.items():
        if path in consumed_new:
            continue
        if path not in by_path:
            findings.append(_finding("NEW_FILE", "", path, "", row["sha256"], row["file_id"], "CREATE"))
            continue
        if row["sha256"] != by_path[path]["sha256"]:
            status = "REGISTERED_CHANGE" if (path, row["sha256"]) in registered else "UNREGISTERED_CHANGE"
            findings.append(_finding(status, path, path, by_path[path]["sha256"], row["sha256"], row["file_id"], "MODIFIED_FILE"))
    previous = {(row["source_path"], row["target_path"], row["relationship_type"]) for row in relations}
    now = {(row["source_path"], row["target_path"], row["relationship_type"]) for row in current_relations}
    for edge in sorted(now - previous):
        findings.append(_finding("DEPENDENCY_CHANGE", edge[0], edge[1], "", "", "DEPENDENCY", "DEPENDENCY_ADDED"))
    for edge in sorted(previous - now):
        findings.append(_finding("DEPENDENCY_CHANGE", edge[0], edge[1], "", "", "DEPENDENCY", "DEPENDENCY_REMOVED"))
    return findings


def _snapshot(root: Path, docs: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    scan = discover(root)
    docs_name = docs.name
    files = []
    for item in scan.items:
        if item.path in _EMIT_OUTPUTS or item.path.startswith(docs_name + "/") and docs.parent == root:
            # Relative docs inside a synthetic root use the docs path as given.
            pass
        full = root / item.path
        if _ignored(root, docs, item.path):
            continue
        files.append({"file_id": item.file_id, "path": item.path, "sha256": sha256_file(full)})
    relations = [
        {"source_path": edge.source_path, "target_path": edge.target_path, "relationship_type": edge.relationship_type}
        for edge in scan.relationships
        if edge.status == "CONFIRMED" and edge.direct_or_transitive == "direct" and not _ignored(root, docs, edge.source_path)
    ]
    return files, relations


def _ignored(root: Path, docs: Path, path: str) -> bool:
    if path in _EMIT_OUTPUTS:
        return True
    try:
        relative_docs = docs.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        relative_docs = ""
    if relative_docs and (path == relative_docs + "/" + HISTORY_NAME or path == relative_docs + "/" + BASELINE_NAME or path == relative_docs + "/" + RELATION_BASELINE_NAME):
        return True
    return False


def _finding(status: str, old_path: str, new_path: str, previous: str, current: str, file_id: str, change_type: str) -> dict[str, str]:
    return {
        "status": status,
        "change_type": change_type,
        "file_id": file_id,
        "old_path": old_path,
        "new_path": new_path,
        "previous_sha256": previous,
        "new_sha256": current,
        "review_required": "yes",
        "approved": "no",
    }


def _record(**fields: str) -> dict[str, str]:
    payload = {column: "" for column in HISTORY_COLUMNS}
    payload.update(fields)
    payload["timestamp"] = fields.get("timestamp") or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    payload["registration_status"] = fields.get("registration_status") or "REGISTERED"
    return payload


def _read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_rows(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".partial")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})
    os.replace(temporary, path)
