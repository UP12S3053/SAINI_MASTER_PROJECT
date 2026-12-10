# -*- coding: utf-8 -*-
"""End-to-end synthetic paper workflow. No live workbook or image library is opened."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from docx import Document
from pypdf import PdfReader

PLATFORM = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "EDUNEXA_PLATFORM"
)
sys.path.insert(0, str(PLATFORM.parent))

from EDUNEXA_PLATFORM.app import create_app  # noqa: E402
from EDUNEXA_PLATFORM.config import load_config  # noqa: E402
from EDUNEXA_PLATFORM.paper import direct_download_name  # noqa: E402
from EDUNEXA_PLATFORM.paper_document import composite_worksheet as _composite  # noqa: E402
from EDUNEXA_PLATFORM.paper_pdf import PAGE_MARGIN, PAGE_SIZE  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class PaperWorkflowTests(unittest.TestCase):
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
        self.composite_calls = 0
        self._original_composite = _composite

    def tearDown(self) -> None:
        import EDUNEXA_PLATFORM.paper_document as document

        document.composite_worksheet = self._original_composite
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])
        self.assertEqual(list(self.root.rglob("*.partial")), [])
        self.assertEqual(list(self.root.rglob("*.pending")), [])
        self.assertEqual(list(self.root.rglob("*.previous")), [])

    def teacher(self, client=None) -> str:
        active = self.client if client is None else client
        self.assertEqual(active.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        return active.get("/api/home").get_json()["csrf_token"]

    def add(self, question_id: int, class_level: str, **extra: object) -> None:
        row = {
            "id": question_id,
            "board_id": 1,
            "class_level": class_level,
            "subject": "MATH",
            "stem": extra.pop("stem", f"Synthetic stem {question_id}"),
            "merit": 1,
        }
        row.update(extra)
        self.app.config["EDUNEXA_PAPER"].bank.add_synthetic(row)

    def png(self, name: str, size: tuple[int, int]) -> None:
        Image.new("RGB", size, "white").save(self.assets / name)

    def draft(self, token: str, class_level: str, question_ids: list[object], school: str = "SCH01") -> dict[str, object]:
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": school,
                "board": "1",
                "class_level": class_level,
                "subject": "MATH",
                "question_ids": question_ids,
            },
        )
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        return created.get_json()

    def generate(self, token: str, draft_id: int, **extra: object):
        payload = {"csrf_token": token}
        payload.update(extra)
        return self.client.post(f"/api/paper/drafts/{draft_id}/generate", json=payload)

    def count_composites(self) -> None:
        import EDUNEXA_PLATFORM.paper_document as document

        def counted(*args, **kwargs):
            self.composite_calls += 1
            return self._original_composite(*args, **kwargs)

        document.composite_worksheet = counted

    def test_text_only_paper_is_consistent_across_docx_pdf_and_register(self) -> None:
        self.add(
            100300,
            "III",
            stem="Synthetic choice stem",
            options=["First choice", "Second choice"],
        )
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "North Synthetic"},
        )
        created = self.draft(token, "III", [{"id": 2, "marks": 5}, {"id": 100300, "marks": 3}])
        self.assertEqual(created["questions"][1]["options"], ["First choice", "Second choice"])
        ready = self.generate(token, int(created["id"]), paper_date="10-11-2026", student_quantity=8)
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        self.assertEqual(body["preview_state"], "GENERATED")
        self.assertEqual(body["review_status"], "generated")
        self.assertEqual(body["register"]["paper_code"], f"SYN-DRAFT-{created['id']}")
        self.assertNotIn("examination", ready.get_data(as_text=True).lower())
        docx_path = self.output / body["document"]
        pdf_path = self.output / body["pdf"]
        docx_text, footer, shapes = _docx_facts(docx_path)
        pdf_text, title, pages, _ratios, page_texts = _pdf_facts(pdf_path)
        self.assertEqual(pages[0], PAGE_SIZE)
        self.assertEqual(len(pages), 1)
        self.assertTrue(page_texts[0].strip())
        self.assertIn("SCH01", docx_text)
        self.assertIn("SCH01", pdf_text)
        self.assertIn("III(MATH)", docx_text)
        self.assertIn("III(MATH)", pdf_text)
        self.assertIn("Total Marks: 8", docx_text)
        self.assertIn("Total Marks: 8", pdf_text)
        self.assertLess(docx_text.index("Q1."), docx_text.index("Q2."))
        self.assertLess(pdf_text.index("Q1."), pdf_text.index("Q2."))
        self.assertLess(docx_text.index("Synthetic merit five"), docx_text.index("Synthetic choice stem"))
        self.assertIn("[5]", docx_text)
        self.assertIn("[3]", docx_text)
        self.assertIn("[5]", pdf_text)
        self.assertIn("[3]", pdf_text)
        self.assertIn("A) First choice", docx_text)
        self.assertIn("B) Second choice", pdf_text)
        self.assertNotIn("examination", (docx_text + pdf_text).lower())
        self.assertIn(f"SYN-DRAFT-{created['id']}", footer)
        self.assertIn("Page", footer)
        self.assertIn("North Synthetic", docx_text)
        self.assertIn("Time: 1 Hour", docx_text)
        self.assertIn("Time: 1 Hour", pdf_text)
        self.assertIn("Page 1 of 1", pdf_text)
        self.assertEqual(title, f"SYN-DRAFT-{created['id']}")
        self.assertEqual(shapes, [])
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["rows"][0]["paper_code"], body["register"]["paper_code"])
        self.assertEqual(stored["rows"][0]["school_code"], "SCH01")
        self.assertEqual(stored["rows"][0]["school_name"], "North Synthetic")
        self.assertEqual(stored["rows"][0]["class_level"], "III")
        self.assertEqual(stored["rows"][0]["subject"], "MATH")
        self.assertEqual(stored["rows"][0]["paper_date"], "10-11-2026")
        self.assertEqual(stored["rows"][0]["student_quantity"], 8)
        self.assertEqual(len(stored["rows"]), 1)
        self.assertNotIn("student_name", json.dumps(stored))
        self.assertEqual(body["outputs"][0]["sha256"], _sha(docx_path))
        self.assertEqual(body["outputs"][1]["sha256"], _sha(pdf_path))
        downloaded = self.client.get(f"/download/{body['document']}")
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.data.startswith(b"PK"))
        downloaded.close()
        pdf_download = self.client.get(f"/download/{body['pdf']}")
        self.assertEqual(pdf_download.status_code, 200)
        self.assertTrue(pdf_download.data.startswith(b"%PDF"))
        pdf_download.close()

    def test_lkg_and_ukg_worksheets_keep_order_ratio_and_one_composite(self) -> None:
        self.png("lkg.png", (80, 40))
        self.png("ukg-a.png", (90, 30))
        self.png("ukg-b.png", (30, 60))
        self.add(100310, "LKG", stem="Lkg worksheet", asset_name="lkg.png")
        self.add(100311, "UKG", stem="Ukg first", asset_name="ukg-a.png")
        self.add(100312, "UKG", stem="Ukg second", asset_name="ukg-b.png")
        self.count_composites()
        token = self.teacher()
        lkg = self.draft(token, "LKG", [{"id": 100310, "marks": 2}])
        lkg_body = self.generate(token, int(lkg["id"]), paper_date="10-11-2026").get_json()
        lkg_text, _, lkg_shapes = _docx_facts(self.output / lkg_body["document"])
        self.assertIn("Q1.", lkg_text)
        self.assertIn("[2]", lkg_text)
        self.assertEqual(len(lkg_shapes), 1)
        self.assertAlmostEqual(lkg_shapes[0], 80 / 40, places=2)
        lkg_pdf = _pdf_facts(self.output / lkg_body["pdf"])
        self.assertAlmostEqual(lkg_pdf[3][0], 2.0, places=2)
        source = (self.assets / "lkg.png").read_bytes()
        self.assertEqual((self.assets / "lkg.png").read_bytes(), source)
        ukg = self.draft(token, "UKG", [{"id": 100311, "marks": 1}, {"id": 100312, "marks": 4}])
        calls_before = self.composite_calls
        ukg_ready = self.generate(token, int(ukg["id"]), paper_date="10-11-2026", student_quantity=3)
        self.assertEqual(ukg_ready.status_code, 200, ukg_ready.get_data(as_text=True))
        self.assertEqual(self.composite_calls - calls_before, 2)
        ukg_body = ukg_ready.get_json()
        ukg_text, _, ukg_shapes = _docx_facts(self.output / ukg_body["document"])
        ukg_pdf = _pdf_facts(self.output / ukg_body["pdf"])
        self.assertLess(ukg_text.index("Ukg first"), ukg_text.index("Ukg second"))
        self.assertLess(ukg_pdf[0].index("Q1."), ukg_pdf[0].index("Q2."))
        self.assertIn("Total Marks: 5", ukg_text)
        self.assertIn("Total Marks: 5", ukg_pdf[0])
        self.assertEqual([round(item, 2) for item in ukg_shapes], [3.0, 0.5])
        self.assertEqual([round(item, 2) for item in ukg_pdf[3]], [3.0, 0.5])
        self.assertTrue(all(text.strip() for text in ukg_pdf[4]))

    def test_repeat_generation_preserves_blank_fields_and_other_rows(self) -> None:
        token = self.teacher()
        first = self.draft(token, "III", [{"id": 1, "marks": 2}])
        second = self.draft(token, "III", [{"id": 2, "marks": 4}], school="SCH02")
        self.assertEqual(
            self.generate(token, int(first["id"]), paper_date="10-11-2026", student_quantity=6).status_code,
            200,
        )
        self.assertEqual(
            self.generate(token, int(second["id"]), paper_date="12-11-2026", student_quantity=9).status_code,
            200,
        )
        again = self.generate(token, int(first["id"]))
        self.assertEqual(again.status_code, 200, again.get_data(as_text=True))
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        rows = {row["paper_code"]: row for row in stored["rows"]}
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[f"SYN-DRAFT-{first['id']}"]["paper_date"], "10-11-2026")
        self.assertEqual(rows[f"SYN-DRAFT-{first['id']}"]["student_quantity"], 6)
        self.assertEqual(rows[f"SYN-DRAFT-{second['id']}"]["paper_date"], "12-11-2026")
        self.assertEqual(rows[f"SYN-DRAFT-{second['id']}"]["student_quantity"], 9)
        self.assertEqual(rows[f"SYN-DRAFT-{second['id']}"]["school_code"], "SCH02")
        codes = [event["paper_code"] for event in stored["events"] if event["paper_code"] == f"SYN-DRAFT-{first['id']}"]
        self.assertEqual(len(codes), 2)
        self.assertEqual(len(list(self.output.glob("*.docx"))), 2)
        self.assertEqual(len(list(self.output.glob("*.pdf"))), 2)

    def test_name_conflict_and_register_failure_keep_files_unpublished(self) -> None:
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "Paper Name"},
        )
        self.client.post(
            "/api/records-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "Records Name"},
        )
        created = self.draft(token, "III", [1])
        conflict = self.generate(token, int(created["id"]), paper_date="10-11-2026")
        self.assertEqual(conflict.status_code, 500)
        saved = conflict.get_json()
        self.assertTrue((self.output / saved["file"]).is_file())
        self.assertTrue((self.output / saved["pdf"]).is_file())
        self.assertFalse((self.output / "paper-register.json").exists())
        self.assertEqual(self.client.get(f"/download/{saved['pdf']}").status_code, 404)
        state = self.client.get(f"/api/paper/drafts/{created['id']}").get_json()
        self.assertEqual(state["review_status"], "draft")
        self.assertIsNone(state["document"])
        self.app.config["EDUNEXA_PAPER_REGISTER"].fail_next = True
        other = self.draft(token, "III", [2], school="SCH02")
        failed = self.generate(token, int(other["id"]), paper_date="10-11-2026", student_quantity=1)
        self.assertEqual(failed.status_code, 500)
        self.assertIn("PAPER REGISTER could not be updated", failed.get_json()["error"])
        self.assertTrue((self.output / failed.get_json()["file"]).is_file())
        self.assertEqual(self.client.get(f"/download/{failed.get_json()['file']}").status_code, 404)
        recovered = self.generate(token, int(other["id"]), paper_date="10-11-2026", student_quantity=1)
        self.assertEqual(recovered.status_code, 200, recovered.get_data(as_text=True))
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(len(stored["rows"]), 1)
        self.assertEqual(stored["rows"][0]["paper_code"], f"SYN-DRAFT-{other['id']}")
        recovered_pdf = self.client.get(f"/download/{recovered.get_json()['pdf']}")
        self.assertEqual(recovered_pdf.status_code, 200)
        recovered_pdf.close()

    def test_writer_failures_leave_a_prior_success_unchanged(self) -> None:
        token = self.teacher()
        created = self.draft(token, "III", [{"id": 1, "marks": 2}, {"id": 2, "marks": 4}])
        ready = self.generate(token, int(created["id"]), paper_date="10-11-2026")
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        docx_path = self.output / body["document"]
        pdf_path = self.output / body["pdf"]
        before = (docx_path.read_bytes(), pdf_path.read_bytes())
        self.app.config["EDUNEXA_PAPER"].fail_pdf = True
        interrupted = self.generate(token, int(created["id"]), paper_date="11-11-2026")
        self.assertEqual(interrupted.status_code, 409)
        self.assertEqual(docx_path.read_bytes(), before[0])
        self.assertEqual(pdf_path.read_bytes(), before[1])
        kept = self.client.get(f"/download/{body['pdf']}")
        self.assertEqual(kept.status_code, 200)
        kept.close()
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["rows"][0]["paper_date"], "10-11-2026")
        self.assertEqual(len(stored["rows"]), 1)
        fresh = self.draft(token, "III", [1], school="SCH09")
        self.app.config["EDUNEXA_PAPER"].fail_docx = True
        docx_failed = self.generate(token, int(fresh["id"]), paper_date="10-11-2026")
        self.assertEqual(docx_failed.status_code, 409)
        self.assertFalse((self.output / f"synthetic-draft-{fresh['id']}.docx").exists())
        self.assertFalse((self.output / f"synthetic-draft-{fresh['id']}.pdf").exists())
        self.assertEqual(self.client.get(f"/api/paper/drafts/{fresh['id']}").get_json()["review_status"], "draft")
        self.app.config["EDUNEXA_PAPER"].fail_pdf = True
        pdf_failed = self.generate(token, int(fresh["id"]), paper_date="10-11-2026")
        self.assertEqual(pdf_failed.status_code, 409)
        self.assertTrue((self.output / f"synthetic-draft-{fresh['id']}.docx").is_file())
        self.assertFalse((self.output / f"synthetic-draft-{fresh['id']}.pdf").exists())
        self.assertEqual(self.client.get(f"/download/synthetic-draft-{fresh['id']}.docx").status_code, 404)
        planted = self.output / "synthetic-draft-77.docx"
        planted.write_bytes(b"PK-foreign")
        blocked = self.draft(token, "III", [2])
        self.assertNotEqual(int(blocked["id"]), 77)
        foreign = self.output / f"synthetic-draft-{blocked['id']}.docx"
        foreign.write_bytes(b"PK-foreign")
        refused = self.generate(token, int(blocked["id"]), paper_date="10-11-2026")
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(foreign.read_bytes(), b"PK-foreign")
        self.assertFalse((self.output / f"synthetic-draft-{blocked['id']}.pdf").exists())

    def test_download_authorization_and_multipage_layout(self) -> None:
        self.png("wide.png", (1600, 800))
        self.add(100330, "III", stem="Wide figure", asset_name="wide.png")
        for number in range(100340, 100360):
            self.add(number, "III", stem=("Long synthetic line " + str(number) + " ") * 30)
        token = self.teacher()
        created = self.draft(token, "III", [{"id": 1, "marks": 1}])
        ready = self.generate(token, int(created["id"]), paper_date="10-11-2026")
        body = ready.get_json()
        section = Document(self.output / body["document"]).sections[0]
        self.assertEqual(round(section.page_width.pt), PAGE_SIZE[0])
        self.assertEqual(round(section.page_height.pt), PAGE_SIZE[1])
        self.assertEqual(round(section.left_margin.pt), PAGE_MARGIN)
        self.assertEqual(round(section.right_margin.pt), PAGE_MARGIN)
        self.assertEqual(round(section.top_margin.pt), PAGE_MARGIN)
        self.assertEqual(round(section.bottom_margin.pt), PAGE_MARGIN)
        long_draft = self.draft(token, "III", list(range(100340, 100360)))
        long_ready = self.generate(token, int(long_draft["id"]), paper_date="10-11-2026")
        self.assertEqual(long_ready.status_code, 200, long_ready.get_data(as_text=True))
        long_pdf = _pdf_facts(self.output / long_ready.get_json()["pdf"])
        self.assertGreaterEqual(len(long_pdf[2]), 2)
        self.assertTrue(all(text.strip() for text in long_pdf[4]))
        for number in range(1, 21):
            self.assertIn(f"Q{number}.", long_pdf[0])
        wide = self.draft(token, "III", [100330])
        wide_ready = self.generate(token, int(wide["id"]), paper_date="10-11-2026")
        self.assertEqual(wide_ready.status_code, 200, wide_ready.get_data(as_text=True))
        wide_facts = _pdf_facts(self.output / wide_ready.get_json()["pdf"])
        self.assertAlmostEqual(wide_facts[3][0], 2.0, places=2)
        opened = self.client.get(f"/download/{body['pdf']}")
        self.assertEqual(opened.status_code, 200)
        opened.close()
        stray = self.output / "stray.pdf"
        stray.write_bytes(b"%PDF")
        self.assertEqual(self.client.get("/download/stray.pdf").status_code, 404)
        self.assertEqual(stray.read_bytes(), b"%PDF")
        self.assertFalse(direct_download_name("../outside.pdf"))
        self.assertEqual(self.client.get("/download/C:outside.pdf").status_code, 400)
        self.assertEqual(self.client.get("/download/notes.txt").status_code, 400)
        other = self.app.test_client()
        self.assertTrue(self.teacher(other))
        self.assertEqual(other.get(f"/download/{body['document']}").status_code, 404)
        school = self.app.test_client()
        self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": "North Synthetic",
                "city": "Trial",
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.app.config["EDUNEXA_ACCOUNTS"].allow_entry_for_synthetic_test("SCH01")
        signed = school.post(
            "/api/school-login",
            json={
                "csrf_token": school.get("/api/school-login").get_json()["csrf_token"],
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.assertEqual(signed.status_code, 200, signed.get_data(as_text=True))
        self.assertEqual(school.get(f"/download/{body['pdf']}").status_code, 401)
        self.add(100331, "LKG", stem="Missing worksheet", asset_name="missing.png")
        missing = self.draft(token, "LKG", [100331])
        pdf_count = len(list(self.output.glob("*.pdf")))
        refused = self.generate(token, int(missing["id"]), paper_date="10-11-2026")
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(len(list(self.output.glob("*.pdf"))), pdf_count)
        self.png("corrupt.png", (8, 8))
        (self.assets / "corrupt.png").write_bytes(b"not-an-image")
        self.add(100332, "LKG", stem="Corrupt worksheet", asset_name="corrupt.png")
        corrupt = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "LKG",
                "subject": "MATH",
                "question_ids": [100332],
            },
        )
        self.assertEqual(corrupt.status_code, 400)


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _docx_facts(path: Path) -> tuple[str, str, list[float]]:
    document = Document(str(path))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    ratios = []
    for shape in document.inline_shapes:
        ratios.append(shape.width / shape.height)
    footer = document.sections[0].footer.paragraphs[0].text
    return "\n".join(parts), footer, ratios


def _pdf_facts(path: Path) -> tuple[str, str, list[tuple[float, float]], list[float], list[str]]:
    reader = PdfReader(str(path))
    pages = []
    ratios = []
    texts = []
    for page in reader.pages:
        box = page.mediabox
        pages.append((float(box.width), float(box.height)))
        texts.append(page.extract_text() or "")
        resources = page.get("/Resources")
        xobjects = None if resources is None else resources.get("/XObject")
        if xobjects is None:
            continue
        for image in xobjects.get_object().values():
            obj = image.get_object()
            if obj.get("/Subtype") == "/Image":
                ratios.append(float(obj.get("/Width")) / float(obj.get("/Height")))
    title = ""
    if reader.metadata is not None and reader.metadata.title:
        title = str(reader.metadata.title)
    return "\n".join(texts), title, pages, ratios, texts
