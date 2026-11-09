# External dependencies

These paths are still what the tracked wizard and CORE snapshots call. This step did not retarget them. The live process on port 5001 was not changed.

| Dependency | Used by | Notes |
|---|---|---|
| `D:\SAINI_TEACHER_TRIAL\DEVELOPMENT_SUBJECT_WIZARD` | Live wizard process and `CORE\exam_paper\PAPER.py` order-desk hook | Only runnable wizard until a later cutover |
| `D:\SAINI_TEACHER_TRIAL\images` | Wizard question images | Database paths are relative `images\...` resolved against this parent |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\MAIN_ASSISTANT.py` | `idcard_desk.py` | Live assistant |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\student_data.xlsx` | `school_records.py`, assistant, ID card default | Not selected as the sole authority. ME-01 is pending |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\SCHOOL_MASTER.xlsx` | `school_master_desk.py` | School register, not the student workbook |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\school_config_front.xlsx` | ID card config default | |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\EXAM_PAPER_PROJECT\PRINT_MANAGER.py` | `order_desk.py` via `SAINI_PRINT_MANAGER` | Distinct from `PAPER.py` |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\EXAM_PAPER_PROJECT\PAPER.xlsx` | `PAPER.py` | Third workbook lineage, not the wizard `PAPER.xlsx` |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\saini.db` and `saini_db.py` | Assistant when import succeeds | Separate from the workbook. Not an approved merge target |
| `D:\SHRI_JAI_SHRI_RAM\project_panels\ID_CARD_PROJECT\CSV` | Assistant school CSV read | Apps Script export is missing |
| `D:\SHRI_JAI_SHRI_RAM\PHOTOCHAMBER` | Assistant photo path | |
| `C:\Windows\Fonts\BOOKOS.TTF` and `BOOKOSB.TTF` | Paper render | System font, not project data |
| `D:\EDUNEXA\02_SOURCE_CODE\DEVELOPING\EDUNEXA_SAFE_UTILITIES` | Uncommitted parent trial app only | Untracked. Not used by the wizard entry point |

`D:\AGENT_TOOLS\photo_downloader.py` was missing in an earlier read-only pass. This step did not re-check that path.

No Google service was contacted.
