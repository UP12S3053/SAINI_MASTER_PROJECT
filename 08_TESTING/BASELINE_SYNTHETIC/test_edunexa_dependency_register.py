# -*- coding: utf-8 -*-
"""Checks for the file dependency register. It does not import the application."""
from __future__ import annotations

import csv
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEVELOPING = ROOT / "02_SOURCE_CODE" / "DEVELOPING"
sys.path.insert(0, str(DEVELOPING))

from PROJECT_GOVERNANCE.emit import IMPACT_COLUMNS, INDEX_COLUMNS, RELATION_COLUMNS, write_registers  # noqa: E402
from PROJECT_GOVERNANCE.history import (  # noqa: E402
    HISTORY_COLUMNS,
    DuplicateChangeError,
    DuplicateFileIdError,
    HistoryIntegrityError,
    append_change,
    audit_changes,
    claim_file_id,
    establish_baseline,
    register_change,
    sha256_file,
)
from PROJECT_GOVERNANCE.scan import discover, file_id  # noqa: E402

DOCS = ROOT / "01_DOCUMENTATION" / "EDUNEXA_MASTER_CONSOLIDATION"
INDEX = DOCS / "EDUNEXA_FILE_INDEX.csv"
RELATIONS = DOCS / "EDUNEXA_FILE_DEPENDENCY_RELATIONSHIPS.csv"
IMPACTS = DOCS / "EDUNEXA_FILE_CHANGE_IMPACT.csv"
MASTER = DOCS / "EDUNEXA_MASTER_FILE_DEPENDENCY_IMPACT_REGISTER.md"
POLICY = DOCS / "EDUNEXA_ENGINEERING_CHANGE_CONTROL_POLICY.md"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _header(path: Path) -> list[str]:
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


class DependencyRegisterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.scan = discover(ROOT)
        cls.index = _rows(INDEX)
        cls.relations = _rows(RELATIONS)
        cls.impacts = _rows(IMPACTS)
        cls.master = MASTER.read_text(encoding="utf-8")
        cls.policy = POLICY.read_text(encoding="utf-8")

    def test_inventory_matches_the_tree_and_ids_are_unique(self) -> None:
        self.assertEqual(_header(INDEX), list(INDEX_COLUMNS))
        disk = {item.path for item in self.scan.items}
        registered = [row["path"] for row in self.index]
        self.assertEqual(sorted(registered), sorted(disk))
        self.assertEqual(len(registered), len(set(registered)))
        ids = [row["file_id"] for row in self.index]
        self.assertEqual(len(ids), len(set(ids)))
        for row in self.index:
            self.assertTrue((ROOT / row["path"]).is_file(), row["path"])
            self.assertFalse(row["path"].lower().startswith("c:/windows"))

    def test_relationships_are_unique_and_labeled(self) -> None:
        self.assertEqual(_header(RELATIONS), list(RELATION_COLUMNS))
        ids = [row["relationship_id"] for row in self.relations]
        self.assertEqual(len(ids), len(set(ids)))
        known = {row["file_id"] for row in self.index}
        for row in self.relations:
            self.assertIn(row["direct_or_transitive"], {"direct", "transitive"})
            self.assertIn(row["source_file_id"], known)
            if row["status"] == "CONFIRMED":
                self.assertIn(row["target_file_id"], known)
                self.assertTrue((ROOT / row["target_path"]).is_file())
            if row["relationship_type"] == "TRANSITIVE_IMPORT":
                self.assertEqual(row["direct_or_transitive"], "transitive")
            if row["relationship_type"] == "DIRECT_IMPORT":
                self.assertEqual(row["direct_or_transitive"], "direct")
            self.assertNotIn(row["status"], {"PLANNED"})

    def test_critical_files_have_impacts_tests_and_dossiers(self) -> None:
        self.assertEqual(_header(IMPACTS), list(IMPACT_COLUMNS))
        critical = [row for row in self.index if row["criticality"] == "CRITICAL"]
        self.assertGreater(len(critical), 0)
        for row in critical:
            impacts = [item for item in self.impacts if item["file_id"] == row["file_id"]]
            directions = {item["positive_or_negative"] for item in impacts}
            self.assertIn("positive", directions, row["path"])
            self.assertIn("negative", directions, row["path"])
            tests = {item["required_test"] for item in impacts}
            self.assertFalse(any(test in {"", "MISSING"} for test in tests), row["path"])
            for test in tests:
                self.assertTrue((ROOT / test).is_file(), test)
            self.assertIn(row["path"], self.master)
        engines = [item for item in self.index if item["path"].endswith("document_engine/idcard/idcard_service.py")]
        self.assertEqual(engines[0]["status"], "IMPLEMENTED_SYNTHETIC")
        self.assertIn("UNRESOLVED", self.master)
        self.assertIn("IMPLEMENTED_SYNTHETIC", self.master)
        self.assertNotIn("synthetic-pass", self.master)
        self.assertNotIn("synthetic-secret", self.master)

    def test_policy_requires_the_register_before_approval(self) -> None:
        for step in ("Identify the target file.", "Update the dependency register.", "Report whether the change is safe"):
            self.assertIn(step, self.policy)
        self.assertIn("UNREGISTERED CHANGE", self.policy)
        self.assertIn("COMPLETE", self.policy)
        self.assertIn("कोई भी नई फ़ाइल बने", self.policy)
        self.assertIn("append-only", self.policy)


