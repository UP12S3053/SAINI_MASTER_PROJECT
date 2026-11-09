# R-series implementation register

A file on disk is not an integration. Uncommitted work is not approved code.

UI change means a change to the current Paper System screens. This baseline changes none.

| Version | Source evidence | Existing file | EDUNEXA location | Readiness | Missing | Tests | Data risk | UI | Owner decision |
|---|---|---|---|---|---|---|---|---|---|
| R4, R14 | R17B saved exits | Test bundle only | `DEVELOPING/R_SERIES_SUBJECT_WIZARD/R17B_TEST_BUNDLE` | Historical tests | Original trees | Saved exit 0, not re-run | Low | NO | NO |
| R9, R13 | Dev folders | ID patch history | `SAINI_ID_DEV_000I_R9`, `SAINI_ID_DEV_000I_R13` | Superseded | — | Not re-run | Low | NO | NO |
| R19 | Final report, development only | `SAINI_ID_CARD.py` in the R19 tree | Full tree plus smaller `CORE/r19` | Copied, not live | Live card is the older CORE `id_card` file | Report says pass, production not done | Medium if copied over the live card | NO | YES before any promotion |
| R20 | Analysis reports | No code folder | `01_DOCUMENTATION/R20_R21_REPORTS` | Documented only | Implementation | None | Low | NO | YES |
| R21 | Mapping report, code folder not created | Reports only | Same documentation folder | Documented only | Code | Spec only | Low | NO | YES |
| R22 | Final report, decisions open | R22 `SAINI_ID_CARD.py` | `SAINI_ID_DEV_R22` and `CORE/r22` installer pieces | Not approved to replace live | Column authority | Not an acceptance test | High if headers are merged | NO | YES |
| R23–R23.5 | Packages, README stop, saved 92 OK | `identity_engine.py` and eight siblings | `CORE/enrollment_engine` and `DEVELOPING/R23_ENROLLMENT_ENGINE` | Present, not connected, not authorized | Bridge was never created | Saved log only | High if pointed at live Excel | NO | YES. Launch stays forbidden |
| R24 Mode M folder | Byte match with live assistant in the prior audit | `MAIN_ASSISTANT.py` | `DEVELOPING/R24_MODE_M` | Original assistant, not the patch | Guard, pipeline, photo guard, reconciliation, contract | None on the patch | High if the live assistant is edited from memory | NO | YES. Recover source first |
| R24.1A–R24.4 | `RCTRA.txt`, untracked | Not on disk | Not in EDUNEXA | Missing source | The modules and tests | Historical counts are not current | High | NO | YES |
| R24.5 adapters | RCTRA removal table | Removed on purpose | Absent | Do not restore | Source deleted after the 18-test run | Those tests cannot import | High if restored onto the live path | NO | YES |
| R24.6, R24.7 | Not a specification | — | — | Missing | Documents | — | — | NO | YES |
| R24.8 | Not found | — | — | Missing specification | Original task | — | — | NO | YES |
| R24.9 | RCTRA design section | Design text only | Untracked `RCTRA.txt` | Documented. Not authorized | Implementation | 14 checks listed, not run | High | NO | YES. MR/ME rows stay pending |
| R24.10 | Not found | — | — | Missing specification | Apps Script export | — | High if stores are merged | NO | YES |
| Safe utilities | Untracked module | `safe_utilities.py` | `DEVELOPING/EDUNEXA_SAFE_UTILITIES` | Not approved | Decision on the new page | Not run | Low if it stays unwired from the wizard | The uncommitted parent app adds a page. Wizard UI unchanged | YES |
| Subject Wizard | Tracked wizard tree | Wizard app and desks | `TEACHER_TRIAL/DEVELOPMENT_SUBJECT_WIZARD` | Snapshot. Live process is still outside EDUNEXA | Single-writer cutover | Not run here | High if both copies are started | NO | YES before cutover |
| Paper Setter `/paper` | Tracked wizard | Wizard app. `paper_setter_desk.py` unattached | Same wizard folder | Current route stays | — | Not run | Medium | NO | NO for this baseline |
| School Master, Portal, Records, Orders, Rates, Archive | Tracked desks | Listed in `SOURCE_INVENTORY.md` | Same wizard folder | Current behavior | — | Not run | Medium where they write Excel or `paper_bank.db` | NO | NO for this baseline |
| Assistant A/C/E | Tracked `MAIN_ASSISTANT.py` | CORE and R24 folder | Snapshots | Live file is outside EDUNEXA | — | Not run | High | NO | NO for a redesign. YES before behavior edits |
| Completion portal E/M/C | Master directive only | Not found | Absent | Missing application | Screens and spec | None | High | Would be new UI. Not authorized | YES |
| Student authority | Workbook, `saini.db`, Sheet, CSV | Outside this manifest | Not copied | Not chosen | R24.10 and ME-01/ME-03 | Not run | High | NO | YES |
