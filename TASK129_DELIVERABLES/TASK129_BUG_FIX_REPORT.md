---
cursor:
  subagentId: "bc-7063dc69-290b-5384-b60c-1c0f61125fa3"
---

# TASK129 — Bug Fix Report

**Recorded (Asia/Calcutta):** 2026-12-10 22:57:23 IST  
**Executor:** `bc-7063dc69-290b-5384-b60c-1c0f61125fa3`

## Method

discover (WIP regression vs baseline) → root cause → minimal isolate fix → offline retest → pin re-verify.

## Fixes applied

### A. Student Master writer (9 failing cases → 0)

Baseline writer returned `verified` for packages it cannot preserve and allowed lock recovery without owner token. Isolate writer now:

- requires `owner_token` for `recover_workbook_lock`
- rejects calcChain, sparklines, extension lists, unsupported content types, droppable workbook properties / defined names
- preserves supported features with post-reload comparison

**Offline result:** 52/52 PASS.

### B. Platform CSV adapter

`csv_service._engine` required `02_SOURCE_CODE/RUNTIME/CSV_SYNC`. Isolate prefers `DEVELOPING/CSV_SYNC` and raises `ConfigurationError` if missing — **without activating Runtime**.

### C. CSV safety liveness

Replaced `ctypes.windll.kernel32` OpenProcess/GetExitCodeProcess with fail-closed “positive pid ⇒ alive” so locks are not auto-reclaimed without owner token, and **no WinDLL is invoked**.

### D. Governance scan exclusions

Excluded `_TASK129_EVIDENCE` / `_TASK129_IMPORT` so isolate evidence does not poison file-index equality tests; regenerated consolidation CSVs for isolate.

## Claims NOT made

- OS enforcement from these Python fixes  
- R1–R9 closure  
- Security Approval / AUTH-OS-APPLY / Runtime authorization  

## Status

`TASK129_SOURCE_REPAIR_COMPLETE — R1_R9_OPEN — NO_RUNTIME`
