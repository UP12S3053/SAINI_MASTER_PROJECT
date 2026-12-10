# -*- coding: utf-8 -*-
"""In-memory paper drafts. A draft belongs to one teacher session."""
from __future__ import annotations

from pathlib import Path
from threading import Lock

from .contracts import is_blank
from .logging_setup import log_event
from .paper_document import write_docx
from .paper_pdf import file_sha256, write_pdf
from .paper_layout import build_layout
from .paper_preview import build_preview, public_draft
from .paper_validator import (
    PaperValidationError,
    coerce_question_ids,
    confirmed_time,
    organize_sections,
    school_code,
    select_questions,
)
from .question_bank import QuestionBank, board_id
from .question_bank_import import ImportHistory, build_question_preview


class PaperStore:
    def __init__(self) -> None:
        self.bank = QuestionBank()
        self._lock = Lock()
        self._next = 1
        self._drafts: dict[int, dict[str, object]] = {}
        self._outputs: dict[str, str] = {}
        self._attempts: dict[str, str] = {}
        self.fail_docx = False
        self.fail_pdf = False
        self.question_imports = ImportHistory()

    def list_questions(self, board: str, class_level: str, subject: str, **filters: str) -> list[dict[str, object]]:
        return self.bank.list_questions(board, class_level, subject, **filters)

    def import_questions(self, records: object, evidence: str) -> list[dict[str, object]]:
        with self._lock:
            return self.bank.import_source(records, evidence)

    def question_snapshot(self) -> list[dict[str, object]]:
        with self._lock:
            return self.bank.snapshot()

    def preview_question_import(
        self,
        path: str,
        *,
        enabled: bool,
        asset_root: str | None,
        asset_root_id: str,
    ) -> dict[str, object]:
        snapshot = self.question_snapshot()
        return build_question_preview(
            path,
            snapshot,
            enabled=enabled,
            asset_root=asset_root,
            asset_root_id=asset_root_id,
        )

    def commit_question_import(
        self,
        path: str,
        import_id: str,
        *,
        enabled: bool,
        asset_root: str | None,
        asset_root_id: str,
    ) -> dict[str, object]:
        with self._lock:
            preview = build_question_preview(
                path,
                self.bank.snapshot(),
                enabled=enabled,
                asset_root=asset_root,
                asset_root_id=asset_root_id,
            )
            return self.question_imports.commit(self.bank, preview, import_id)

    def create_draft(
        self,
        owner: str,
        *,
        school_code: str,
        board: str,
        class_level: str,
        subject: str,
        question_ids: list[dict[str, int]],
        asset_root: str | None = None,
        sections: object = None,
        time_label: object = None,
    ) -> dict[str, object]:
        selected = select_questions(
            self.bank,
            question_ids,
            board,
            class_level,
            subject,
            allow_empty=False,
            asset_root=asset_root,
        )
        grouped = organize_sections(selected, sections)
        selected = _apply_order(selected, grouped)
        draft = {
            "id": 0,
            "school_code": school_code_value(school_code),
            "board_id": board_id(board),
            "class_level": selected[0]["class_level"],
            "subject": selected[0]["subject"],
            "questions": selected,
            "sections": grouped,
            "time_label": confirmed_time(time_label),
            "review_status": "draft",
            "document": None,
            "owner": owner,
            "kept_existing": False,
        }
        with self._lock:
            draft_id = self._next
            self._next += 1
            draft["id"] = draft_id
            self._drafts[draft_id] = draft
        log_event("paper_draft_created")
        return public_draft(draft)

    def get_draft(self, owner: str, draft_id: int) -> dict[str, object] | None:
        with self._lock:
            draft = self._owned(owner, draft_id)
            return None if draft is None else public_draft(draft)

    def preview(self, owner: str, draft_id: int) -> dict[str, object] | None:
        with self._lock:
            draft = self._owned(owner, draft_id)
            return None if draft is None else build_preview(draft)

    def update_draft(
        self,
        owner: str,
        draft_id: int,
        payload: dict[str, object],
        asset_root: str | None = None,
    ) -> dict[str, object] | None:
        _reject_unconfirmed(payload)
        with self._lock:
            draft = self._owned(owner, draft_id)
            if draft is None:
                return None
            _reject_identity_change(draft, payload)
            questions = list(draft["questions"])  # type: ignore[arg-type]
            kept = True
            if "question_ids" in payload and not _ids_blank(payload.get("question_ids")):
                questions = select_questions(
                    self.bank,
                    coerce_question_ids(payload.get("question_ids")),
                    str(draft["board_id"]),
                    str(draft["class_level"]),
                    str(draft["subject"]),
                    allow_empty=False,
                    asset_root=asset_root,
                )
                kept = False
            sections = draft["sections"]
            if "sections" in payload and payload.get("sections") is not None:
                sections = organize_sections(questions, payload.get("sections"))
                questions = _apply_order(questions, sections)
                kept = False
            elif not kept:
                sections = organize_sections(questions, None)
            draft["questions"] = questions
            draft["sections"] = sections
            draft["kept_existing"] = kept
            if "time_label" in payload:
                draft["time_label"] = confirmed_time(payload.get("time_label"))
            return public_draft(draft)

    def generate(
        self,
        owner: str,
        draft_id: int,
        output_dir: str,
        asset_root: str | None = None,
        school_name: str | None = None,
    ) -> dict[str, object] | None:
        with self._lock:
            draft = self._owned(owner, draft_id)
            if draft is None:
                return None
            preview = build_preview(draft)
            if preview["preview_state"] == "VALIDATION_FAILED":
                issue = preview["issues"][0]
                raise PaperValidationError(str(issue["message"]), str(issue["code"]))
            directory = Path(output_dir)
            if not directory.is_dir():
                raise PaperValidationError("document output is not configured", "output_unconfigured")
            layout_source = dict(draft)
            if isinstance(school_name, str) and school_name.strip():
                layout_source["school_name"] = school_name.strip()
            layout = build_layout(layout_source)
            docx_path = directory / f"synthetic-draft-{int(draft['id'])}.docx"
            pdf_path = directory / f"synthetic-draft-{int(draft['id'])}.pdf"
            pending_images = directory / "composite_images.pending"
            self._refuse_foreign(owner, docx_path)
            self._refuse_foreign(owner, pdf_path)
            staging_docx = docx_path.with_name(docx_path.name + ".pending")
            staging_pdf = pdf_path.with_name(pdf_path.name + ".pending")
            image_cache: dict[tuple[str, int, int, int, str], Path] = {}
            try:
                if self.fail_docx:
                    self.fail_docx = False
                    raise PaperValidationError("document was not written", "generation_failed")
                write_docx(layout, staging_docx, asset_root, image_cache, pending_images)
                if self.fail_pdf:
                    self.fail_pdf = False
                    raise PaperValidationError("document was not written", "generation_failed")
                write_pdf(layout, staging_pdf, asset_root, image_cache, pending_images)
                self._install(staging_docx, staging_pdf, docx_path, pdf_path)
                self._attempts[docx_path.name] = owner
                self._attempts[pdf_path.name] = owner
                _promote_tree(pending_images, directory / "composite_images")
            except Exception:
                self._abandon(owner, staging_docx, staging_pdf, docx_path, pdf_path)
                _discard_tree(pending_images)
                raise
            draft["document"] = docx_path.name
            draft["pdf"] = pdf_path.name
            draft["outputs"] = [
                {"name": docx_path.name, "kind": "docx", "sha256": file_sha256(docx_path)},
                {"name": pdf_path.name, "kind": "pdf", "sha256": file_sha256(pdf_path)},
            ]
            draft["review_status"] = "generated"
            draft["kept_existing"] = False
            self._attempts.pop(docx_path.name, None)
            self._attempts.pop(pdf_path.name, None)
            self._outputs[docx_path.name] = owner
            self._outputs[pdf_path.name] = owner
            log_event(
                "paper_pdf_generated",
                paper_code=str(layout["paper_code"]),
                docx_sha256=draft["outputs"][0]["sha256"],
                pdf_sha256=draft["outputs"][1]["sha256"],
            )
            return build_preview(draft)

    def output_owner(self, filename: str) -> str | None:
        with self._lock:
            return self._outputs.get(filename)

    def withhold_publication(self, owner: str, draft_id: int) -> None:
        """Keep written files, but do not report or serve an unfinished generation."""
        with self._lock:
            draft = self._owned(owner, draft_id)
            if draft is None:
                return
            for key in ("document", "pdf"):
                name = draft.get(key)
                if isinstance(name, str) and self._outputs.get(name) == owner:
                    self._outputs.pop(name, None)
                    self._attempts[name] = owner
            draft["document"] = None
            draft.pop("pdf", None)
            draft.pop("outputs", None)
            draft["review_status"] = "draft"

    def _refuse_foreign(self, owner: str, path: Path) -> None:
        if not path.is_file():
            return
        if self._outputs.get(path.name) == owner or self._attempts.get(path.name) == owner:
            return
        raise PaperValidationError("document output already exists", "output_conflict")

    def _install(self, staging_docx: Path, staging_pdf: Path, docx_path: Path, pdf_path: Path) -> None:
        backup_docx = docx_path.with_name(docx_path.name + ".previous")
        backup_pdf = pdf_path.with_name(pdf_path.name + ".previous")
        moved_docx = False
        moved_pdf = False
        installed_docx = False
        try:
            if docx_path.is_file():
                _discard(backup_docx)
                docx_path.replace(backup_docx)
                moved_docx = True
            if pdf_path.is_file():
                _discard(backup_pdf)
                pdf_path.replace(backup_pdf)
                moved_pdf = True
            staging_docx.replace(docx_path)
            installed_docx = True
            staging_pdf.replace(pdf_path)
        except Exception:
            if installed_docx:
                _discard(docx_path)
            if moved_docx and backup_docx.is_file():
                backup_docx.replace(docx_path)
            if moved_pdf:
                _discard(pdf_path)
                if backup_pdf.is_file():
                    backup_pdf.replace(pdf_path)
            _discard(staging_docx)
            _discard(staging_pdf)
            raise PaperValidationError("document was not written", "generation_failed") from None
        _discard(backup_docx)
        _discard(backup_pdf)

    def _abandon(
        self,
        owner: str,
        staging_docx: Path,
        staging_pdf: Path,
        docx_path: Path,
        pdf_path: Path,
    ) -> None:
        published = (
            docx_path.is_file()
            and pdf_path.is_file()
            and self._outputs.get(docx_path.name) == owner
            and self._outputs.get(pdf_path.name) == owner
        )
        if published:
            _discard(staging_docx)
            _discard(staging_pdf)
            return
        _discard(staging_pdf)
        if staging_docx.is_file():
            _discard(docx_path)
            staging_docx.replace(docx_path)
            self._attempts[docx_path.name] = owner

    def _owned(self, owner: str, draft_id: int) -> dict[str, object] | None:
        draft = self._drafts.get(draft_id)
        if draft is None or draft["owner"] != owner:
            return None
        return draft


