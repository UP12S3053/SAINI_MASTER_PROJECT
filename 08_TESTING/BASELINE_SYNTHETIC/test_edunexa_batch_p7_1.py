# -*- coding: utf-8 -*-
"""Synthetic worksheet compositing. No live image library is opened."""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

PLATFORM = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "EDUNEXA_PLATFORM"
)
sys.path.insert(0, str(PLATFORM.parent))

from EDUNEXA_PLATFORM.app import create_app  # noqa: E402
from EDUNEXA_PLATFORM.config import load_config  # noqa: E402
from EDUNEXA_PLATFORM.paper_assets import MAX_ASSET_BYTES  # noqa: E402
from EDUNEXA_PLATFORM.paper_document import write_docx  # noqa: E402
from EDUNEXA_PLATFORM.paper_validator import PaperValidationError  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class WorksheetCompositeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.output = self.root / "paper_out"
        self.output.mkdir()
        self.assets = self.root / "images"
        self.assets.mkdir()
        self.app = create_app(
            load_config(
                {
                    "EDUNEXA_ROOT": str(self.root),
                    "EDUNEXA_ENV": "trial",
                    "EDUNEXA_TRIAL_PASSWORD": "synthetic-pass",
                    "EDUNEXA_SESSION_SECRET": "synthetic-secret",
                    "EDUNEXA_TRIAL_DAYS": "7",
                }
            )
        )
        self.app.config["EDUNEXA_PAPER_OUTPUT"] = str(self.output)
        self.app.config["EDUNEXA_PAPER_ASSETS"] = str(self.assets)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])
        self.assertEqual(list(self.root.rglob("*.partial")), [])

    def teacher(self) -> str:
        self.assertEqual(self.client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        return self.client.get("/api/home").get_json()["csrf_token"]

    def add(self, question_id: int, class_level: str, asset_name: str, stem: str) -> None:
        self.app.config["EDUNEXA_PAPER"].bank.add_synthetic(
            {
                "id": question_id,
                "board_id": 1,
                "class_level": class_level,
                "subject": "MATH",
                "stem": stem,
                "merit": 1,
                "asset_name": asset_name,
            }
        )

    def png(self, name: str, size: tuple[int, int], color: str = "white") -> Path:
        path = self.assets / name
        Image.new("RGB", size, color).save(path)
        return path

    def draft(self, token: str, class_level: str, question_ids: list[int]):
        return self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": class_level,
                "subject": "MATH",
                "question_ids": question_ids,
            },
        )

    def test_worksheet_images_keep_their_pixel_size_and_text_questions_stay_plain(self) -> None:
        wide = self.png("wide.png", (80, 40))
        tall = self.png("tall.png", (30, 60), "black")
        self.add(100020, "LKG", "wide.png", "Wide worksheet")
        self.add(100021, "LKG", "tall.png", "Tall worksheet")
        token = self.teacher()
        created = self.draft(token, "LKG", [100020, 100021])
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        generated = self.client.post(
            f"/api/paper/drafts/{created.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026", "student_quantity": 2},
        )
        self.assertEqual(generated.status_code, 200, generated.get_data(as_text=True))
        package = self.output / generated.get_json()["document"]
        before = {wide: wide.read_bytes(), tall: tall.read_bytes()}
        with zipfile.ZipFile(package) as archive:
            media = [name for name in archive.namelist() if name.startswith("word/media/")]
            xml = archive.read("word/document.xml").decode("utf-8")
            sizes = [Image.open(archive.open(name)).size for name in media]
        self.assertEqual(sorted(sizes), [(30, 60), (80, 40)])
        self.assertEqual(wide.read_bytes(), before[wide])
        self.assertEqual(tall.read_bytes(), before[tall])
        extents = [
            (int(match.group(1)), int(match.group(2)))
            for match in re.finditer(r'<wp:extent cx="(\d+)" cy="(\d+)"', xml)
        ]
        self.assertEqual(len(extents), 2)
        self.assertAlmostEqual(extents[0][0] / extents[0][1], 80 / 40, places=2)
        self.assertAlmostEqual(extents[1][0] / extents[1][1], 30 / 60, places=2)
        self.assertLess(xml.index("Wide worksheet"), xml.index("Tall worksheet"))
        plain = self.draft(token, "III", [1])
        self.assertEqual(plain.status_code, 200, plain.get_data(as_text=True))
        text_only = self.client.post(
            f"/api/paper/drafts/{plain.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(text_only.status_code, 200, text_only.get_data(as_text=True))
        with zipfile.ZipFile(self.output / text_only.get_json()["document"]) as archive:
            self.assertFalse(any(name.startswith("word/media/") for name in archive.namelist()))
            self.assertIn("Synthetic merit two", archive.read("word/document.xml").decode("utf-8"))

    def test_invalid_images_do_not_write_a_document(self) -> None:
        token = self.teacher()
        self.add(100022, "UKG", "missing.png", "Missing worksheet")
        missing = self.draft(token, "UKG", [100022])
        self.assertEqual(missing.status_code, 200, missing.get_data(as_text=True))
        refused = self.client.post(
            f"/api/paper/drafts/{missing.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(list(self.output.glob("*.docx")), [])
        self.add(100023, "LKG", "sheet.gif", "Gif worksheet")
        self.assertEqual(self.draft(token, "LKG", [100023]).status_code, 400)
        self.add(100024, "LKG", "../outside.png", "Escaping worksheet")
        self.assertEqual(self.draft(token, "LKG", [100024]).status_code, 400)
        self.png("corrupt.png", (8, 8)).write_bytes(b"not-an-image")
        self.add(100025, "LKG", "corrupt.png", "Corrupt worksheet")
        self.assertEqual(self.draft(token, "LKG", [100025]).status_code, 400)
        oversized = self.assets / "huge.png"
        with oversized.open("wb") as handle:
            handle.seek(MAX_ASSET_BYTES)
            handle.write(b"\0")
        self.add(100026, "LKG", "huge.png", "Huge worksheet")
        self.assertEqual(self.draft(token, "LKG", [100026]).status_code, 400)
        self.assertEqual(list(self.output.glob("*.docx")), [])
        layout = {
            "school_label": "SCH01",
            "class_level": "III",
            "subject": "MATH",
            "time_label": "1 Hour",
            "total_marks": 1,
            "paper_code": "SYNTHETIC-X",
            "sections": [
                {
                    "name": "",
                    "questions": [
                        {
                            "id": 1,
                            "number": 1,
                            "marks": 1,
                            "stem": "Plain",
                            "class_level": "III",
                            "asset_status": "not_declared",
                        }
                    ],
                }
            ],
        }
        with self.assertRaises(PaperValidationError):
            write_docx(layout, self.root / "absent" / "paper.docx", None)
        self.assertEqual(list(self.root.rglob("*.partial")), [])

    def test_register_failure_and_download_rules_remain(self) -> None:
        self.png("keep.png", (40, 20))
        self.add(100027, "UKG", "keep.png", "Kept worksheet")
        token = self.teacher()
        created = self.draft(token, "UKG", [100027])
        self.app.config["EDUNEXA_PAPER_REGISTER"].fail_next = True
        failed = self.client.post(
            f"/api/paper/drafts/{created.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(failed.status_code, 500)
        filename = failed.get_json()["file"]
        self.assertTrue((self.output / filename).is_file())
        self.assertFalse((self.output / "paper-register.json").exists())
        self.assertEqual(self.client.get("/download/keep.png").status_code, 400)
        self.assertEqual(self.client.get(f"/download/{filename}").status_code, 404)
        withheld = self.client.get(f"/api/paper/drafts/{created.get_json()['id']}")
        self.assertEqual(withheld.get_json()["review_status"], "draft")
        self.assertIsNone(withheld.get_json()["document"])
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get(f"/download/{filename}").status_code, 401)
