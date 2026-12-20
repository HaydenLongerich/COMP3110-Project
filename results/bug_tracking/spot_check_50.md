# Spot check: 50 lines where our tool and git blame agree

The bonus results only tell us how often our tool agrees with git blame.
To see whether the agreed answers are right, we took a random sample of 25
agreed lines from each project (`random.seed(3110)`, from
`cjson_all_fixes.csv` and `requests_100_newest_fixes.csv`) and looked at the
commit each line was traced to. The full list is in
`spot_check_50_lines.txt`.

## 1. Was the line traced to the right commit?

For all 50 lines, the traced line is in the lines that commit added
(`git show -U0`), and its text is the same as the buggy line in the fix.
So the line tracking was right 50 of 50 times.

## 2. Is that commit really where the bug came from?

This is a separate question. Most of the sampled answers are not real
bug-introducing changes, even though the tracking was right:

| What the answer was | cJSON | requests | Total |
|---|---|---|---|
| Plausible bug-introducing change | 2 | 8 | 10 |
| Vendored test library (`Squashed 'tests/unity/'`) | 20 | 0 | 20 |
| `Pipfile.lock` (version pins and hashes) | 0 | 9 | 9 |
| Formatting, renaming or `0 -> NULL` commit | 3 | 3 | 6 |
| Docs or HTML templates | 0 | 3 | 3 |
| Unclear (an import line touched by both) | 0 | 2 | 2 |
| **Total** | **25** | **25** | **50** |

The problems come from two steps that are not line tracking:

1. **Finding bug-fix commits by keywords.** `Squashed 'tests/unity/'
   changes` (an update of a copied library), "adjust pytest pins to fix
   testing infra" and "Fix CI and build failures" all count as fixes, but
   they don't fix a bug in the project's own code.
2. **Which files count.** Lock files, HTML templates and copied libraries
   are still traced. A copied library looks like all of its lines were
   written in one commit, so that commit gets the blame.

Formatting commits (for example "reformatting: cJSONUtils_GenerateMergePatch"
or "Add automatic code formatting") are blamed because the buggy line's
text was last changed there. Skipping commits that only change spacing
(like `git blame -w`) would trace those lines further back.

## What this means

- The line tracking itself was correct on every line we checked.
- The SZZ answers need better filtering before they can be trusted:
  skip lock files, docs and vendored folders, skip formatting-only
  commits, and find fixes through linked issues instead of keywords.
