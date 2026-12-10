# -*- coding: utf-8 -*-
"""Project-owned record of generated paper files.

The seven-field paper register is not extended. This manifest records the
DOCX and PDF names, their hashes, and the teacher session that may download
them. It does not store question text or student names.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from .errors import EdunexaError
from .paper_pdf import file_sha256


class ManifestWriteError(EdunexaError):
    """The output manifest was not updated. Written documents stay on disk."""


class OutputManifest:
    def __init__(self) -> None:
        self._lock = Lock()
        self.fail_next = False

    def record(
        self,
        directory: Path,
        *,
        draft_id: int,
        paper_code: str,
        school_code: str,
        owner: str,
        docx_name: str,
        docx_sha256: str,
        pdf_name: str,
        pdf_sha256: str,
        status: str,
        registration_status: str,
    ) -> dict[str, object]:
        if not all((paper_code, school_code, owner, docx_name, pdf_name, status, registration_status)):
            raise ManifestWriteError("output manifest could not be updated")
        if status != "completed" or registration_status != "recorded":
            raise ManifestWriteError("output manifest could not be updated")
        row = {
            "generation_id": paper_code,
            "draft_id": int(draft_id),
            "paper_code": paper_code,
            "school_code": school_code,
            "owner": owner,
            "docx_name": docx_name,
            "docx_sha256": docx_sha256,
            "pdf_name": pdf_name,
            "pdf_sha256": pdf_sha256,
            "status": status,
            "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "registration_status": registration_status,
        }
        with self._lock:
            if self.fail_next:
                self.fail_next = False
                raise ManifestWriteError("output manifest could not be updated")
            path = directory / "paper-output-manifest.json"
            payload = self._load(path)
            attempt = 1 + sum(1 for event in payload["history"] if event.get("paper_code") == paper_code)
            row["generation_id"] = f"{paper_code}#{attempt}"
            for event in payload["history"]:
                if event.get("paper_code") == paper_code and event.get("status") == "completed":
                    event["status"] = "superseded"
            payload["history"].append(dict(row))
            payload["current"][paper_code] = dict(row)
            self._save(path, payload)
            return dict(row)

    def verify(self, directory: Path, filename: str, owner: str) -> dict[str, object] | None:
        if not isinstance(owner, str) or not owner:
            return None
        try:
            with self._lock:
                payload = self._load(directory / "paper-output-manifest.json")
        except ManifestWriteError:
            return None
        for row in payload["current"].values():
            kind = ""
            if row.get("docx_name") == filename:
                kind = "docx_sha256"
            elif row.get("pdf_name") == filename:
                kind = "pdf_sha256"
            if not kind:
                continue
            if row.get("owner") != owner:
                return None
            if row.get("status") != "completed" or row.get("registration_status") != "recorded":
                return None
            target = directory / filename
            if not target.is_file():
                return None
            if file_sha256(target) != row.get(kind):
                return None
            return dict(row)
        return None

    def read(self, directory: Path) -> dict[str, object]:
        with self._lock:
            return self._load(directory / "paper-output-manifest.json")

    def _load(self, path: Path) -> dict[str, object]:
        if not path.exists():
            return {"current": {}, "history": []}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ManifestWriteError("output manifest could not be updated") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("current"), dict) or not isinstance(payload.get("history"), list):
            raise ManifestWriteError("output manifest could not be updated")
        return payload

    def _save(self, path: Path, payload: dict[str, object]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.partial")
        try:
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(temporary, path)
        except OSError as exc:
            if temporary.exists():
                temporary.unlink()
            raise ManifestWriteError("output manifest could not be updated") from exc
