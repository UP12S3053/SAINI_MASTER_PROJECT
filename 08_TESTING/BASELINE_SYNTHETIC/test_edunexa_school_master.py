# -*- coding: utf-8 -*-
"""Synthetic domain-directory tests. No live workbook is opened."""
from __future__ import annotations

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

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class SchoolMasterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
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
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])

    def teacher(self) -> str:
        self.assertEqual(self.client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        token = self.client.get("/api/home").get_json()["csrf_token"]
        self.assertTrue(token)
        return token

    def test_valid_synthetic_school_creation(self) -> None:
        token = self.teacher()
        created = self.client.post(
            "/api/records-domain/schools",
            json={
                "csrf_token": token,
                "school_code": "sch01",
                "school_name": "North School",
                "mobile": "9000000001",
                "principal": "Asha",
                "address": "Lane 1",
            },
        )
        self.assertEqual(created.status_code, 201)
        body = created.get_json()
        self.assertTrue(body["synthetic"])
        self.assertEqual(body["domain"], "records")
        self.assertEqual(body["school_code"], "SCH01")
        self.assertEqual(body["status"], "DRAFT")
        self.assertEqual(body["activated"], 0)
        self.assertEqual(body["active"], "NO")
        self.assertEqual(body["sheet_id"], "")
        listed = self.client.get("/api/records-domain/schools").get_json()
        self.assertEqual(len(listed["schools"]), 1)
        self.assertNotIn("xlsx", created.get_data(as_text=True).lower())
        self.assertNotIn("D:\\", created.get_data(as_text=True))

    def test_duplicate_school_code_is_rejected(self) -> None:
        token = self.teacher()
        first = {
            "csrf_token": token,
            "school_code": "SCH01",
            "school_name": "North School",
        }
        self.assertEqual(self.client.post("/api/paper-domain/schools", json=first).status_code, 201)
        second = dict(first)
        second["school_name"] = "Other Name"
        duplicate = self.client.post("/api/paper-domain/schools", json=second)
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.get_json()["error"], "school code already exists")
        self.assertEqual(len(self.client.get("/api/paper-domain/schools").get_json()["schools"]), 1)

    def test_blank_field_preservation_and_nonempty_protection(self) -> None:
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "school_name": "North School",
                "mobile": "9000000001",
                "board": "HB",
            },
        )
        kept = self.client.post(
            "/api/paper-domain/schools/SCH01",
            json={"csrf_token": token, "mobile": "", "email": "office@example.test", "city": "Hisar"},
        )
        self.assertEqual(kept.status_code, 200)
        body = kept.get_json()
        self.assertEqual(body["mobile"], "9000000001")
        self.assertEqual(body["email"], "office@example.test")
        self.assertEqual(body["city"], "Hisar")
        protected = self.client.post(
            "/api/paper-domain/schools/SCH01",
            json={"csrf_token": token, "school_name": "Renamed", "city": "Other"},
        )
        self.assertEqual(protected.status_code, 409)
        self.assertEqual(protected.get_json()["error"], "field is protected")
        again = self.client.get("/api/paper-domain/schools/SCH01").get_json()
        self.assertEqual(again["school_name"], "North School")
        self.assertEqual(again["city"], "Hisar")
        code_change = self.client.post(
            "/api/paper-domain/schools/SCH01",
            json={"csrf_token": token, "school_code": "SCH02"},
        )
        self.assertEqual(code_change.status_code, 409)
        self.assertIsNone(self.client.get("/api/paper-domain/schools/SCH02").get_json().get("school_code"))

    def test_invalid_types_and_path_traversal_are_rejected(self) -> None:
        token = self.teacher()
        bad_type = self.client.post(
            "/api/records-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": 12},
        )
        self.assertEqual(bad_type.status_code, 400)
        self.assertEqual(bad_type.get_json()["error"], "invalid field type")
        traversal = self.client.post(
            "/api/records-domain/schools",
            json={
                "csrf_token": token,
                "school_code": r"..\outside",
                "school_name": "North School",
                "workbook": r"D:\outside.xlsx",
            },
        )
        self.assertEqual(traversal.status_code, 400)
        listed = self.client.get("/api/records-domain/schools").get_json()
        self.assertEqual(listed["schools"], [])
        query = self.client.get("/api/domains/identity", query_string={"school_code": r"..\outside"})
        self.assertEqual(query.status_code, 400)

    def test_school_session_cannot_read_another_school_and_teacher_can(self) -> None:
        token = self.teacher()
        for code, name in (("SCH01", "North School"), ("SCH02", "South School")):
            self.assertEqual(
                self.client.post(
                    "/api/records-domain/schools",
                    json={"csrf_token": token, "school_code": code, "school_name": name},
                ).status_code,
                201,
            )
        self.client.post("/logout")
        accounts = self.app.config["EDUNEXA_ACCOUNTS"]
        accounts.create_school("North School", "Hisar", "SCH01", "school-pass")
        accounts.allow_entry_for_synthetic_test("SCH01")
        school_csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        entered = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_csrf, "school_code": "SCH01", "password": "school-pass"},
        )
        self.assertEqual(entered.status_code, 200)
        denied = self.client.get("/api/records-domain/schools/SCH02")
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(self.client.get("/api/paper-domain/schools").status_code, 401)
        self.client.post("/logout")
        self.teacher()
        south = self.client.get("/api/records-domain/schools/SCH02").get_json()
        self.assertEqual(south["school_name"], "South School")
        north = self.client.get("/api/records-domain/schools/SCH01").get_json()
        self.assertEqual(north["school_name"], "North School")

    def test_draft_cannot_activate_or_enter_from_the_domain_record(self) -> None:
        token = self.teacher()
        created = self.client.post(
            "/api/records-domain/schools",
            json={"csrf_token": token, "school_code": "SCH09", "school_name": "Draft School", "active": "YES"},
        )
        self.assertEqual(created.status_code, 400)
        self.assertEqual(created.get_json()["error"], "activation is not available")
        self.assertEqual(
            self.client.post(
                "/api/records-domain/schools",
                json={"csrf_token": token, "school_code": "SCH09", "school_name": "Draft School"},
            ).status_code,
            201,
        )
        activated = self.client.post(
            "/api/records-domain/schools/SCH09/activate",
            json={"csrf_token": token, "active": "YES"},
        )
        self.assertEqual(activated.status_code, 404)
        row = self.client.get("/api/records-domain/schools/SCH09").get_json()
        self.assertEqual(row["status"], "DRAFT")
        self.assertEqual(row["activated"], 0)
        self.assertEqual(row["active"], "NO")
        self.client.post("/logout")
        portal = self.client.post(
            "/api/school-login",
            json={"school_code": "SCH09", "password": "school-pass"},
        )
        self.assertIn(portal.status_code, (401, 403))

    def test_cross_domain_conflict_does_not_copy_fields(self) -> None:
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "Paper Name", "address": "Paper Lane"},
        )
        self.client.post(
            "/api/records-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "Records Name", "address": "Paper Lane"},
        )
        identity = self.client.get("/api/domains/identity", query_string={"school_code": "SCH01"})
        self.assertEqual(identity.status_code, 200)
        body = identity.get_json()
        self.assertEqual(body["mapping"], "CONFLICT")
        self.assertEqual(body["conflict_fields"], ["school_name"])
        refused = self.client.post("/api/domains/sync", json={"csrf_token": token, "school_code": "SCH01"})
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.get_json()["error"], "domains are not synchronized")
        paper = self.client.get("/api/paper-domain/schools/SCH01").get_json()
        records = self.client.get("/api/records-domain/schools/SCH01").get_json()
        self.assertEqual(paper["school_name"], "Paper Name")
        self.assertEqual(records["school_name"], "Records Name")
        self.assertNotIn("D:\\", identity.get_data(as_text=True))

    def test_aligned_codes_stay_independent(self) -> None:
        token = self.teacher()
        payload = {
            "csrf_token": token,
            "school_code": "SCH04",
            "school_name": "Same Name",
            "mobile": "9000000004",
            "principal": "Asha",
            "address": "Lane 4",
        }
        self.assertEqual(self.client.post("/api/paper-domain/schools", json=payload).status_code, 201)
        self.assertEqual(self.client.post("/api/records-domain/schools", json=payload).status_code, 201)
        identity = self.client.get("/api/domains/identity", query_string={"school_code": "sch04"}).get_json()
        self.assertEqual(identity["mapping"], "ALIGNED")
        self.assertEqual(identity["domains"], ["paper", "records"])
        self.client.post(
            "/api/paper-domain/schools/SCH04",
            json={"csrf_token": token, "board": "HB", "email": "office@example.test"},
        )
        paper = self.client.get("/api/paper-domain/schools/SCH04").get_json()
        records = self.client.get("/api/records-domain/schools/SCH04").get_json()
        self.assertEqual(paper["board"], "HB")
        self.assertNotIn("board", records)
        self.assertEqual(records["sheet_id"], "")


if __name__ == "__main__":
    unittest.main()
