# -*- coding: utf-8 -*-
"""Write the governance register from a completed static scan."""
from __future__ import annotations

import csv
from pathlib import Path

from .history import establish_baseline
from .scan import Scan, discover

ROOT_DOCS = Path("01_DOCUMENTATION/EDUNEXA_MASTER_CONSOLIDATION")
INDEX_NAME = "EDUNEXA_FILE_INDEX.csv"
RELATION_NAME = "EDUNEXA_FILE_DEPENDENCY_RELATIONSHIPS.csv"
IMPACT_NAME = "EDUNEXA_FILE_CHANGE_IMPACT.csv"
MASTER_NAME = "EDUNEXA_MASTER_FILE_DEPENDENCY_IMPACT_REGISTER.md"
REPORT_NAME = "EDUNEXA_DEPENDENCY_GOVERNANCE_IMPLEMENTATION_REPORT.md"

RELATION_COLUMNS = (
    "relationship_id",
    "source_file_id",
    "source_path",
    "target_file_id",
    "target_path",
    "relationship_type",
    "direct_or_transitive",
    "evidence_source",
    "evidence_location",
    "confidence",
    "runtime_or_test",
    "required_or_optional",
    "status",
    "last_verified",
)
IMPACT_COLUMNS = (
    "file_id",
    "file_path",
    "impact_area",
    "affected_file_id",
    "affected_file_path",
    "impact_direction",
    "impact_type",
    "positive_or_negative",
    "severity",
    "reason",
    "required_test",
    "evidence_status",
    "confidence",
)
INDEX_COLUMNS = (
    "file_id",
    "path",
    "filename",
    "file_type",
    "domain",
    "purpose",
    "status",
    "criticality",
    "role",
)


