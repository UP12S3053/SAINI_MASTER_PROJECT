# Protected components

Do not redesign these. Do not import the Flask app to inspect them. Import creates the output directory and can create a trial marker when the marker file is absent.

## Visual baseline

| Asset | Location in the tracked wizard copy | Rule |
|---|---|---|
| Dashboard | `saini_home.html` | Logo, banner, navy/white/gold cards, card order, and routes stay |
| School Master | `school_master.html` | Layout and fields stay |
| School login | Markup inside the wizard app and `school_portal.py` | No new login page |
| Logos and banners | `saini-logo.png`, `saini-building.jpg`, and the school-master and paper image files beside the wizard | Do not replace |

`saini_home_desk.py` only rewrites image and card URLs onto routes that already exist. That wiring stays.

## Behavior that stays until a later approved batch

- Subject Wizard drafts remain inactive until a separate activation change.
- `order_desk.py` still refuses a folder whose name is not `DEVELOPMENT_SUBJECT_WIZARD`.
- `production_queue.py` writes `PAPER_PRINT.xlsx` under `production_jobs` and does not replace the master `PAPER.xlsx`.
- ID Card modes A, C, and E stay inside `MAIN_ASSISTANT.py`, launched from `/saini/idcard`.
- Assistant Mode R, Mode E, and Mode M are not the R24.9 design and are not the Student Data Completion Portal.
- R23.5 enrollment launcher, `Open_Enrollment.bat`, and the enrollment GUI stay unauthorized.
- R24.9 decisions MR-01–MR-07 and ME-01–ME-04 stay pending. Do not mark them approved.
- R24.5 adapters stay removed.
- The EDUNEXA parent trial clock file is protected runtime state. This baseline does not record its timestamp value and does not change the file.

## Data that is not a second live copy

Do not create another writable student store. Do not commit `paper_bank.db`, `PAPER.xlsx`, `CODES.xlsx`, `student_data.xlsx`, or `saini.db`. Those files are outside this manifest on purpose.
