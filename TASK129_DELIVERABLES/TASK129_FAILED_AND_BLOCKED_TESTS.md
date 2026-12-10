---
cursor:
  subagentId: "bc-7063dc69-290b-5384-b60c-1c0f61125fa3"
---

# TASK129 — Failed and Blocked Tests

**Recorded (Asia/Calcutta):** 2026-12-10 22:57:23 IST

## Failed after final isolate fixes

**None.** Final offline suites: 210 passed / 0 failed.

## Pre-fix discovery failures (baseline writer vs expanded tests)

Documented in `_TASK129_EVIDENCE/discover_sm_bugs_failures.txt` — 6 FAIL + 3 ERROR (owner_token + package rejection gaps). All cleared after SM fixes.

## Blocked / skipped (prohibited boundaries)

| ID | Item | Reason |
|----|------|--------|
| B1 | Runtime / G1 / G2 / LIVE activation | NOT AUTHORIZED |
| B2 | `audit_candidate.py` execute / digest change | Frozen pin; no native exec |
| B3 | WinDLL / kernel32 process probes | Forbidden; removed from offline CSV path |
| B4 | WDAC / AppContainer / Job apply | AUTH-OS-APPLY NOT |
| B5 | Network / downloads / trust-store | Forbidden |
| B6 | Production deploy / live CSV roots | Forbidden |
| B7 | Teacher Trial secure WIP (Safe Utilities UI) | Feature delta; not a proven offline bugfix in isolate |
| B8 | Full `08_TESTING/CSV_SYNC/test_runtime_paths.py` live-path suite | Runtime/path boundary |

## Status

`TASK129_SOURCE_REPAIR_COMPLETE — R1_R9_OPEN — NO_RUNTIME`
