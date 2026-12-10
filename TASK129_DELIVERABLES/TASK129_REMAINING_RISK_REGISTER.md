---
cursor:
  subagentId: "bc-7063dc69-290b-5384-b60c-1c0f61125fa3"
---

# TASK129 — Remaining Risk Register

**Recorded (Asia/Calcutta):** 2026-12-10 22:57:23 IST

## R1–R9 (unchanged — all OPEN)

Carry-forward from TASK125/128. TASK129 did **not** close any residual.

| ID | Status after TASK129 |
|----|----------------------|
| R1 Mode-E WinDLL in frozen candidate | **OPEN** (pin untouched; B4 retain) |
| R2 No OS isolation | **OPEN** |
| R3 ReplayGuard process-local | **OPEN** (D2 BLOCKED) |
| R4 External trust store | **OPEN** |
| R5 Loader Layer 4 | **OPEN** |
| R6 Python ≠ OS / dynamic | **OPEN** |
| R7 Packaging residual | **OPEN** (accepted) |
| R8 Inventory/AST coverage | **OPEN** |
| R9 Dual FINAL identity | **OPEN** (Dual-Identity Preserve) |

## New residual notes from this task (do not close R*)

| Note | Detail |
|------|--------|
| N1 | Isolate vendor of `edunexa_csv` diverges from RUNTIME tree copy until a future authorized sync |
| N2 | Fail-closed `pid_alive` never auto-reclaims CSV locks; stale locks need explicit owner unlock |
| N3 | Dirty `D:\EDUNEXA` still holds uncommitted WIP; not authoritative vs isolate branch |
| N4 | Teacher Trial Safe Utilities UI WIP not merged into isolate |

## Status

`TASK129_SOURCE_REPAIR_COMPLETE — R1_R9_OPEN — NO_RUNTIME`
