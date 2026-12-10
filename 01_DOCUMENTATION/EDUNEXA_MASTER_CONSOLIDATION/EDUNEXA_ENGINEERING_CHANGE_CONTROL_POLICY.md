# EDUNEXA Engineering Change Control Policy

Change ID: GOV-2026-11-10-001.
Status: active for every future EDUNEXA batch.

This policy is the permanent gate in front of the file dependency register. A file is not locally isolated just because the edit looks small.

## Required sequence

1. Identify the target file.
2. Read its dependency register entry.
3. Inspect direct dependencies.
4. Inspect reverse dependencies.
5. Identify transitive impact on critical workflows.
6. Review positive and negative impact.
7. Identify required regression tests.
8. Capture pre-change status.
9. Make the smallest justified change.
10. Run required tests.
11. Run relevant downstream regression tests.
12. Compare actual impact against predicted impact.
13. Update the dependency register.
14. Update change history.
15. Record any newly discovered dependency.
16. Record unresolved impact.
17. Report whether the change is safe, limited, or blocked.

## Mandatory register rule

- A new file is entered in the register in the same change.
- A modified file gets a change ID and a description of the change.
- A deleted or renamed file keeps its history. The old path remains with status RETIRED or RENAMED and points at the successor.
- A dependency change updates EDUNEXA_FILE_DEPENDENCY_RELATIONSHIPS.csv.
- Tests that were run are recorded with their pass, fail, and skip counts.
- A file that changed on disk and is missing from the register is an UNREGISTERED CHANGE.
- A change is not marked COMPLETE or APPROVED while the register is stale.

## अनिवार्य नियम

- कोई भी नई फ़ाइल बने — Register में दर्ज हो।
- किसी भी फ़ाइल में बदलाव हो — Change ID और पूरा बदलाव दर्ज हो।
- फ़ाइल Delete या Rename हो — उसका इतिहास सुरक्षित रहे।
- Dependencies बदलें — Relationship Register अपडेट हो।
- Tests चलें — परिणाम दर्ज हों।
- कोई बदलाव Register से छूट जाए — Audit उसे UNREGISTERED CHANGE दिखाए।
- Register अपडेट न हो — बदलाव को COMPLETE/APPROVED दर्ज न किया जाए।

## Rollback

Restore only the files named in the change. Do not reset or clean the repository. Do not discard unrelated work. Live workbooks, databases, photo libraries, and secret values stay untouched. If a migration would be required, stop and mark the change blocked.

## Append-only history file

`EDUNEXA_CHANGE_HISTORY.csv` is append-only. `register_change` adds one row and refuses a repeated change id. It never rewrites an older row. A truncated history file fails closed: new rows are refused until the file is repaired. Registration status `REGISTERED` means the row was stored. It does not mean the change is approved. The audit statuses are `REGISTERED_CHANGE`, `UNREGISTERED_CHANGE`, `NEW_FILE`, `MODIFIED_FILE` reported as an unregistered hash change, `DELETED_FILE`, `RENAMED_CANDIDATE`, `DEPENDENCY_CHANGE`, and `UNKNOWN_CHANGE`.

No filesystem scanner can stop every edit made outside the process. The audit only reports drift from the last baseline.

## How to refresh the scan

From the repository root, with bytecode writing disabled:

`python -m PROJECT_GOVERNANCE.emit`

The command rewrites the index, the relationship CSV, the impact CSV, the master register, and the governance report from the current tree. Review the diff before treating the result as approved. The scanner does not invent a purpose for a file it has not been told.

## Change history

- GOV-2026-11-10-001: established the register, the scanner, this policy, and the governance test. Application behavior was not changed.
