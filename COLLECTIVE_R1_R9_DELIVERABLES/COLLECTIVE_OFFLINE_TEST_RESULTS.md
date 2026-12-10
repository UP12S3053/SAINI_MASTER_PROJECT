---
cursor:
  subagentId: "bc-cd868032-84c8-5871-b537-33a67baf6cfb"
---
# Collective — Offline Test Results

**Recorded (Asia/Calcutta):** 2026-12-10 23:14:19 IST  
**Executor:** `bc-cd868032-84c8-5871-b537-33a67baf6cfb`

## Verdict

**214 passed / 0 failed** after inventory repair. Offline green ≠ Security Approval ≠ R1–R9 CLOSED.

## Suites

| Suite | Tests | Result | Log |
|-------|------:|--------|-----|
| `08_TESTING/BASELINE_SYNTHETIC` (incl. master static guards) | 209 | **OK** | `COLLECTIVE_OFFLINE_SUITE_RAW.txt` |
| `R_SERIES_SUBJECT_WIZARD.tests.test_subject_wizard_core` | 5 | **OK** | `COLLECTIVE_SUBJECT_WIZARD_RAW.txt` |

## Honesty note on first re-run

First collective baseline re-run (**before** register repair): **209 ran / 1 FAILED** — `test_inventory_matches_the_tree_and_ids_are_unique` (disk had 20 unregistered `MASTER_R1_R9_DELIVERABLES` paths). That FAIL is retained in evidence history via this note; it was **not** reported as PASS. After regeneration + exclusions, suite re-ran **OK**.

## Blocked / not tested (boundaries)

Runtime/G1/G2/LIVE, Candidate exec, WDAC/AppContainer/Job, network/trust ceremony, production, R3-D2 multi-proc — **NOT AUTHORIZED** / **BLOCKED** / **NOT TESTED**.

## Status

`COLLECTIVE_R1_R9_PROGRAM_COMPLETE — R1–R9 OPEN (R2/R5 BLOCKED AUTH; R3-D2 BLOCKED; R9-G4 MET only) — NO_RUNTIME — NO_MERGE`
