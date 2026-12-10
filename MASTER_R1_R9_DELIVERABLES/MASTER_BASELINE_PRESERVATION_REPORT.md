---
cursor:
  subagentId: "bc-b92b0599-a349-5a71-a4da-aa55b17faabf"
---

# MASTER R1-R9 — Baseline Preservation Report

**Recorded (Asia/Calcutta):** 2026-12-10 23:07:36 IST  
**Executor:** `bc-b92b0599-a349-5a71-a4da-aa55b17faabf`

## Protected pins (independent re-hash)

| Anchor | Expected | Observed | Size / members | Result |
|--------|----------|----------|----------------|--------|
| Library FINAL (docs/) | `88f727ec80b0fd1852d0fe4acaabeae7fcfa581204e88d0b7f0744c2b80409c5` | `88f727ec80b0fd1852d0fe4acaabeae7fcfa581204e88d0b7f0744c2b80409c5` | 2024275 / 322 | **FROZEN_MATCH** |
| Library FINAL (uploads/) | `88f727ec80b0fd1852d0fe4acaabeae7fcfa581204e88d0b7f0744c2b80409c5` | `88f727ec80b0fd1852d0fe4acaabeae7fcfa581204e88d0b7f0744c2b80409c5` | 2024275 | **FROZEN_MATCH** |
| Library FINAL (media/) | `88f727ec80b0fd1852d0fe4acaabeae7fcfa581204e88d0b7f0744c2b80409c5` | — | — | **MISSING** (not restored; no historical overwrite) |
| D:\ `...FINAL.NONCANONICAL.zip` | `b87007ff14215705693e580758df6f5a01d6f3f09abe77da08753f3c89bd3386` | `b87007ff14215705693e580758df6f5a01d6f3f09abe77da08753f3c89bd3386` | 2025002 / 322 | **PRESERVED_MATCH** |
| Frozen `audit_candidate.py` | `7f5bfa0c997dac431b295b4a5b6bf772d2b4e174388345bbe06605f88ddd7312` | `7f5bfa0c997dac431b295b4a5b6bf772d2b4e174388345bbe06605f88ddd7312` | 32167 | **MATCH** |

## Dual-identity

Digests intentionally differ (`88f727ec...` != `b87007ff...`). Dual-Identity Preserve holds. **No sync.**

## Isolate continuity

Continued from TASK129 isolate after clean/provenance verification. Additional master commits append to the same PR branch only.

## Status

`MASTER_R1_R9_COMPLETION_COMPLETE — R1_R9_OPEN — NO_RUNTIME`