def school_code_value(value: str) -> str:
    return school_code(value)


def _discard(path: Path) -> None:
    if path.is_file():
        path.unlink()


def _promote_tree(source: Path, destination: Path) -> None:
    if not source.exists():
        return
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        path.replace(target)
    _discard_tree(source)


def _discard_tree(path: Path) -> None:
    if not path.exists():
        return
    for child in sorted(path.rglob("*"), reverse=True):
        if child.is_file():
            child.unlink()
        elif child.is_dir():
            child.rmdir()
    path.rmdir()


def _apply_order(
    questions: list[dict[str, object]],
    sections: list[dict[str, object]],
) -> list[dict[str, object]]:
    by_id = {int(item["id"]): item for item in questions}
    return [by_id[int(qid)] for section in sections for qid in section["question_ids"]]


def _ids_blank(value: object) -> bool:
    if isinstance(value, list):
        return all(_ids_blank(item) for item in value)
    return is_blank(value)


def _reject_identity_change(draft: dict[str, object], payload: dict[str, object]) -> None:
    checks = {
        "school_code": str(draft["school_code"]),
        "board": str(draft["board_id"]),
        "board_id": str(draft["board_id"]),
        "class": str(draft["class_level"]),
        "class_level": str(draft["class_level"]),
        "subject": str(draft["subject"]),
    }
    for key, current in checks.items():
        if key not in payload or is_blank(payload.get(key)):
            continue
        incoming = str(payload.get(key)).strip()
        if key not in {"board", "board_id"}:
            incoming = incoming.upper()
        if incoming != current:
            raise PaperValidationError(
                "draft class and subject cannot be changed",
                "identity_locked",
            )


def _reject_unconfirmed(payload: dict[str, object]) -> None:
    if payload.get("template"):
        raise PaperValidationError("template is not configured", "template_missing")
    if "examination" in payload or "logo" in payload:
        raise PaperValidationError(
            "examination name is not a confirmed field",
            "unconfirmed_field",
        )
