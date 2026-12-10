# -*- coding: utf-8 -*-
"""Synthetic student-directory tests. No live workbook is opened."""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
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
from EDUNEXA_PLATFORM.errors import ConflictError  # noqa: E402
from EDUNEXA_PLATFORM.student_master_adapter import writer_status  # noqa: E402
from EDUNEXA_PLATFORM.student_records import consumer_view  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class StudentHarness(unittest.TestCase):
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
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])

    def teacher(self) -> str:
        accepted = self.client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 200)
        return self.client.get("/api/home").get_json()["csrf_token"]

    def records_school(self, token: str, code: str, name: str) -> None:
        created = self.client.post(
            "/api/records-domain/schools",
            json={"csrf_token": token, "school_code": code, "school_name": name},
        )
        self.assertEqual(created.status_code, 201)

    def enroll(self, token: str, **extra):
        payload = {"csrf_token": token, "school_code": "SCH01", "student_name": "Asha"}
        payload.update(extra)
        return self.client.post("/api/students", json=payload)


class StudentWorkflowTests(StudentHarness):
    def test_enrollment_retrieval_and_school_association(self) -> None:
        self.assertEqual(self.client.get("/api/students").status_code, 401)
        token = self.teacher()
        self.records_school(token, "SCH01", "North School")
        paper_only = self.client.post(
            "/api/students",
            json={"csrf_token": token, "school_code": "SCH02", "student_name": "Asha"},
        )
        self.assertEqual(paper_only.status_code, 400)
        created = self.enroll(token, father_name="Ram", **{"class": "III"})
        self.assertEqual(created.status_code, 201)
        body = created.get_json()
        self.assertTrue(body["synthetic_id"].startswith("SYN-"))
        self.assertNotIn("student_unique_id", body)
        self.assertEqual(body["uid_allocation"], "blocked")
        self.assertEqual(body["status"], "DRAFT")
        self.assertEqual(body["activated"], 0)
        self.assertEqual(body["school_code"], "SCH01")
        self.assertEqual(body["class"], "III")
        listed = self.client.get("/api/students", query_string={"school_code": "SCH01"}).get_json()
        self.assertEqual(listed["students"][0]["synthetic_id"], body["synthetic_id"])
        self.assertNotIn("student_name", listed["students"][0])
        self.assertNotIn("mob_number", listed["students"][0])
        read = self.client.get("/api/students/" + body["synthetic_id"]).get_json()
        self.assertEqual(read["student_name"], "Asha")
        events = self.client.get("/api/students/" + body["synthetic_id"] + "/audit").get_json()["events"]
        self.assertEqual(events[0]["action"], "enroll")
        self.assertNotIn("Asha", str(events))

    def test_duplicate_identity_and_cross_school_isolation(self) -> None:
        token = self.teacher()
        self.records_school(token, "SCH01", "North School")
        self.records_school(token, "SCH02", "South School")
        self.assertEqual(self.enroll(token, father_name="Ram").status_code, 201)
        duplicate = self.enroll(token, father_name="Ram")
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.get_json()["error"], "student identity is ambiguous")
        other = self.enroll(token, school_code="SCH02", student_name="Asha", father_name="Ram")
        self.assertEqual(other.status_code, 201)
        first = self.client.get("/api/students", query_string={"school_code": "SCH01"}).get_json()["students"][0]
        self.client.post("/logout")
        accounts = self.app.config["EDUNEXA_ACCOUNTS"]
        accounts.create_school("South School", "Hisar", "SCH02", "school-pass")
        accounts.allow_entry_for_synthetic_test("SCH02")
        school_csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        entered = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_csrf, "school_code": "SCH02", "password": "school-pass"},
        )
        self.assertEqual(entered.status_code, 200)
        denied = self.client.get("/api/students/" + first["synthetic_id"])
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn("student_name", denied.get_json())
        own = self.client.get("/api/students", query_string={"school_code": "SCH01"})
        self.assertEqual(own.status_code, 403)
        visible = self.client.get("/api/students").get_json()["students"]
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["school_code"], "SCH02")
        own_id = visible[0]["synthetic_id"]
        detail = self.client.get("/api/students/" + own_id).get_json()
        filled = self.client.post(
            "/api/students/" + own_id,
            json={"csrf_token": entered.get_json()["csrf_token"], "fingerprint": detail["fingerprint"], "class": "IV"},
        )
        self.assertEqual(filled.status_code, 200)
        self.assertEqual(filled.get_json()["class"], "IV")
        self.assertEqual(filled.get_json()["school_code"], "SCH02")
        self.assertEqual(self.client.post("/api/students", json={"csrf_token": entered.get_json()["csrf_token"], "school_code": "SCH02", "student_name": "New"}).status_code, 401)

    def test_blank_fill_protection_and_immutability(self) -> None:
        token = self.teacher()
        self.records_school(token, "SCH01", "North School")
        created = self.enroll(token, father_name="Ram").get_json()
        sid = created["synthetic_id"]
        fingerprint = created["fingerprint"]
        blocked = self.client.post(
            "/api/students/" + sid,
            json={"csrf_token": token, "fingerprint": fingerprint, "student_name": "Other", "class": "IV"},
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.get_json()["error"], "field is protected")
        unchanged = self.client.get("/api/students/" + sid).get_json()
        self.assertEqual(unchanged["student_name"], "Asha")
        self.assertEqual(unchanged["class"], "")
        self.assertEqual(unchanged["fingerprint"], fingerprint)
        preserved = self.client.post(
            "/api/students/" + sid,
            json={"csrf_token": token, "fingerprint": fingerprint, "mob_number": "   "},
        )
        self.assertEqual(preserved.status_code, 200)
        self.assertEqual(preserved.get_json()["mob_number"], "")
        self.assertEqual(preserved.get_json()["fingerprint"], fingerprint)
        filled = self.client.post(
            "/api/students/" + sid,
            json={"csrf_token": token, "fingerprint": fingerprint, "class": "III"},
        )
        self.assertEqual(filled.status_code, 200)
        self.assertEqual(filled.get_json()["class"], "III")
        self.assertNotEqual(filled.get_json()["fingerprint"], fingerprint)
        uid = self.client.post(
            "/api/students/" + sid,
            json={"csrf_token": token, "fingerprint": filled.get_json()["fingerprint"], "student_unique_id": "SYN-999999"},
        )
        self.assertEqual(uid.status_code, 409)
        self.assertEqual(uid.get_json()["error"], "uid cannot be changed")
        school = self.client.post(
            "/api/students/" + sid,
            json={"csrf_token": token, "fingerprint": filled.get_json()["fingerprint"], "school_code": "SCH02"},
        )
        self.assertEqual(school.status_code, 409)
        stale = self.client.post(
            "/api/students/" + sid,
            json={"csrf_token": token, "fingerprint": fingerprint, "address": "Lane"},
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.get_json()["error"], "fingerprint conflict")
        self.assertEqual(self.client.get("/api/students/" + sid).get_json()["address"], "")

    def test_authorization_types_and_draft_consumers(self) -> None:
        token = self.teacher()
        self.records_school(token, "SCH01", "North School")
        created = self.enroll(token).get_json()
        sid = created["synthetic_id"]
        self.assertEqual(self.client.put("/api/students").status_code, 405)
        boolean = self.enroll(token, student_name=True)
        self.assertEqual(boolean.status_code, 400)
        typed = self.client.post(
            "/api/students",
            json={"csrf_token": token, "school_code": True, "student_name": "Asha"},
        )
        self.assertEqual(typed.status_code, 400)
        traversal = self.enroll(token, student_name=r"..\outside")
        self.assertEqual(traversal.status_code, 400)
        path_key = self.enroll(token, workbook=r"D:\outside.xlsx")
        self.assertEqual(path_key.status_code, 400)
        allocated = self.enroll(token, student_unique_id="100")
        self.assertEqual(allocated.status_code, 409)
        self.assertEqual(allocated.get_json()["error"], "uid allocation is blocked")
        document = self.client.post(
            "/api/students/" + sid + "/document",
            json={"csrf_token": token, "consumer": "id_card"},
        )
        self.assertEqual(document.status_code, 409)
        active = {
            "status": "ACTIVE",
            "synthetic_id": "SYN-000099",
            "school_code": "SCH01",
            "class": "III",
            "student_name": "Asha",
            "father_name": "Ram",
            "mob_number": "hidden",
            "address": "hidden",
            "STUDENT_PHOTO_PATH": "photo.png",
        }
        card = consumer_view(active, "id_card")
        self.assertEqual(set(card), {"synthetic_id", "school_code", "class", "photo_status", "consumer", "synthetic"})
        self.assertEqual(card["photo_status"], "declared")
        self.assertNotIn("mob_number", card)
        slip = consumer_view(active, "marksheet")
        self.assertEqual(set(slip), {"synthetic_id", "school_code", "class", "consumer", "synthetic"})
        admit = consumer_view(active, "admit_card")
        self.assertEqual(set(admit), {"synthetic_id", "school_code", "class", "student_name", "consumer", "synthetic"})
        self.assertNotIn("address", admit)
        status = self.client.get("/api/student-writer").get_json()
        self.assertEqual(status["connected"], False)
        self.assertEqual(status["uid_allocation"], "blocked")
        self.assertEqual(writer_status()["live_workbook"], False)
        refused = self.client.post("/api/student-writer", json={"csrf_token": token, "workbook": "live.xlsx"})
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.get_json()["error"], "writer is not connected")

    def test_expired_session_and_concurrent_enrollment(self) -> None:
        marker = self.root / "06_CONFIG" / "RUNTIME" / ".edunexa_trial_started_utc"
        marker.parent.mkdir(parents=True)
        marker.write_text(datetime(2020, 1, 1, tzinfo=timezone.utc).isoformat(), encoding="utf-8")
        expired = self.client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(expired.status_code, 403)
        other = Path(tempfile.mkdtemp())
        fresh = create_app(
            load_config(
                {
                    "EDUNEXA_ROOT": str(other),
                    "EDUNEXA_ENV": "trial",
                    "EDUNEXA_TRIAL_PASSWORD": "synthetic-pass",
                    "EDUNEXA_SESSION_SECRET": "synthetic-secret",
                    "EDUNEXA_TRIAL_DAYS": "7",
                }
            )
        )
        client = fresh.test_client()
        accepted = client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 200)
        token = client.get("/api/home").get_json()["csrf_token"]
        self.assertEqual(
            client.post(
                "/api/records-domain/schools",
                json={"csrf_token": token, "school_code": "SCH01", "school_name": "North School"},
            ).status_code,
            201,
        )
        store = fresh.config["EDUNEXA_STUDENTS"]
        domains = fresh.config["EDUNEXA_DOMAINS"]
        barrier = threading.Barrier(2)
        outcomes: list[str] = []

        def attempt() -> None:
            barrier.wait()
            try:
                store.enroll(domains, {"school_code": "SCH01", "student_name": "Asha", "father_name": "Ram"}, "teacher")
                outcomes.append("created")
            except ConflictError:
                outcomes.append("conflict")

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(outcomes), ["conflict", "created"])
        self.assertEqual(len(store.list_school("SCH01")), 1)
