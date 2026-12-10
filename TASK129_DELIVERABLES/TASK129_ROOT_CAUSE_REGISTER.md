---
cursor:
  subagentId: "bc-7063dc69-290b-5384-b60c-1c0f61125fa3"
---

# TASK129 — Root Cause Register

**Recorded (Asia/Calcutta):** 2026-12-10 22:57:23 IST  
**Executor:** `bc-7063dc69-290b-5384-b60c-1c0f61125fa3`

| ID | Symptom | Root cause | Fix (isolate only) | Class |
|----|---------|------------|--------------------|-------|
| SM-01 | Lock recovery accepted request_id alone | `recover_workbook_lock` lacked owner_token binding | Require matching `owner_token` (HMAC-capable record) | Security correctness |
| SM-02 | Workbooks with calcChain accepted then silently altered | calcChain treated as allowed; openpyxl drops it | Reject `unsupported_calc_chain` pre-write | Data integrity |
| SM-03 | ExtensionList / sparkline packages accepted | Package allow-list incomplete | Reject unsupported extension / sparkline parts | Data integrity |
| SM-04 | Unsupported content types accepted | No content-type allow-list enforcement | Reject `unsupported_content_type` | Data integrity |
| SM-05 | Workbook props openpyxl drops accepted | Incomplete workbook XML property allow-list | Reject unsupported workbook properties | Data integrity |
| SM-06 | localSheetId defined names accepted then dropped | Defined-name support incomplete vs openpyxl | Reject names openpyxl cannot preserve | Data integrity |
| PL-01 | Platform tests: `ModuleNotFoundError: edunexa_csv` | `csv_service` hard-coded `RUNTIME/CSV_SYNC` only | Prefer `DEVELOPING/CSV_SYNC` vendor path | Dependency wiring |
| PL-02 | Vendored CSV `pid_alive` called `ctypes.windll.kernel32` | Native process query in offline path | Fail-closed: positive pid treated alive; no WinDLL | Policy / offline safety |
| GV-01 | Dependency register inventory mismatch in isolate | Registers mirrored dirty tree; evidence dirs scanned | Regen registers; exclude `_TASK129_*` dirs | Inventory hygiene |

## Not root-caused as closable here

R1–R9 residuals remain **OPEN** (B4 / AUTH gaps). Python fixes ≠ OS enforcement.

## Status

`TASK129_SOURCE_REPAIR_COMPLETE — R1_R9_OPEN — NO_RUNTIME`
