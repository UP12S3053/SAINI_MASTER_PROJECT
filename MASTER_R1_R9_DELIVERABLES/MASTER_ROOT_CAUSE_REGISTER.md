---
cursor:
  subagentId: "bc-b92b0599-a349-5a71-a4da-aa55b17faabf"
---

# MASTER — Root Cause Register

**Recorded (Asia/Calcutta):** 2026-12-10 23:07:36 IST  
**Executor:** `bc-b92b0599-a349-5a71-a4da-aa55b17faabf`

## Carry-forward from TASK129 (not overwritten)

SM-01..SM-06, PL-01, PL-02, GV-01 — see TASK129 root-cause register.

## New this master pass

| ID | Symptom | Root cause | Fix (isolate only) | Class |
|----|---------|------------|--------------------|-------|
| SU-01 | `safe_utilities._windows_reparse_attribute` called `ctypes.WinDLL("kernel32")` | Dead helper retained native GetFileAttributesW path | Fail-closed `OSError(reparse_check_indeterminate_no_windll)` without WinDLL | Offline policy hardening |
| GV-02 | New static guard + evidence dir would poison inventory equality | Registers lagged isolate tree / exclusion gap | Exclude `_MASTER_R1_R9_EVIDENCE`; regen consolidation CSVs | Inventory hygiene |

## Explicitly not remodeled

| ID | Item | Why |
|----|------|-----|
| SM-W1 | Student Master `ctypes.WinDLL("kernel32")` file-lock stack | Active lock semantics; removal needs alternate lock design AUTH; **!= Mode-E**; residual **OPEN** |
| HIST-* | Historical R-series / enrollment WinDLL copies | Historical overwrite forbidden |

## R1-R9

Remain **OPEN**. Python fixes != OS enforcement.

## Status

`MASTER_R1_R9_COMPLETION_COMPLETE — R1_R9_OPEN — NO_RUNTIME`