def _change(change_id: str, file_path: str, digest: str, kind: str = "MODIFY") -> dict[str, str]:
    return {
        "change_id": change_id,
        "file_id": file_id(file_path),
        "old_path": file_path,
        "new_path": file_path,
        "change_type": kind,
        "previous_sha256": digest,
        "new_sha256": digest,
        "reason": "synthetic lifecycle",
        "dependency_review": "reviewed",
        "predicted_impact": "local",
        "actual_impact": "local",
        "test_results": "synthetic",
        "registration_status": "REGISTERED",
    }


class ChangeControlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.docs = self.root / "control"
        self.note = self.root / "note.txt"
        self.note.write_text("alpha\n", encoding="utf-8")
        establish_baseline(self.root, self.docs)

    def test_create_modify_delete_and_rename_are_not_approved(self) -> None:
        created = self.root / "fresh.txt"
        created.write_text("new\n", encoding="utf-8")
        self.assertIn("NEW_FILE", {item["status"] for item in audit_changes(self.root, self.docs)})
        created.unlink()
        self.note.write_text("beta\n", encoding="utf-8")
        modified = [item for item in audit_changes(self.root, self.docs) if item["new_path"] == "note.txt"][0]
        self.assertEqual(modified["status"], "UNREGISTERED_CHANGE")
        self.assertEqual(modified["change_type"], "MODIFIED_FILE")
        self.assertEqual(modified["approved"], "no")
        self.assertNotEqual(modified["previous_sha256"], modified["new_sha256"])
        self.note.write_text("alpha\n", encoding="utf-8")
        self.note.rename(self.root / "renamed.txt")
        renamed = [item for item in audit_changes(self.root, self.docs) if item["status"] == "RENAMED_CANDIDATE"][0]
        self.assertEqual(renamed["old_path"], "note.txt")
        self.assertEqual(renamed["new_path"], "renamed.txt")
        (self.root / "renamed.txt").unlink()
        deleted = [item for item in audit_changes(self.root, self.docs) if item["status"] == "DELETED_FILE"][0]
        self.assertEqual(deleted["old_path"], "note.txt")
        self.assertIn("GOV-BASELINE", (self.docs / "EDUNEXA_CHANGE_HISTORY.csv").read_text(encoding="utf-8"))

    def test_unregistered_hash_dependency_and_duplicates(self) -> None:
        digest = sha256_file(self.note)
        self.assertEqual(digest, hashlib.sha256(self.note.read_bytes()).hexdigest())
        self.note.write_bytes(b"changed-bytes\n")
        finding = [item for item in audit_changes(self.root, self.docs) if item["status"] == "UNREGISTERED_CHANGE"][0]
        self.assertNotIn(b"changed-bytes", str(finding).encode("utf-8"))
        recorded = _change("CHG-HASH", "note.txt", digest)
        recorded["new_sha256"] = sha256_file(self.note)
        append_change(self.docs / "EDUNEXA_CHANGE_HISTORY.csv", recorded)
        registered = [item for item in audit_changes(self.root, self.docs) if item["new_path"] == "note.txt"][0]
        self.assertEqual(registered["status"], "REGISTERED_CHANGE")
        self.assertEqual(registered["approved"], "no")
        self.note.write_text("alpha\n", encoding="utf-8")
        (self.root / "helper.py").write_text("value = 1\n", encoding="utf-8")
        (self.root / "app.py").write_text("value = 1\n", encoding="utf-8")
        establish_root = Path(tempfile.mkdtemp())
        docs = establish_root / "control"
        (establish_root / "helper.py").write_text("value = 1\n", encoding="utf-8")
        (establish_root / "app.py").write_text("value = 1\n", encoding="utf-8")
        establish_baseline(establish_root, docs)
        (establish_root / "app.py").write_text("import helper\nvalue = 1\n", encoding="utf-8")
        added = {item["change_type"] for item in audit_changes(establish_root, docs)}
        self.assertIn("DEPENDENCY_ADDED", added)
        removal_root = Path(tempfile.mkdtemp())
        removal_docs = removal_root / "control"
        (removal_root / "helper.py").write_text("value = 1\n", encoding="utf-8")
        (removal_root / "app.py").write_text("import helper\nvalue = 1\n", encoding="utf-8")
        establish_baseline(removal_root, removal_docs)
        (removal_root / "app.py").write_text("value = 1\n", encoding="utf-8")
        removed = {item["change_type"] for item in audit_changes(removal_root, removal_docs)}
        self.assertIn("DEPENDENCY_REMOVED", removed)
        record = _change("CHG-1", "note.txt", sha256_file(self.note))
        register_change(self.root, self.docs, record)
        with self.assertRaises(DuplicateChangeError):
            register_change(self.root, self.docs, record)
        assigned: dict[str, str] = {}
        claim_file_id(assigned, "F-same", "one.txt")
        with self.assertRaises(DuplicateFileIdError):
            claim_file_id(assigned, "F-same", "two.txt")
        first = _change("CHG-CREATE", "fresh.txt", "abc", "CREATE")
        first["new_path"] = "fresh.txt"
        (self.root / "fresh.txt").write_text("fresh\n", encoding="utf-8")
        first["new_sha256"] = sha256_file(self.root / "fresh.txt")
        register_change(self.root, self.docs, first)
        second = dict(first)
        second["change_id"] = "CHG-CREATE-2"
        second["new_path"] = "other.txt"
        with self.assertRaises(DuplicateFileIdError):
            register_change(self.root, self.docs, second)

    def test_scanner_and_emit_are_idempotent_and_fail_closed(self) -> None:
        first = discover(self.root)
        second = discover(self.root)
        self.assertEqual([item.file_id for item in first.items], [item.file_id for item in second.items])
        self.assertEqual([edge.relationship_id for edge in first.relationships], [edge.relationship_id for edge in second.relationships])
        project = Path(tempfile.mkdtemp())
        (project / "kept.txt").write_text("kept\n", encoding="utf-8")
        write_registers(project)
        history = project / "01_DOCUMENTATION" / "EDUNEXA_MASTER_CONSOLIDATION" / "EDUNEXA_CHANGE_HISTORY.csv"
        index = project / "01_DOCUMENTATION" / "EDUNEXA_MASTER_CONSOLIDATION" / "EDUNEXA_FILE_INDEX.csv"
        before = history.read_text(encoding="utf-8")
        write_registers(project)
        stable_index = index.read_text(encoding="utf-8")
        write_registers(project)
        self.assertEqual(history.read_text(encoding="utf-8"), before)
        self.assertEqual(index.read_text(encoding="utf-8"), stable_index)
        self.assertEqual(before.count("GOV-BASELINE"), 1)
        self.assertEqual(tuple(next(csv.DictReader(before.splitlines())).keys()), HISTORY_COLUMNS)
        history.write_text(before + "partial", encoding="utf-8")
        with self.assertRaises(HistoryIntegrityError):
            append_change(history, _change("CHG-BROKEN", "kept.txt", "abc"))
        self.assertIn("GOV-BASELINE", history.read_text(encoding="utf-8"))
        self.assertNotIn("CHG-BROKEN", history.read_text(encoding="utf-8"))
        nested = self.root / "__pycache__"
        nested.mkdir()
        (nested / "cached.pyc").write_bytes(b"pyc")
        (self.root / ".venv" / "lib").mkdir(parents=True)
        (self.root / ".venv" / "lib" / "third.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "pkg.py").write_text("x = 1\n", encoding="utf-8")
        paths = {item.path for item in discover(self.root).items}
        self.assertNotIn("__pycache__/cached.pyc", paths)
        self.assertFalse(any(".venv/" in path or "node_modules/" in path for path in paths))
        (self.root / "copy-a.txt").write_text("alpha\n", encoding="utf-8")
        (self.root / "copy-b.txt").write_text("alpha\n", encoding="utf-8")
        self.note.unlink()
        self.assertIn("UNKNOWN_CHANGE", {item["status"] for item in audit_changes(self.root, self.docs)})
        (self.root / "secret.txt").write_text("TOKEN-SECRET-VALUE\n", encoding="utf-8")
        rendered = str(audit_changes(self.root, self.docs))
        self.assertNotIn("TOKEN-SECRET-VALUE", rendered)
        self.assertNotIn("TOKEN-SECRET-VALUE", (self.docs / "EDUNEXA_CHANGE_HISTORY.csv").read_text(encoding="utf-8"))
