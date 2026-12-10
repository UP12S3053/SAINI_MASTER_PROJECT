# EDUNEXA Dependency Governance Implementation Report

Status: PASSED WITH LIMITATIONS.
Change ID: GOV-2026-11-18-002.

The register is an evidence index, not a claim that every legacy file was line-reviewed.

## Counts

- Project files discovered and registered: 2933
- Direct relationships: 3381
- Transitive relationships: 1534
- Unresolved relationships: 278
- Impact entries: 487
- Critical files: 11

## Scanner

PROJECT_GOVERNANCE.scan reads the tree and Python AST imports. PROJECT_GOVERNANCE.emit writes the registers. The scanner does not rewrite a human judgment that it cannot see, and it does not install packages.

## Limitations

- Legacy Python copies have direct imports only. Their business behavior was not re-read in this pass.
- Transitive closure is limited to the synthetic platform, governance, synthetic tests, and the student-master writer.
- Images, workbooks, databases, and zip archives were not opened. Per-image consumers are UNRESOLVED.
- Function-call and route relationships are described in dossiers from AST definitions. They are not guessed from prose.
- Positive impact is marked EXPECTED. It is not a measured improvement.
- Python import edges are the only dependency edges this scanner confirms. Other dependency kinds were not analyzed.
- EDUNEXA_CHANGE_HISTORY.csv is append-only. A scanner run does not delete history and does not approve a change.
- Emit outputs, the file baseline, and the history file are excluded from the drift audit so a refresh is not reported as an unregistered change.

## P6 impact preview

The document engines already exist. This task did not add engine behavior. A future edit should read these files together:

- document_engine/desks.py depends on the three services and the student directory.
- The services depend on document_source in student_master.py and must not write that record.
- ID card layout depends on Pillow and reportlab. Marksheet rules depend on decimal arithmetic only.
- Templates are JSON files loaded by a fixed id map. A renamed template id breaks the desks and the P6 tests.
- Required suite: 08_TESTING/BASELINE_SYNTHETIC/test_edunexa_batch_p6.py, then the platform, P1, P5, and writer suites if student_master.py or app.py changes.
- Unresolved for any future live connection: UID occupancy, official grade rules, teacher-card source, and the legacy 19 inch admit sheet.

## Safety

No application business logic was edited. Workbook and database files are hashed as bytes and are not parsed. Nothing is staged or committed by the scanner.
