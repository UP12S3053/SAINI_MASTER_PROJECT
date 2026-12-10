# -*- coding: utf-8 -*-
"""Synthetic tests for the EDUNEXA application foundation."""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLATFORM = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "EDUNEXA_PLATFORM"
)
sys.path.insert(0, str(PLATFORM.parent))

from EDUNEXA_PLATFORM.app import create_app  # noqa: E402
from EDUNEXA_PLATFORM.auth import read_or_create_marker, trial_expired  # noqa: E402
from EDUNEXA_PLATFORM.config import load_config, public_diagnostics  # noqa: E402
from EDUNEXA_PLATFORM.contracts import (  # noqa: E402
    draft_state,
    keep_existing_on_blank,
    school_can_read,
)
from EDUNEXA_PLATFORM.errors import ConfigurationError, PathRefusal  # noqa: E402
from EDUNEXA_PLATFORM.paper_validator import PaperValidationError  # noqa: E402
from EDUNEXA_PLATFORM.logging_setup import log_event  # noqa: E402
from EDUNEXA_PLATFORM.paths import EdunexaPaths  # noqa: E402


class PlatformTests(unittest.TestCase):
    def _config(self, root: Path, **environ: str):
        values = {
            "EDUNEXA_ROOT": str(root),
            "EDUNEXA_ENV": "trial",
            "EDUNEXA_TRIAL_PASSWORD": "synthetic-pass",
            "EDUNEXA_SESSION_SECRET": "synthetic-secret",
            "EDUNEXA_TRIAL_DAYS": "7",
        }
        values.update(environ)
        return load_config(values)

    def test_path_resolver_rejects_escape(self) -> None:
        root = Path(tempfile.mkdtemp())
        paths = EdunexaPaths(root)
        inside = paths.inside("06_MEDIA/QUESTION_IMAGES/item.png")
        self.assertEqual(inside, (root / "06_MEDIA" / "QUESTION_IMAGES" / "item.png").resolve())
        with self.assertRaises(PathRefusal):
            paths.inside(r"..\outside.png")
        with self.assertRaises(PathRefusal):
            paths.inside(r"D:\outside.png")
        with self.assertRaises(PathRefusal):
            paths.asset(root / "06_MEDIA", r"..\secret.png")

    def test_production_requires_secrets(self) -> None:
        with self.assertRaises(ConfigurationError):
            load_config({"EDUNEXA_ROOT": tempfile.mkdtemp(), "EDUNEXA_ENV": "production"})

    def test_health_hides_secret_values(self) -> None:
        root = Path(tempfile.mkdtemp())
        config = self._config(root)
        client = create_app(config).test_client()
        response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["secrets_configured"])
        self.assertNotIn("synthetic-pass", response.get_data(as_text=True))
        self.assertNotIn("synthetic-secret", response.get_data(as_text=True))
        self.assertEqual(body["registered_features"]["LF-001"], "IMPLEMENTED")

    def test_login_logout_and_home_gate(self) -> None:
        root = Path(tempfile.mkdtemp())
        client = create_app(self._config(root)).test_client()
        self.assertEqual(client.get("/").status_code, 401)
        refused = client.post("/login", data={"password": "wrong"})
        self.assertEqual(refused.status_code, 401)
        accepted = client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.post("/logout").status_code, 200)
        self.assertEqual(client.get("/").status_code, 401)

    def test_login_page_is_public_and_session_follows_the_password(self) -> None:
        root = Path(tempfile.mkdtemp())
        client = create_app(self._config(root)).test_client()
        marker = root / "06_CONFIG" / "RUNTIME" / ".edunexa_trial_started_utc"
        denied = client.get("/")
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(denied.get_json()["error"], "teacher session required")
        browser = client.get("/", headers={"Accept": "text/html"})
        self.assertEqual(browser.status_code, 302)
        self.assertTrue(browser.headers["Location"].endswith("/login"))
        page = client.get("/login")
        html = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn('action="/login"', html)
        self.assertIn('type="password"', html)
        self.assertNotIn("synthetic-pass", html)
        self.assertNotIn("synthetic-secret", html)
        self.assertFalse(marker.exists())
        wrong = client.post("/login", data={"login_page": "1", "password": "wrong-pass"})
        self.assertEqual(wrong.status_code, 401)
        self.assertIn("The password was refused.", wrong.get_data(as_text=True))
        self.assertNotIn("wrong-pass", wrong.get_data(as_text=True))
        self.assertEqual(client.get("/").status_code, 401)
        self.assertFalse(marker.exists())
        accepted = client.post("/login", data={"login_page": "1", "password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 302)
        self.assertTrue(marker.exists())
        home = client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("System Modules", home.get_data(as_text=True))
        self.assertEqual(client.get("/").status_code, 200)
        again = client.get("/login")
        self.assertEqual(again.status_code, 302)
        self.assertTrue(again.headers["Location"].endswith("/"))
        self.assertEqual(client.post("/logout").status_code, 200)
        self.assertEqual(client.get("/").status_code, 401)
        self.assertEqual(client.get("/login").status_code, 200)

    def test_missing_secret_does_not_start_a_session(self) -> None:
        root = Path(tempfile.mkdtemp())
        config = self._config(root, EDUNEXA_TRIAL_PASSWORD="", EDUNEXA_SESSION_SECRET="")
        client = create_app(config).test_client()
        response = client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(response.status_code, 503)
        self.assertFalse((root / "06_CONFIG" / "RUNTIME" / ".edunexa_trial_started_utc").exists())

    def test_expired_marker_refuses_login(self) -> None:
        root = Path(tempfile.mkdtemp())
        config = self._config(root)
        marker = config.marker_path
        marker.parent.mkdir(parents=True)
        old = datetime.now(timezone.utc) - timedelta(days=8)
        marker.write_text(old.isoformat(), encoding="utf-8")
        client = create_app(config).test_client()
        response = client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(trial_expired(old, now=datetime.now(timezone.utc), days=7))

    def test_marker_is_created_once(self) -> None:
        root = Path(tempfile.mkdtemp())
        marker = root / "clock.txt"
        first = read_or_create_marker(marker, datetime(2026, 1, 1, tzinfo=timezone.utc))
        second = read_or_create_marker(marker, datetime(2026, 2, 1, tzinfo=timezone.utc))
        self.assertEqual(first, second)
        self.assertEqual(marker.read_text(encoding="utf-8"), first.isoformat())

    def test_blank_submission_keeps_existing_value(self) -> None:
        self.assertEqual(keep_existing_on_blank("Anita", ""), "Anita")
        self.assertEqual(keep_existing_on_blank("Anita", "  NAN "), "Anita")
        self.assertEqual(keep_existing_on_blank("Anita", "Renu"), "Renu")
        self.assertEqual(keep_existing_on_blank(0, ""), 0)
        self.assertEqual(draft_state(), {"status": "DRAFT", "activated": 0})
        self.assertTrue(school_can_read("SCH1", "SCH1"))
        self.assertFalse(school_can_read("SCH1", "SCH2"))

    def test_diagnostics_and_log_reject_secrets(self) -> None:
        config = self._config(Path(tempfile.mkdtemp()))
        facts = public_diagnostics(config)
        self.assertNotIn("synthetic-pass", str(facts))
        with self.assertRaises(ConfigurationError):
            log_event("bad", password="hidden")

    def test_foundation_does_not_import_live_modules(self) -> None:
        source_root = PLATFORM
        banned = ("student_master_writer", "app_phase2", "MAIN_ASSISTANT", "school_records")
        for path in source_root.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
            imported: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module)
            read_only_connector = path.name == "question_bank_import.py"
            if read_only_connector:
                self.assertIn("sqlite3", imported)
                self.assertIn("mode=ro", text)
                self.assertIn("query_only", text)
                upper = text.upper()
                for token in ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER"):
                    self.assertNotIn(token, upper)
            else:
                self.assertNotIn("sqlite3", imported)
            self.assertTrue(imported.isdisjoint({"gspread", "requests"}))
            for name in banned:
                self.assertNotIn(name, text)


class AssetRootConfigurationTests(unittest.TestCase):
    def _config(self, root: Path, **environ: str):
        values = {
            "EDUNEXA_ROOT": str(root),
            "EDUNEXA_ENV": "trial",
            "EDUNEXA_TRIAL_PASSWORD": "synthetic-pass",
            "EDUNEXA_SESSION_SECRET": "synthetic-secret",
            "EDUNEXA_TRIAL_DAYS": "7",
        }
        values.update(environ)
        return load_config(values)

    def test_missing_asset_directory_stays_unconfigured(self) -> None:
        root = Path(tempfile.mkdtemp())
        app = create_app(self._config(root))
        self.assertIsNone(app.config.get("EDUNEXA_PAPER_ASSETS"))
        store = app.config["EDUNEXA_PAPER"]
        store.import_questions(
            [
                {
                    "id": 180201,
                    "board_id": 1,
                    "class_level": "LKG",
                    "subject": "MATH",
                    "stem": "Synthetic image question",
                    "question_type": "image",
                    "image_path": "images/sheet.png",
                    "marks": 1,
                }
            ],
            "synthetic-asset-test",
        )
        draft = store.create_draft(
            "teacher",
            school_code="SCH01",
            board="1",
            class_level="LKG",
            subject="MATH",
            question_ids=[{"id": 180201, "marks": 1}],
        )
        output = root / "out"
        output.mkdir()
        with self.assertRaises(PaperValidationError) as caught:
            store.generate("teacher", int(draft["id"]), str(output), None)
        self.assertEqual(caught.exception.code, "unresolved_asset")
        self.assertEqual(list(output.iterdir()), [])

    def test_existing_image_library_is_the_paper_asset_root(self) -> None:
        root = Path(tempfile.mkdtemp())
        library = root / "06_MEDIA" / "QUESTION_IMAGES"
        image = library / "images" / "sheet.png"
        image.parent.mkdir(parents=True)
        from PIL import Image

        Image.new("RGB", (8, 8), "white").save(image)
        app = create_app(self._config(root))
        self.assertEqual(Path(str(app.config.get("EDUNEXA_PAPER_ASSETS"))).resolve(), library.resolve())
        store = app.config["EDUNEXA_PAPER"]
        store.import_questions(
            [
                {
                    "id": 180202,
                    "board_id": 1,
                    "class_level": "LKG",
                    "subject": "MATH",
                    "stem": "Synthetic resolved image",
                    "question_type": "image",
                    "image_path": "images/sheet.png",
                    "marks": 1,
                }
            ],
            "synthetic-asset-test",
        )
        draft = store.create_draft(
            "teacher",
            school_code="SCH01",
            board="1",
            class_level="LKG",
            subject="MATH",
            question_ids=[{"id": 180202, "marks": 1}],
            asset_root=str(library),
        )
        output = root / "out"
        output.mkdir()
        generated = store.generate("teacher", int(draft["id"]), str(output), str(library))
        self.assertIsNotNone(generated)
        self.assertTrue((output / "synthetic-draft-1.pdf").is_file())

    def test_trial_catalog_replaces_fixtures_and_a_missing_catalog_is_visible(self) -> None:
        root = Path(tempfile.mkdtemp())
        with self.assertRaises(ConfigurationError):
            create_app(self._config(root, EDUNEXA_TRIAL_CATALOG=str(root / "missing.json")))
        catalog = root / "catalog.json"
        catalog.write_text(
            json.dumps(
                [
                    {
                        "id": 1,
                        "board_id": 1,
                        "class_level": "LKG",
                        "subject": "MATH",
                        "stem": "Catalog text question",
                        "question_type": "mcq",
                        "marks": 1,
                        "options": ["One", "Two", "Three"],
                    }
                ]
            ),
            encoding="utf-8",
        )
        app = create_app(self._config(root, EDUNEXA_TRIAL_CATALOG=str(catalog)))
        store = app.config["EDUNEXA_PAPER"]
        listed = store.list_questions("1", "LKG", "MATH")
        self.assertEqual([item["stem"] for item in listed], ["Catalog text question"])
        self.assertEqual(store.list_questions("1", "III", "MATH"), [])


if __name__ == "__main__":
    unittest.main()
