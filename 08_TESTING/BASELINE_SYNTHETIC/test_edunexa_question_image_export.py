# -*- coding: utf-8 -*-
"""Synthetic tests for the isolated question-image export utility."""
from __future__ import annotations

import ast
import csv
import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

PLATFORM = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "EDUNEXA_PLATFORM"
)
UTILITY_PATH = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "EDUNEXA_SAFE_UTILITIES"
    / "question_image_export.py"
)
sys.path.insert(0, str(PLATFORM.parent))

from EDUNEXA_PLATFORM.question_bank_import import REQUIRED_QUESTION_COLUMNS  # noqa: E402


def _load_utility():
    spec = importlib.util.spec_from_file_location("question_image_export", UTILITY_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("export utility could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EXPORT = _load_utility()
COLUMNS = (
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


class QuestionImageExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.assets = self.root / "assets"
        self.output = self.root / "out"
        self.assets.mkdir()
        self.output.mkdir()
        (self.assets / "images").mkdir()

    def test_column_contract_matches_the_importer(self) -> None:
        self.assertEqual(EXPORT.REQUIRED_QUESTION_COLUMNS, REQUIRED_QUESTION_COLUMNS)
        self.assertEqual(COLUMNS, REQUIRED_QUESTION_COLUMNS)

    def test_successful_export(self) -> None:
        self._file("sheet.png")
        self._file("images/nested.png")
        self._file("dir/a,b.png")
        self._file("orphan.png")
        source = self._database(
            [
                _row(180107, "image", {"stem": "Nested", "image": "nested.png"}, None),
                _row(180100, "mcq", {"stem": "Text only"}, None),
                _row(180101, "image", {"stem": "Picture", "image": "ignored.png"}, "sheet.png"),
                _row(180110, "image", {"stem": "Comma"}, "dir/a,b.png"),
            ]
        )
        before = _sha(source)
        result = self._export(source)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["exported_row_count"], 3)
        self.assertEqual(result["omitted_without_path"], 1)
        csv_path = Path(str(result["csv_path"]))
        text = csv_path.read_text(encoding="utf-8")
        self.assertFalse(text.encode("utf-8").startswith(b"\xef\xbb\xbf"))
        self.assertEqual(
            text,
            "question_id,relative_path\n"
            "180101,sheet.png\n"
            '180107,images/nested.png\n'
            '180110,"dir/a,b.png"\n',
        )
        self.assertNotIn("orphan.png", text)
        self.assertNotIn("ignored.png", text)
        self.assertEqual(_sha(source), before)

    def test_disabled_by_default(self) -> None:
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "sheet.png")])
        before = _sha(source)
        result = EXPORT.export_question_image_mapping()
        self.assertEqual(result["status"], "disabled")
        self.assertFalse(result["published"])
        self.assertEqual(_sha(source), before)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_missing_enable_flag(self) -> None:
        source = self._database([_row(180101, "mcq", {"stem": "Text"}, None)])
        result = EXPORT.export_question_image_mapping(
            source_path=str(source),
            asset_root=str(self.assets),
            output_dir=str(self.output),
        )
        self.assertEqual(result["status"], "disabled")
        self.assertEqual(result["reason"], "question image export is disabled")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_missing_configured_database_path(self) -> None:
        result = EXPORT.export_question_image_mapping(
            enabled=True,
            asset_root=str(self.assets),
            output_dir=str(self.output),
        )
        self.assertEqual(result["status"], "refused")
        self.assertEqual(result["reason"], "question image source is not configured")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_invalid_database_path(self) -> None:
        missing = self.root / "missing.sqlite"
        result = self._export(missing)
        self.assertEqual(result["reason"], "question source was not found")
        self.assertFalse(missing.exists())
        database_suffix = self.root / "source.db"
        database_suffix.write_bytes(b"")
        before = database_suffix.read_bytes()
        refused = self._export(database_suffix)
        self.assertEqual(refused["reason"], "question source is not a verified export")
        self.assertEqual(database_suffix.read_bytes(), before)
        folder = self.root / "folder.sqlite"
        folder.mkdir()
        self.assertEqual(self._export(folder)["reason"], "question source was not found")
        garbage = self.root / "notes.sqlite"
        garbage.write_text("not a database", encoding="utf-8")
        self.assertEqual(self._export(garbage)["reason"], "question source is not a verified export")

    def test_read_only_connection_enforcement(self) -> None:
        source = self._database([_row(180101, "mcq", {"stem": "Text"}, None)])
        before = _sha(source)
        connection = EXPORT.open_read_only_source(source)
        try:
            with self.assertRaises(sqlite3.Error):
                connection.execute("INSERT INTO questions (id) VALUES (9)")
        finally:
            connection.close()
        self.assertEqual(_sha(source), before)

    def test_query_only_enforcement(self) -> None:
        source = self._database([_row(180101, "mcq", {"stem": "Text"}, None)])
        connection = EXPORT.open_read_only_source(source)
        try:
            mode = connection.execute("PRAGMA query_only").fetchone()[0]
            self.assertEqual(mode, 1)
        finally:
            connection.close()
        text = UTILITY_PATH.read_text(encoding="utf-8")
        self.assertIn("mode=ro", text)
        self.assertIn("query_only", text)
        upper = text.upper()
        for token in ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER"):
            self.assertNotIn(token, upper)

    def test_missing_source_table(self) -> None:
        source = self.root / "empty.sqlite"
        connection = sqlite3.connect(source)
        try:
            connection.execute("CREATE TABLE other (id INTEGER)")
            connection.commit()
        finally:
            connection.close()
        result = self._export(source)
        self.assertEqual(result["reason"], "question source table is missing")
        self.assertFalse(result["published"])

    def test_missing_required_column(self) -> None:
        source = self._database_with_columns([name for name in COLUMNS if name != "image_path"])
        result = self._export(source)
        self.assertEqual(result["reason"], "question source schema is missing a column")
        self.assertEqual(result["missing_columns"], ["image_path"])
        self.assertEqual(list(self.output.iterdir()), [])

    def test_unknown_schema_fields(self) -> None:
        source = self._database_with_columns(list(COLUMNS) + ["language"])
        result = self._export(source)
        self.assertEqual(result["reason"], "question source schema has an unknown field")
        self.assertEqual(result["unknown_columns"], ["language"])
        content = self._database(
            [_row(180101, "mcq", {"stem": "Text", "hint": "secret"}, None)]
        )
        self.assertEqual(self._export(content)["reason"], "question record is not valid")

    def test_invalid_question_id(self) -> None:
        source = self._database([_row(0, "mcq", {"stem": "Zero"}, None)])
        result = self._export(source)
        self.assertEqual(result["reason"], "question identity is not valid")
        self.assertFalse((self.output / EXPORT.CSV_NAME).exists())

    def test_missing_image_path(self) -> None:
        text_only = self._database([_row(180100, "mcq", {"stem": "Text"}, None)])
        passed = self._export(text_only, exported_at="2026-11-10T03:30:00+00:00")
        self.assertEqual(passed["status"], "passed")
        self.assertEqual(passed["exported_row_count"], 0)
        self.assertEqual(passed["omitted_without_path"], 1)
        image_gap = self._database(
            [
                _row(180100, "mcq", {"stem": "Text"}, None),
                _row(180101, "image", {"stem": "Picture"}, None),
            ],
            name="image-gap.sqlite",
        )
        refused_dir = self.root / "refused-out"
        refused_dir.mkdir()
        refused = self._export(image_gap, output_dir=str(refused_dir))
        self.assertEqual(refused["reason"], "image path is missing")
        self.assertEqual(refused["blocked_ids"], [180101])
        self.assertEqual(list(refused_dir.iterdir()), [])

    def test_duplicate_question_id(self) -> None:
        self._file("sheet.png")
        source = self._database(
            [
                _row(180101, "image", {"stem": "First"}, "sheet.png"),
                _row(180101, "image", {"stem": "Second"}, "sheet.png"),
            ]
        )
        result = self._export(source)
        self.assertEqual(result["reason"], "question identity is duplicated")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_conflicting_image_paths(self) -> None:
        self._file("sheet.png")
        self._file("other.png")
        source = self._database(
            [
                _row(180101, "image", {"stem": "First"}, "sheet.png"),
                _row(180101, "image", {"stem": "Second"}, "other.png"),
            ]
        )
        result = self._export(source)
        self.assertEqual(result["reason"], "conflicting image paths")
        self.assertFalse(result["published"])

    def test_absolute_path_rejection(self) -> None:
        absolute = str((self.root / "outside.png").resolve())
        source = self._database([_row(180101, "image", {"stem": "Picture"}, absolute)])
        result = self._export(source)
        self.assertEqual(result["reason"], "absolute paths are rejected")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_path_traversal_rejection(self) -> None:
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "../out.png")])
        result = self._export(source)
        self.assertEqual(result["reason"], "path traversal is rejected")

    def test_asset_root_escape_rejection(self) -> None:
        outside = self.root / "out.png"
        outside.write_bytes(b"outside")
        link = self.assets / "linked.png"
        os.symlink(outside, link)
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "linked.png")])
        result = self._export(source)
        self.assertEqual(result["reason"], "asset path leaves the asset root")
        self.assertFalse(result["published"])

    def test_missing_image_reference(self) -> None:
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "missing-sheet.png")])
        result = self._export(source)
        self.assertEqual(result["reason"], "image reference is missing")
        self.assertEqual(list(self.output.iterdir()), [])

    def test_source_hash_change_detection(self) -> None:
        self._file("sheet.png")
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "sheet.png")])

        def _change(path: Path) -> None:
            with path.open("ab") as handle:
                handle.write(b" ")

        result = self._export(source, after_read=_change)
        self.assertEqual(result["reason"], "source file changed during reading")
        self.assertTrue(result["source_hash_changed"])
        self.assertNotEqual(result["source_sha256_before"], result["source_sha256_after"])
        self.assertEqual(list(self.output.iterdir()), [])

    def test_csv_sha256_verification(self) -> None:
        self._file("sheet.png")
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "sheet.png")])
        result = self._export(source, exported_at="2026-11-10T03:30:00+00:00")
        csv_path = Path(str(result["csv_path"]))
        digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
        self.assertEqual(result["sha256"], digest)
        provenance = json.loads(Path(str(result["provenance_path"])).read_text(encoding="utf-8"))
        self.assertEqual(provenance["sha256"], digest)

    def test_provenance_consistency(self) -> None:
        self._file("sheet.png")
        self._file("images/nested.png")
        source = self._database(
            [
                _row(180100, "mcq", {"stem": "Text"}, None),
                _row(180101, "image", {"stem": "Picture"}, "sheet.png"),
                _row(180107, "image", {"stem": "Nested", "image": "nested.png"}, None),
            ]
        )
        result = self._export(source, exported_at="2026-11-10T03:30:00+00:00")
        provenance = json.loads(Path(str(result["provenance_path"])).read_text(encoding="utf-8"))
        with Path(str(result["csv_path"])).open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(provenance["source_table"], "questions")
        self.assertEqual(provenance["export_timestamp"], "2026-11-10T03:30:00+00:00")
        self.assertEqual(provenance["exported_row_count"], len(rows) - 1)
        self.assertEqual(provenance["source_image_path_field"], "image_path")
        self.assertIn("content_json.image", provenance["path_derivation_method"])
        self.assertIs(provenance["relative_path_from_stored_record"], True)
        self.assertIs(provenance["filename_scan"], False)
        self.assertEqual(provenance["validation_result"], "passed")
        self.assertEqual(provenance["source_sha256_before"], provenance["source_sha256_after"])
        self.assertEqual(provenance["questions_seen"], 3)
        self.assertEqual(provenance["omitted_without_path"], 1)
        self.assertEqual(provenance["rows_from_image_path_column"], 1)
        self.assertEqual(provenance["rows_from_content_image_name"], 1)

    def test_no_partial_csv_on_failure(self) -> None:
        self._file("sheet.png")
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "sheet.png")])
        result = self._export(source, fail_before_publish=True)
        self.assertEqual(result["reason"], "export was not published")
        names = [path.name for path in self.output.iterdir()]
        self.assertEqual(names, [])
        kept = self.output / EXPORT.CSV_NAME
        kept.write_bytes(b"keep")
        again = self._export(source)
        self.assertEqual(again["reason"], "output file already exists")
        self.assertEqual(kept.read_bytes(), b"keep")

    def test_no_modification_of_source_database(self) -> None:
        self._file("sheet.png")
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "sheet.png")])
        before = source.read_bytes()
        result = self._export(source)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(source.read_bytes(), before)
        self.assertFalse(result["source_hash_changed"])

    def test_no_accidental_production_path_fallback(self) -> None:
        signature = EXPORT.export_question_image_mapping.__defaults__
        self.assertIsNone(signature)
        parameters = EXPORT.export_question_image_mapping.__kwdefaults__
        self.assertIs(parameters["enabled"], False)
        self.assertIsNone(parameters["source_path"])
        self.assertIsNone(parameters["asset_root"])
        self.assertIsNone(parameters["output_dir"])
        self.assertEqual(EXPORT.main({}), 1)
        text = UTILITY_PATH.read_text(encoding="utf-8")
        for banned in ("paper_bank.db", "SAINI_TEACHER_TRIAL", ":5001", "gspread"):
            self.assertNotIn(banned, text)
        tree = ast.parse(text)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertIn("sqlite3", imported)
        self.assertTrue(imported.isdisjoint({"flask", "gspread", "requests", "EDUNEXA_PLATFORM"}))

    def test_drive_prefix_is_rejected(self) -> None:
        source = self._database([_row(180101, "image", {"stem": "Picture"}, "C:sheet.png")])
        result = self._export(source)
        self.assertEqual(result["reason"], "drive prefixes are rejected")

    def _export(self, source: Path, **overrides: object) -> dict[str, object]:
        arguments: dict[str, object] = {
            "enabled": True,
            "source_path": str(source),
            "asset_root": str(self.assets),
            "output_dir": str(self.output),
        }
        arguments.update(overrides)
        return EXPORT.export_question_image_mapping(**arguments)

    def _file(self, relative: str) -> None:
        path = self.assets / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic-image")

    def _database(self, rows: list[tuple[object, ...]], name: str = "questions.sqlite") -> Path:
        return self._database_with_columns(list(COLUMNS), rows, name)

    def _database_with_columns(
        self,
        columns: list[str],
        rows: list[tuple[object, ...]] | None = None,
        name: str = "questions.sqlite",
    ) -> Path:
        path = self.root / name
        if path.exists():
            path.unlink()
        connection = sqlite3.connect(path)
        try:
            connection.execute("CREATE TABLE questions (" + ", ".join(columns) + ")")
            if rows:
                placeholders = ", ".join("?" for _ in rows[0])
                connection.executemany(
                    "INSERT INTO questions VALUES (" + placeholders + ")",
                    rows,
                )
            connection.commit()
        finally:
            connection.close()
        return path


def _row(question_id: int, question_type: str, content: dict[str, object], image_path: str | None) -> tuple[object, ...]:
    return (
        question_id,
        1,
        "III",
        "MATH",
        "",
        question_type,
        json.dumps(content),
        1,
        None,
        None,
        image_path,
    )


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    unittest.main()
