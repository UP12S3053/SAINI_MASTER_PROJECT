# -*- coding: utf-8 -*-
"""Synthetic home, paper, and account tests. No live store is opened."""
from __future__ import annotations

import ast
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
sys.path.insert(0, str(PLATFORM.parent))

from EDUNEXA_PLATFORM.app import create_app  # noqa: E402
from EDUNEXA_PLATFORM.config import load_config  # noqa: E402
from EDUNEXA_PLATFORM.contracts import ALLOWED_CLASSES, ALLOWED_SUBJECTS  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")
LEGACY_ROUTES = {
    "school-master": "/school",
    "paper-setter": "/paper",
    "enrollment": "/admin/subjects",
    "delivery": "/saini-queue",
    "registration": "/admin/schools",
    "portal": "/school-login",
    "rates": "/saini/paper-rates",
    "documents": "/saini/archive",
    "paper-order": "/saini/order",
    "id-cards": "/saini/idcard",
}
CARD_STATUS = {
    "school-master": "NOT_IMPLEMENTED",
    "paper-setter": "DEVELOPMENT",
    "enrollment": "DEVELOPMENT",
    "delivery": "NOT_IMPLEMENTED",
    "registration": "DEVELOPMENT",
    "portal": "DEVELOPMENT",
    "rates": "NOT_IMPLEMENTED",
    "documents": "NOT_IMPLEMENTED",
    "paper-order": "NOT_IMPLEMENTED",
    "id-cards": "BLOCKED",
}
PROTECTED = (
    "/",
    "/paper",
    "/admin/subjects",
    "/admin/schools",
    "/admin/school-register",
    "/account",
    "/portal",
    "/api/home",
    "/api/account",
    "/api/schools",
    "/api/paper/questions",
    "/school",
    "/saini-queue",
    "/saini/paper-rates",
    "/saini/archive",
    "/saini/order",
    "/saini/idcard",
)


class BatchHarness(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.config = load_config(
            {
                "EDUNEXA_ROOT": str(self.root),
                "EDUNEXA_ENV": "trial",
                "EDUNEXA_TRIAL_PASSWORD": "synthetic-pass",
                "EDUNEXA_SESSION_SECRET": "synthetic-secret",
                "EDUNEXA_TRIAL_DAYS": "7",
            }
        )
        self.app = create_app(self.config)
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)

    def teacher(self, client=None) -> str:
        active = self.client if client is None else client
        accepted = active.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 200)
        home = active.get("/api/home")
        self.assertEqual(home.status_code, 200)
        token = home.get_json()["csrf_token"]
        self.assertTrue(token)
        return token


