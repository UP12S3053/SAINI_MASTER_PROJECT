# Source inventory

HEAD `6193be86c8658355c760565e51192c56f9da4bdb` on `feature/r-series-integration-foundation`.

The process on port 5001 was not imported and was not started from this tree. The running Subject Wizard is the external folder `D:\SAINI_TEACHER_TRIAL\DEVELOPMENT_SUBJECT_WIZARD`. EDUNEXA holds a tracked copy of that wizard. This inventory does not switch the live process.

## Committed application entry points

| Role | Path | Status at HEAD |
|---|---|---|
| Subject Wizard server, port 5001 when that copy is launched | `02_SOURCE_CODE/DEVELOPING/TEACHER_TRIAL/DEVELOPMENT_SUBJECT_WIZARD/app_phase2_shortlisting_v2_trial_secure_subject_wizard_dev.py` | Tracked. Not the file modified in the worktree |
| Older parent trial app | `02_SOURCE_CODE/DEVELOPING/TEACHER_TRIAL/app_phase2_shortlisting_v2_trial_secure.py` | Tracked blob differs in the worktree. Uncommitted `/safe-utilities` page is not approved |
| Home shell | `saini_home_desk.py` plus `saini_home.html` in the wizard folder | Tracked |
| Paper generator snapshot | `02_SOURCE_CODE/CORE/exam_paper/PAPER.py` | Tracked |
| Live-equivalent assistant snapshot | `02_SOURCE_CODE/CORE/main_assistant/MAIN_ASSISTANT.py` | Tracked. Same bytes as `DEVELOPING/R24_MODE_M/MAIN_ASSISTANT.py` from the prior audit |
| ID card snapshot in CORE | `02_SOURCE_CODE/CORE/id_card/SAINI_ID_CARD.py` | Tracked. This is the older generator, not R22 |
| R23 engine snapshot | `02_SOURCE_CODE/CORE/enrollment_engine/` | Tracked. Not authorized to launch |

## Route map served by the wizard home

`saini_home_desk.py` points existing cards at existing routes. No new card is part of this baseline.

| Card | Route | Module |
|---|---|---|
| School Master | `/school` | `school_master_desk.py`, `school_master.html` |
| Paper Setter | `/paper` | Wizard app. `paper_final_desk.py` also exposes `/paper-design` |
| Subject Enrollment | `/admin/subjects` | `subject_wizard_core.py` |
| Delivery | `/saini-queue` | `school_delivery.py` |
| School Registration | `/admin/schools` | `school_registry.py` |
| School Portal | `/school-login` | `school_portal.py` |
| Paper Rates (SAINI) | `/saini/paper-rates` | `paper_rates.py` |
| Saved documents | `/saini/archive` | `document_archive.py` |
| Complete Paper Order | `/saini/order` | `order_desk.py` |
| ID Cards | `/saini/idcard` | `idcard_desk.py` |

Other existing routes, not extra home cards: `/login`, `/logout`, `/validate`, `/save`, `/get_questions`, `/question_image/<qid>`, `/generate`, `/actual/<code>`, `/download/<filename>`, `/portal`, `/portal/data`, `/portal/records`, `/portal/order`, `/portal/archive`, `/saini/order`, `/school-ui/logo`, `/school-ui/building`, `/saini-home/logo`, `/saini-home/building`.

`paper_setter_desk.py` is on disk and is not attached by the wizard app. Leave it unattached.

## Uncommitted source, not approved

`EDUNEXA_SAFE_UTILITIES/safe_utilities.py` is untracked. The modified parent trial app imports it and will not load if the folder is missing. That coupling is not an approved integration.

`PHASE2_RENDER_STAGING/app.py` and the `app_before_*.py` copies are inside the nested gitlink. They are historical Phase 2 snapshots, not the Paper System home.
