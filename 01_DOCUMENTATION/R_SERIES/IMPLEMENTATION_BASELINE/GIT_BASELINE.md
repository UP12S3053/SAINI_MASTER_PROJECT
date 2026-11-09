# Git baseline

Recorded for the foundation step. This file does not approve uncommitted work.

| Item | Value |
|---|---|
| Branch | `feature/r-series-integration-foundation` |
| HEAD | `6193be86c8658355c760565e51192c56f9da4bdb` |
| HEAD subject | Add R20 and R21 reports to DOCUMENTATION |
| `main` | Same commit. This branch was created from that commit and has no new commits yet |
| `trial/r-series` | `62aec67`, an ancestor of HEAD. Its commits are already in this history |
| Index | Empty. Nothing is staged |

## Working tree that must stay uncommitted

These paths were already dirty before this baseline. They are not approved code.

| Path | Git status | Meaning |
|---|---|---|
| `02_SOURCE_CODE/DEVELOPING/PHASE2_RENDER_STAGING` | Modified gitlink `160000` at `479f70674c0bc76f72dc90d552b62c44279360b1` | Nested repository. No `.gitmodules` entry. Nested HEAD matches the gitlink. Nested tracked diff is empty. One untracked requirements backup remains inside the nested tree |
| `02_SOURCE_CODE/DEVELOPING/TEACHER_TRIAL/.saini_trial_started_utc` | Modified tracked file | Protected runtime clock. Contents are not copied into this baseline |
| `02_SOURCE_CODE/DEVELOPING/TEACHER_TRIAL/app_phase2_shortlisting_v2_trial_secure.py` | Modified tracked file | Older parent trial app. Working tree adds `/safe-utilities`. Not the port 5001 Subject Wizard |
| `01_DOCUMENTATION/PHASE2_AUDIT/` | Untracked | Prior audit notes |
| `01_DOCUMENTATION/R_SERIES_SOURCE_PACKAGES/` | Untracked | `RCTRA.txt` and R23 zip archives. Not extracted by this step |
| `02_SOURCE_CODE/DEVELOPING/EDUNEXA_SAFE_UTILITIES/` | Untracked | Helper module plus a `.bak` |
| `02_SOURCE_CODE/DEVELOPING/PHASE2_TEST_WORKSPACE/` | Untracked | `CORE_BASELINE_HASHES.csv` only. Hash list of source files, not a student extract |
| `02_SOURCE_CODE/DEVELOPING/TEACHER_TRIAL/app_phase2_shortlisting_v2_trial_secure.py.before_safe_utilities_20261109.bak` | Untracked | Byte backup of the committed parent trial app blob `dc98dd021f70895d269b490d9fc4d51a91c1b1c8` |

Three `.pytest_cache` directories are unreadable (`Permission denied`). They were not deleted.

## How to read the hash manifest

`BASELINE_SHA256_MANIFEST.csv` uses the parent repository index.

- `tracked-clean` means the file matches HEAD.
- `modified` means the parent worktree differs from HEAD.
- `untracked` means the parent index does not track that file.

Python files inside `PHASE2_RENDER_STAGING` are `untracked` in the parent index because the parent stores only the gitlink. They are not new loose files. Their nested repository commit is `479f70674c0bc76f72dc90d552b62c44279360b1`.