class HomeTests(BatchHarness):
    def test_ten_cards_match_the_legacy_route_table(self) -> None:
        token = self.teacher()
        body = self.client.get("/api/home").get_json()
        cards = {card["card_id"]: card for card in body["cards"]}
        self.assertEqual(list(cards), list(LEGACY_ROUTES))
        self.assertEqual({card_id: card["route"] for card_id, card in cards.items()}, LEGACY_ROUTES)
        self.assertEqual({card_id: card["status"] for card_id, card in cards.items()}, CARD_STATUS)
        self.assertNotIn("AVAILABLE", CARD_STATUS.values())
        self.assertEqual(cards["id-cards"]["feature_ids"], ["LF-022"])
        self.assertEqual(cards["paper-setter"]["feature_ids"], ["LF-007"])
        self.assertIn("Records-domain directory only", cards["school-master"]["detail"])
        self.assertEqual(cards["school-master"]["feature_ids"], ["LF-005"])
        self.assertTrue(token)

    def test_dashboard_renders_every_card_without_secrets(self) -> None:
        self.teacher()
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("System Modules", html)
        for card_id, route in LEGACY_ROUTES.items():
            self.assertIn(f'data-module="{card_id}"', html)
            self.assertIn(f'href="{route}"', html)
        self.assertNotIn("synthetic-pass", html)
        self.assertNotIn("synthetic-secret", html)
        self.assertNotIn(str(self.root), html)
        self.assertNotIn("D:\\", html)

    def test_unauthenticated_cards_and_unknown_routes_are_denied(self) -> None:
        for path in PROTECTED:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 401, path)
            expected = "school session required" if path == "/portal" else "teacher session required"
            self.assertEqual(response.get_json()["error"], expected, path)
        login = self.client.get("/school-login")
        self.assertEqual(login.status_code, 200)
        self.assertNotIn("synthetic-secret", login.get_data(as_text=True))
        missing = self.client.get("/not-a-module")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.get_json()["error"], "not found")
        self.assertNotIn("Traceback", missing.get_data(as_text=True))
        self.assertEqual(self.client.get("/safe-utilities").status_code, 404)

    def test_every_card_destination_answers_and_blocked_cards_do_not_claim_success(self) -> None:
        self.teacher()
        for card_id, route in LEGACY_ROUTES.items():
            response = self.client.get(route)
            self.assertEqual(response.status_code, 200, route)
            html = response.get_data(as_text=True)
            self.assertNotIn("completed successfully", html.lower())
            if CARD_STATUS[card_id] in {"BLOCKED", "NOT_IMPLEMENTED"}:
                self.assertIn(f'data-status="{CARD_STATUS[card_id]}"', html)
                self.assertNotIn("<form", html.split("<main>", 1)[1])
        health = self.client.get("/health").get_json()
        self.assertEqual(health["registered_features"]["LF-007"], "SYNTHETIC")
        self.assertNotIn("LF-022", health["registered_features"])
        self.assertNotIn("LF-012", health["registered_features"])
        self.assertNotIn("LF-035", health["registered_features"])