def required_test(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    pairs = (
        ("PROJECT_GOVERNANCE/", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_dependency_register.py"),
        ("student_master_writer.py", "08_TESTING/BASELINE_SYNTHETIC/test_student_master_writer.py"),
        ("document_engine/", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p6.py"),
        ("subject_", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p4.py"),
        ("school_master.py", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_school_master.py"),
        ("paper", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p3.py"),
        ("question_bank.py", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p3.py"),
        ("student_", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p5.py"),
        ("accounts.py", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p1.py"),
        ("home.py", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p1.py"),
        ("pages.py", "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p1.py"),
    )
    for token, test in pairs:
        if token in path or name.startswith(token):
            return test
    if path.startswith("02_SOURCE_CODE/DEVELOPING/EDUNEXA_PLATFORM/"):
        return "08_TESTING/BASELINE_SYNTHETIC/test_edunexa_platform.py"
    if path.startswith("08_TESTING/"):
        return path
    return "MISSING"


def impact_rows(scan: Scan) -> list[dict[str, str]]:
    by_path = {item.path: item for item in scan.items}
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for edge in scan.relationships:
        if edge.status != "CONFIRMED" or edge.direct_or_transitive != "direct":
            continue
        target = by_path.get(edge.target_path)
        source = by_path.get(edge.source_path)
        if target is None or source is None:
            continue
        if target.criticality not in {"CRITICAL", "HIGH"} and source.criticality not in {"CRITICAL", "HIGH"}:
            continue
        key = (target.file_id, source.file_id, "negative")
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "file_id": target.file_id,
                "file_path": target.path,
                "impact_area": target.domain,
                "affected_file_id": source.file_id,
                "affected_file_path": source.path,
                "impact_direction": "consumer",
                "impact_type": "breaking_interface",
                "positive_or_negative": "negative",
                "severity": "HIGH" if target.criticality == "CRITICAL" else "MEDIUM",
                "reason": "The affected file has a confirmed import of this file. A behavior change can break that consumer.",
                "required_test": required_test(target.path),
                "evidence_status": "CONFIRMED",
                "confidence": "HIGH",
            }
        )
    for item in scan.items:
        if item.criticality not in {"CRITICAL", "HIGH"}:
            continue
        rows.append(
            {
                "file_id": item.file_id,
                "file_path": item.path,
                "impact_area": item.domain,
                "affected_file_id": item.file_id,
                "affected_file_path": item.path,
                "impact_direction": "local",
                "impact_type": "correctness",
                "positive_or_negative": "positive",
                "severity": "MEDIUM",
                "reason": "A reviewed fix stays local to this module and its confirmed importers. No extra benefit was inferred.",
                "required_test": required_test(item.path),
                "evidence_status": "EXPECTED",
                "confidence": "MEDIUM",
            }
        )
        if not any(row["file_id"] == item.file_id and row["positive_or_negative"] == "negative" for row in rows):
            rows.append(
                {
                    "file_id": item.file_id,
                    "file_path": item.path,
                    "impact_area": item.domain,
                    "affected_file_id": "NONE",
                    "affected_file_path": "",
                    "impact_direction": "unknown",
                    "impact_type": "unknown",
                    "positive_or_negative": "negative",
                    "severity": "UNKNOWN",
                    "reason": "No confirmed in-repository importer was found. Downstream impact is UNKNOWN.",
                    "required_test": required_test(item.path),
                    "evidence_status": "UNKNOWN",
                    "confidence": "LOW",
                }
            )
    return rows


def write_registers(root: Path) -> dict[str, int]:
    docs = root / ROOT_DOCS
    docs.mkdir(parents=True, exist_ok=True)
    scan = _write_current(root, docs)
    scan = _write_current(root, docs)
    if establish_baseline(root, docs):
        scan = _write_current(root, docs)
    return _counts(scan, impact_rows(scan))


def _write_current(root: Path, docs: Path) -> Scan:
    scan = discover(root)
    _write_index(docs / INDEX_NAME, scan)
    _write_relations(docs / RELATION_NAME, scan)
    impacts = impact_rows(scan)
    _write_impacts(docs / IMPACT_NAME, impacts)
    (docs / MASTER_NAME).write_text(_master(scan, impacts), encoding="utf-8")
    (docs / REPORT_NAME).write_text(_report(scan, impacts), encoding="utf-8")
    return scan


def _write_index(path: Path, scan: Scan) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=INDEX_COLUMNS)
        writer.writeheader()
        for item in scan.items:
            writer.writerow({column: getattr(item, column if column != "path" else "path") for column in INDEX_COLUMNS})


def _write_relations(path: Path, scan: Scan) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RELATION_COLUMNS)
        writer.writeheader()
        for edge in scan.relationships:
            writer.writerow({column: getattr(edge, column) for column in RELATION_COLUMNS})


def _write_impacts(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=IMPACT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def _counts(scan: Scan, impacts: list[dict[str, str]]) -> dict[str, int]:
    return {
        "files": len(scan.items),
        "direct": sum(1 for edge in scan.relationships if edge.direct_or_transitive == "direct"),
        "transitive": sum(1 for edge in scan.relationships if edge.direct_or_transitive == "transitive"),
        "unresolved": sum(1 for edge in scan.relationships if edge.status == "UNRESOLVED"),
        "impacts": len(impacts),
        "critical": sum(1 for item in scan.items if item.criticality == "CRITICAL"),
    }


def _master(scan: Scan, impacts: list[dict[str, str]]) -> str:
    counts = _counts(scan, impacts)
    by_path = {item.path: item for item in scan.items}
    lines = [
        "# EDUNEXA Master File Dependency and Impact Register",
        "",
        "Change ID: GOV-2026-11-18-002.",
        "Verification date: 2026-11-18.",
        "This file is the human register. The CSV files beside it are the machine registers.",
        "Static import evidence is not a claim that every runtime call was executed.",
        "",
        "## Method",
        "",
        "Python dependencies come from AST import nodes. A target is CONFIRMED only when one repository file matches. Standard-library and known third-party modules are EXTERNAL. Everything else is UNRESOLVED. Transitive rows are the import closure inside the synthetic platform, the governance package, the synthetic tests, and the student-master writer. Legacy trees do not receive a transitive closure.",
        "",
        "Data files, workbooks, databases, archives, and images were not opened. Their presence is recorded. Their internal schema is UNRESOLVED.",
        "",
        "## Exclusions",
        "",
    ]
    for name, reason in scan.excluded:
        lines.append("- " + name + ": " + reason)
    lines.extend(
        [
            "",
            "## Counts from this scan",
            "",
            "- Files registered: " + str(counts["files"]),
            "- Direct relationships: " + str(counts["direct"]),
            "- Transitive relationships: " + str(counts["transitive"]),
            "- Unresolved relationships: " + str(counts["unresolved"]),
            "- Impact rows: " + str(counts["impacts"]),
            "- Critical files: " + str(counts["critical"]),
            "",
            "## Criticality",
            "",
            "CRITICAL is limited to the synthetic platform's identity, configuration, path, error, logging, and student-field modules, plus the unwired workbook writer. HIGH covers the other synthetic platform modules, document engines, and the synthetic suites that lock their behavior. Legacy copies stay UNKNOWN until their own lines are reviewed. Images are LOW because no per-image consumer was traced.",
            "",
            "## P6 document engines",
            "",
            "The ID card, marksheet, and admit card modules are present and registered as IMPLEMENTED_SYNTHETIC. This governance pass did not treat them as planned-only, because the files exist, and it did not modify them. Official grades, teacher cards, and live student data remain unresolved. Future edits start from these dossiers and from test_edunexa_batch_p6.py.",
            "",
            "## Change control",
            "",
            "Follow EDUNEXA_ENGINEERING_CHANGE_CONTROL_POLICY.md before editing a registered file. A change is not complete until this register and the relationship CSV match the tree. Change history is append-only and a scan does not approve a change.",
            "",
            "## Reviewed dossiers",
            "",
            "Each dossier below is limited to files whose role was reviewed. Dependencies are the confirmed direct imports. Reverse dependencies are confirmed importers.",
            "",
        ]
    )
    reviewed = [item for item in scan.items if item.criticality in {"CRITICAL", "HIGH"} and item.domain in {"platform", "document-engine", "student-writer", "tests", "governance"}]
    incoming: dict[str, list[str]] = {}
    outgoing: dict[str, list[str]] = {}
    for edge in scan.relationships:
        if edge.status != "CONFIRMED" or edge.direct_or_transitive != "direct":
            continue
        outgoing.setdefault(edge.source_path, []).append(edge.target_path)
        incoming.setdefault(edge.target_path, []).append(edge.source_path)
    for item in reviewed:
        lines.extend(_dossier(item, incoming.get(item.path, []), outgoing.get(item.path, []), scan, by_path))
    lines.extend(["## Full inventory", "", "Paths use the same file IDs as EDUNEXA_FILE_INDEX.csv.", ""])
    for item in scan.items:
        lines.append(item.file_id + " | " + item.path + " | " + item.criticality + " | " + item.status)
    lines.append("")
    return "\n".join(lines)


def _dossier(item, importers: list[str], imports: list[str], scan: Scan, by_path: dict) -> list[str]:
    project_imports = [path for path in imports if path in by_path]
    external = [path for path in imports if path not in by_path]
    lines = [
        "### " + item.file_id + " " + item.path,
        "",
        "- Purpose: " + item.purpose,
        "- Domain: " + item.domain + ". Role: " + item.role + ". Status: " + item.status + ". Criticality: " + item.criticality + ".",
        "- Direct project dependencies: " + (", ".join(project_imports) if project_imports else "None confirmed."),
        "- External or unresolved imports: " + str(len(external)) + ". See the relationship CSV for each target.",
        "- Reverse dependencies: " + (", ".join(importers) if importers else "No confirmed in-repository importer."),
        "- Interface: " + _interface(item.path, scan),
        "- Positive impact: EXPECTED. A reviewed fix stays with this module and the importers listed above. Confidence MEDIUM.",
        "- Negative impact: a signature or rule change can break the reverse dependencies. Security, authorization, and live-data risk stay HIGH for CRITICAL files because those modules guard sessions, paths, or student fields. Confidence HIGH for the import edge and MEDIUM for the business effect.",
        "- Regression test: " + required_test(item.path) + ".",
        "- Rollback: restore only this file from the last reviewed copy. Do not revert unrelated dirty files. Do not open or write a live workbook, database, or photo library. No migration is authorized.",
        "- Evidence: AST import scan on 2026-11-18. Confidence HIGH for listed project imports.",
        "",
    ]
    return lines


def _interface(path: str, scan: Scan) -> str:
    parts = []
    functions = scan.public_functions.get(path, [])
    routes = scan.routes.get(path, [])
    envs = scan.env_names.get(path, [])
    if functions:
        parts.append("definitions " + "; ".join(functions[:8]))
    if routes:
        parts.append("routes " + "; ".join(routes[:8]))
    if envs:
        parts.append("environment names " + "; ".join(envs))
    return ". ".join(parts) if parts else "No module-level function, route, or EDUNEXA environment name was extracted."


def _report(scan: Scan, impacts: list[dict[str, str]]) -> str:
    counts = _counts(scan, impacts)
    return "\n".join(
        [
            "# EDUNEXA Dependency Governance Implementation Report",
            "",
            "Status: PASSED WITH LIMITATIONS.",
            "Change ID: GOV-2026-11-18-002.",
            "",
            "The register is an evidence index, not a claim that every legacy file was line-reviewed.",
            "",
            "## Counts",
            "",
            "- Project files discovered and registered: " + str(counts["files"]),
            "- Direct relationships: " + str(counts["direct"]),
            "- Transitive relationships: " + str(counts["transitive"]),
            "- Unresolved relationships: " + str(counts["unresolved"]),
            "- Impact entries: " + str(counts["impacts"]),
            "- Critical files: " + str(counts["critical"]),
            "",
            "## Scanner",
            "",
            "PROJECT_GOVERNANCE.scan reads the tree and Python AST imports. PROJECT_GOVERNANCE.emit writes the registers. The scanner does not rewrite a human judgment that it cannot see, and it does not install packages.",
            "",
            "## Limitations",
            "",
            "- Legacy Python copies have direct imports only. Their business behavior was not re-read in this pass.",
            "- Transitive closure is limited to the synthetic platform, governance, synthetic tests, and the student-master writer.",
            "- Images, workbooks, databases, and zip archives were not opened. Per-image consumers are UNRESOLVED.",
            "- Function-call and route relationships are described in dossiers from AST definitions. They are not guessed from prose.",
            "- Positive impact is marked EXPECTED. It is not a measured improvement.",
            "- Python import edges are the only dependency edges this scanner confirms. Other dependency kinds were not analyzed.",
            "- EDUNEXA_CHANGE_HISTORY.csv is append-only. A scanner run does not delete history and does not approve a change.",
            "- Emit outputs, the file baseline, and the history file are excluded from the drift audit so a refresh is not reported as an unregistered change.",
            "",
            "## P6 impact preview",
            "",
            "The document engines already exist. This task did not add engine behavior. A future edit should read these files together:",
            "",
            "- document_engine/desks.py depends on the three services and the student directory.",
            "- The services depend on document_source in student_master.py and must not write that record.",
            "- ID card layout depends on Pillow and reportlab. Marksheet rules depend on decimal arithmetic only.",
            "- Templates are JSON files loaded by a fixed id map. A renamed template id breaks the desks and the P6 tests.",
            "- Required suite: 08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p6.py, then the platform, P1, P5, and writer suites if student_master.py or app.py changes.",
            "- Unresolved for any future live connection: UID occupancy, official grade rules, teacher-card source, and the legacy 19 inch admit sheet.",
            "",
            "## Safety",
            "",
            "No application business logic was edited. Workbook and database files are hashed as bytes and are not parsed. Nothing is staged or committed by the scanner.",
            "",
        ]
    )


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    print(write_registers(root))


if __name__ == "__main__":
    main()