class PaperTests(BatchHarness):
    def _draft(self, token: str, ids: list[object], **extra: object):
        payload = {
            "csrf_token": token,
            "school_code": "SCH01",
            "board": "1",
            "class_level": "III",
            "subject": "MATH",
            "question_ids": ids,
        }
        payload.update(extra)
        return self.client.post("/api/paper/drafts", json=payload)

    def test_filter_orders_by_merit_and_rejects_unknown_values(self) -> None:
        self.teacher()
        listed = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH")
        self.assertEqual(listed.status_code, 200)
        body = listed.get_json()
        self.assertTrue(body["fixture"])
        self.assertEqual([item["id"] for item in body["questions"]], [2, 1])
        self.assertTrue(all(item["image"] is False for item in body["questions"]))
        self.assertNotIn("image_path", listed.get_data(as_text=True))
        empty = self.client.get("/api/paper/questions?board=1&class=NURSERY&subject=MATH")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.get_json()["questions"], [])
        rejected = self.client.get("/api/paper/questions?board=1&class=III&subject=COMPUTER")
        self.assertEqual(rejected.status_code, 400)
        self.assertIn("Unsupported subject", rejected.get_json()["error"])
        self.assertEqual(
            self.client.get("/api/paper/questions?board=2&class=III&subject=MATH").status_code,
            400,
        )

    def test_draft_create_edit_preview_and_session_isolation(self) -> None:
        token = self.teacher()
        created = self._draft(token, [2, 1])
        self.assertEqual(created.status_code, 200)
        draft = created.get_json()
        self.assertIsNone(draft["document"])
        self.assertEqual([item["id"] for item in draft["questions"]], [2, 1])
        preview = self.client.get(f"/api/paper/drafts/{draft['id']}/preview")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.get_json()["images"], "unresolved")
        self.assertNotIn("image_path", preview.get_data(as_text=True))
        kept = self.client.post(
            f"/api/paper/drafts/{draft['id']}",
            json={"csrf_token": token, "question_ids": ""},
        )
        self.assertEqual(kept.status_code, 200)
        self.assertTrue(kept.get_json()["kept_existing"])
        self.assertEqual([item["id"] for item in kept.get_json()["questions"]], [2, 1])
        changed = self.client.post(
            f"/api/paper/drafts/{draft['id']}",
            json={"csrf_token": token, "question_ids": [1]},
        )
        self.assertEqual([item["id"] for item in changed.get_json()["questions"]], [1])
        blocked = self.client.post(
            f"/api/paper/drafts/{draft['id']}",
            json={"csrf_token": token, "subject": "ENGLISH", "question_ids": [3]},
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(
            [item["id"] for item in self.client.get(f"/api/paper/drafts/{draft['id']}").get_json()["questions"]],
            [1],
        )
        other = self.app.test_client()
        self.teacher(other)
        self.assertEqual(other.get(f"/api/paper/drafts/{draft['id']}").status_code, 404)
        self.assertEqual(self.client.post("/logout").status_code, 200)
        self.assertEqual(self.client.get(f"/api/paper/drafts/{draft['id']}").status_code, 401)
        self.teacher()
        self.assertEqual(self.client.get(f"/api/paper/drafts/{draft['id']}").status_code, 404)

    def test_invalid_draft_payloads_do_not_write_a_document(self) -> None:
        token = self.teacher()
        cases = (
            ({"question_ids": []}, "Please select at least one question."),
            ({"question_ids": [1, 1]}, "The same question cannot be selected more than once."),
            ({"question_ids": list(range(1, 22))}, "Maximum 20 questions can be selected."),
            ({"question_ids": [{"id": 1, "marks": 21}]}, "Question selection or marks are invalid."),
            ({"question_ids": [3]}, "do not belong"),
            ({"question_ids": [1], "image_path": r"..\secret.png"}, "filesystem paths are not accepted"),
            ({"question_ids": [1], "school_code": r"..\OUT"}, "School code must be 3 to 12 letters or digits"),
        )
        for override, expected in cases:
            response = self._draft(token, override.pop("question_ids"), **override)
            self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
            self.assertIn(expected, response.get_json()["error"])
        self.assertFalse(any(self.root.rglob("*.docx")))
        self.assertEqual(self.client.post("/api/paper/drafts", json={"question_ids": [1]}).status_code, 403)
        invalid = self.client.post(
            "/api/paper/drafts",
            data="{",
            content_type="application/json",
            headers={"X-EDUNEXA-CSRF": token},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.get_json()["error"], "invalid payload")

    def test_paper_page_can_create_a_draft_from_the_form(self) -> None:
        self.teacher()
        page = self.client.get("/paper?board=1&class=III&subject=MATH")
        html = page.get_data(as_text=True)
        self.assertLess(html.index("Synthetic merit five"), html.index("Synthetic merit two"))
        token = html.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]
        created = self.client.post(
            "/paper/drafts",
            data={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": "2",
            },
        )
        self.assertEqual(created.status_code, 200)
        self.assertIn("Synthetic merit five", created.get_data(as_text=True))
        self.assertIn("No document file was written", created.get_data(as_text=True))


class AccountTests(BatchHarness):
    def _school(self, token: str, **extra: object):
        payload = {
            "csrf_token": token,
            "school_name": "North Synthetic",
            "city": "Trial",
            "school_code": "SCH01",
            "password": "school-pass-1",
        }
        payload.update(extra)
        return self.client.post("/api/schools", json=payload)

    def test_school_registration_stays_draft_and_hides_the_hash(self) -> None:
        token = self.teacher()
        created = self._school(token)
        self.assertEqual(created.status_code, 201)
        body = created.get_json()
        self.assertEqual(body["status"], "DRAFT")
        self.assertEqual(body["activated"], 0)
        self.assertNotIn("password", body)
        text = created.get_data(as_text=True)
        stored = self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("SCH01")
        self.assertTrue(stored.startswith("pbkdf2_sha256$200000$"))
        self.assertNotIn(stored, text)
        self.assertNotIn("pbkdf2", text)
        listed = self.client.get("/api/schools")
        self.assertNotIn(stored, listed.get_data(as_text=True))
        short = self._school(token, school_code="SCH02", password="short")
        self.assertEqual(short.status_code, 400)
        duplicate = self._school(token)
        self.assertEqual(duplicate.status_code, 409)
        self.assertIn("School code already exists: SCH01", duplicate.get_json()["error"])
        activated = self._school(token, school_code="SCH03", status="ACTIVE", activated=1)
        self.assertEqual(activated.status_code, 400)
        self.assertNotIn("SCH03", self.client.get("/api/schools").get_data(as_text=True))

    def test_draft_school_cannot_enter_and_active_school_is_isolated(self) -> None:
        token = self.teacher()
        self._school(token)
        self._school(token, school_code="SCH02", school_name="South Synthetic", city="Other")
        school = self.app.test_client()
        school_csrf = school.get("/api/school-login").get_json()["csrf_token"]
        refused = school.post(
            "/api/school-login",
            json={"csrf_token": school_csrf, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(refused.status_code, 403)
        wrong = school.post(
            "/api/school-login",
            json={
                "csrf_token": school.get("/api/school-login").get_json()["csrf_token"],
                "school_code": "SCH01",
                "password": "not-the-password",
            },
        )
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(school.get("/portal").status_code, 401)
        self.assertEqual(school.get("/api/account").status_code, 401)
        store = self.app.config["EDUNEXA_ACCOUNTS"]
        store.allow_entry_for_synthetic_test("SCH01")
        store.allow_entry_for_synthetic_test("SCH02")
        signed = school.post(
            "/api/school-login",
            json={
                "csrf_token": school.get("/api/school-login").get_json()["csrf_token"],
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.assertEqual(signed.status_code, 200)
        school_token = signed.get_json()["csrf_token"]
        account = school.get("/api/account")
        self.assertEqual(account.get_json()["role"], "school")
        self.assertEqual(account.get_json()["school_code"], "SCH01")
        self.assertNotIn("pbkdf2", account.get_data(as_text=True))
        self.assertNotIn("synthetic-secret", account.get_data(as_text=True))
        other = self.app.test_client()
        other.get("/api/school-login")
        other_signed = other.post(
            "/api/school-login",
            json={
                "csrf_token": other.get("/api/school-login").get_json()["csrf_token"],
                "school_code": "SCH02",
                "password": "school-pass-1",
            },
        )
        other_token = other_signed.get_json()["csrf_token"]
        denied = school.post(
            "/api/account",
            json={"csrf_token": school_token, "school_code": "SCH02", "city": "Taken"},
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(other.get("/api/account").get_json()["city"], "Other")
        kept = school.post("/api/account", json={"csrf_token": school_token, "city": "  NAN "})
        self.assertEqual(kept.status_code, 200)
        self.assertEqual(kept.get_json()["city"], "Trial")
        self.assertTrue(kept.get_json()["kept_existing"])
        frozen = school.post(
            "/api/account",
            json={"csrf_token": school_token, "password": "another-pass", "city": "West"},
        )
        self.assertEqual(frozen.status_code, 400)
        self.assertEqual(school.get("/api/account").get_json()["city"], "Trial")
        self.assertEqual(school.get("/paper").status_code, 401)
        self.assertEqual(school.get("/api/schools").status_code, 401)
        self.assertEqual(school.post("/school-logout", json={"csrf_token": school_token}).status_code, 200)
        self.assertEqual(school.get("/api/account").status_code, 401)
        self.assertEqual(other.get("/api/account").status_code, 200)
        self.assertNotEqual(other_token, "")

    def test_teacher_profile_is_per_session_and_enrollment_stays_draft(self) -> None:
        token = self.teacher()
        profile = self.client.get("/api/account")
        self.assertEqual(profile.get_json()["role"], "teacher")
        self.assertNotIn("synthetic-pass", profile.get_data(as_text=True))
        self.assertNotIn("synthetic-secret", profile.get_data(as_text=True))
        self.assertNotIn(str(self.root), profile.get_data(as_text=True))
        saved = self.client.post("/api/account", json={"csrf_token": token, "display_label": "Room 2"})
        self.assertEqual(saved.get_json()["display_label"], "Room 2")
        blank = self.client.post("/api/account", json={"csrf_token": token, "display_label": ""})
        self.assertEqual(blank.get_json()["display_label"], "Room 2")
        self.assertTrue(blank.get_json()["kept_existing"])
        rejected = self.client.post("/api/account", json={"csrf_token": token, "display_label": "<script>"})
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(self.client.get("/api/account").get_json()["display_label"], "Room 2")
        other = self.app.test_client()
        self.teacher(other)
        self.assertEqual(other.get("/api/account").get_json()["display_label"], "Teacher trial")
        created = self.client.post(
            "/api/subjects",
            json={
                "csrf_token": token,
                "board_code": "HB",
                "class_level": "III",
                "subject": "MATH",
                "content_type": "text_questions",
                "template_policy": "separate_master",
            },
        )
        self.assertEqual(created.status_code, 201)
        enrollment = created.get_json()
        self.assertEqual(enrollment["status"], "DRAFT")
        self.assertEqual(enrollment["activated"], 0)
        self.assertEqual(enrollment["template_path"], "subject_templates/III-MATH")
        self.assertFalse((self.root / "subject_templates").exists())
        duplicate = self.client.post(
            "/api/subjects",
            json={"csrf_token": token, "board_code": "HB", "class_level": "III", "subject": "MATH"},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(
            duplicate.get_json()["error"],
            "This board/class/subject enrollment already exists. No duplicate was created.",
        )
        invalid = self.client.post(
            "/api/subjects",
            json={"csrf_token": token, "board_code": "HB", "class_level": "III", "subject": "COMPUTER"},
        )
        self.assertEqual(invalid.status_code, 400)
        forced = self.client.post(
            "/api/subjects",
            json={
                "csrf_token": token,
                "board_code": "HB",
                "class_level": "IV",
                "subject": "MATH",
                "activated": 1,
                "template_root": r"..\outside",
            },
        )
        self.assertEqual(forced.status_code, 400)
        listed = self.client.get("/api/subjects").get_json()
        self.assertEqual(listed["classes"], list(ALLOWED_CLASSES))
        self.assertEqual(listed["subjects"], list(ALLOWED_SUBJECTS))
        self.assertEqual(len(listed["enrollments"]), 1)
        self.assertEqual(self.client.post("/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/account").status_code, 401)
        self.assertEqual(self.client.get("/admin/subjects").status_code, 401)


class SecurityTests(BatchHarness):
    def test_platform_source_has_no_live_dependency(self) -> None:
        banned = (
            "paper_bank.db",
            "student_data",
            "SCHOOL_MASTER",
            "SAINI_TEACHER_TRIAL",
            "SHRI_JAI",
            "sqlite3",
            "gspread",
            "MAIN_ASSISTANT",
            "school_records",
        )
        for path in PLATFORM.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
            imported: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".")[0])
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
            self.assertNotIn("app.run", text)
            self.assertNotIn(":5001", text)
            for name in banned:
                if read_only_connector and name == "sqlite3":
                    continue
                self.assertNotIn(name, text, path.name)

    def test_allow_lists_match_the_recorded_enrollment_rule(self) -> None:
        self.assertEqual(
            ALLOWED_CLASSES,
            ("NURSERY", "LKG", "UKG", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"),
        )
        self.assertEqual(ALLOWED_SUBJECTS, ("ENGLISH", "HINDI", "MATH", "SCIENCE", "SST", "EVS", "GK"))


if __name__ == "__main__":
    unittest.main()
