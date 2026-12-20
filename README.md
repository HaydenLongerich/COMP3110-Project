# COMP3110-Project

A language-independent line-tracking tool, based on **LHDiff**. Given two
versions of a file, it reports which lines in the old file map to which lines
in the new file. Plain Python 3, nothing to install.

Group: Andrew (Drew) Van Kesteren, Hayden Longerich, Adam Harb, Ayushmaan Roy (110168184), Ayeen Ahmed

## What the project asks for
1. **Task 1, line tracking:** given an old and a new version of a file, show
   which line of the new file each old line matches (one-based line numbers,
   -1 if it has no match). See [Task 1](#task-1---line-tracking).
2. **Task 2, new dataset:** at least 5 file pairs and 50 ground-truth
   mappings, stored as XML in a folder named `dataset`. Ours has 31 pairs and
   501 mappings. See [Task 2](#task-2---new-dataset).
3. **Task 3, evaluation:** total, correct, incorrect and accuracy on the
   provided dataset and on ours. See [Task 3](#task-3---evaluation).
4. **Bonus:** use the tool to find bug-introducing changes from bug-fixing
   changes. See [Bonus](#bonus---bug-introducing-changes).

## Repository Structure
```
COMP3110-Project/
├── src/
│   ├── lhdiff/main.py           # Task 1: the line tracking tool
│   └── bug_tracking/szz.py      # Bonus: bug-introducing changes (uses lhdiff)
├── tests/
│   ├── test_lhdiff.py           # behaviour tests for the tool
│   ├── test_lhdiff_cli.py       # command line output
│   ├── test_main.py             # more tool tests (slide examples, edge cases)
│   ├── test_evaluate.py         # scoring and both dataset layouts
│   ├── test_szz.py              # bonus task (builds small git repos)
│   └── examples/                # old.txt / new.txt sample
├── data/old_dataset/eclipseTest/  # dataset provided by the instructor
├── dataset/                     # Task 2: our new dataset (31 pairs)
│   ├── old_versions/NAME.ext    # a file before a change
│   ├── new_versions/NAME.ext    # the same file after it
│   ├── ground_truth/NAME.xml    # the expected line mappings
│   ├── truth_notes.txt          # hand-written answers + notes (source of most XML)
│   └── SOURCES.txt              # where every file pair came from
├── results/
│   ├── summary.txt              # Task 3: Total / Correct / Incorrect / Accuracy
│   ├── old_dataset/             # results.csv + summary.txt, provided dataset
│   ├── new_dataset/             # results.csv + summary.txt, our dataset
│   ├── bug_tracking/            # Bonus: runs on cJSON and requests
│   └── experiments/             # ablation, tokenizing, held-out, kinds of lines
├── scripts/
│   ├── evaluate.py              # Task 3: scores the tool on a dataset
│   ├── build_xml.py             # turns truth_notes.txt into the XML files
│   └── experiments.py           # extra experiments for Task 3
└── docs/
```

Run everything from the repo folder:

```
python src/lhdiff/main.py tests/examples/old.txt tests/examples/new.txt
python scripts/evaluate.py
python -m unittest discover -s tests
```

## Task 1 - line tracking

```
python src/lhdiff/main.py old_file new_file
```

For every line of the old file it prints the matching line of the new file,
with one-based line numbers, or -1 when the line has no match in the new file:

```
Old file line    New file line
1 1
2 3
3 -1
4 5
5 6
```

When one old line was split over several new lines, all of them are listed,
first one first, e.g. `40 20,21,22`. From Python,
`track_lines(old_path, new_path)` in `src/lhdiff/main.py` returns the same
mapping as a list of `(old line, new line, other lines of a split)`.

Any text file works (Java, Python, C, plain text...). Files are read as UTF-8
with bad bytes replaced, and Windows line endings are fine.

### How it works

The first five steps are the ones from the slides:

1. **Preprocess** - lowercase every line and squash runs of whitespace.
2. **Diff** - lines the diff finds unchanged are mapped right away. The
   deleted old lines become the *left list* and the added new lines become
   the *right list*.
3. **Candidates** - each line gets a 64-bit simhash of its content and one of
   its context (4 non-blank lines above and 4 below). For each left line we
   keep the k = 15 right lines with the smallest `0.6 * content + 0.4 * context`
   hamming distance.
4. **Resolve conflicts** - for each left line and its candidates we work out
   the real score `0.6 * Levenshtein similarity + 0.4 * cosine similarity of the
   context`. Pairs at or above 0.45 are mapped, best score first, so every new
   line is used only once. The text itself also has to be at least a little
   alike (0.2 Levenshtein similarity): in a small file every line has nearly
   the same context, and context alone must not be enough to match. And a
   *weak* line, one with two letters or digits or fewer such as `}` or `);`,
   may only match inside the gap between its mapped neighbours, because it
   looks the same everywhere.
5. **Line splits** - an old line split over several new lines is found by
   joining the new lines one at a time while the similarity keeps going up
   (and has to end at 0.75 or more). We do the same the other way round for
   **merges** (several old lines -> one new line), because they happen a lot
   in real code (e.g. DoubleCache in the eclipse data packs 6 lines into 1).
   A line that was split *and* edited (one import of three names becoming
   three imports with new paths) no longer looks like the joined pieces, so
   we also accept neighbouring pieces that are made of the old line's words
   (names and numbers) when together they hold at least 90% of them.

Then one step of our own:

6. **Gap filling** - an old line that is still unmapped but sits between two
   mapped lines may match an unmapped new line in that same small gap
   (10 lines or less) with a lower score (0.35), as long as the text itself
   is at least a little alike (0.2 Levenshtein similarity, so a line can't be
   matched to a comment just because the lines around it agree). If a line
   is stuck between two lines we already matched, it was most likely just
   edited heavily. This only adds matches and never changes the ones from
   steps 2-5.

### How the tool got here

Adam wrote the first version, and Adam and Drew then improved it on `main`
(split and merge detection, ignoring spacing around symbols, keeping short
lines near their neighbours, mapping blank lines). Ayushmaan rewrote the core
for speed and accuracy. The final tool keeps every behaviour the team's tests
check (`tests/test_lhdiff.py` and `tests/test_lhdiff_cli.py` all pass) and
adds the changes below. The very first version took **over 10 minutes** on
the professor's dataset (one file alone took more than 6) and missed every
merged line:

| problem | fix |
|---|---|
| every old line was compared with every new line (simhash + sort), even unchanged ones | only the left/right lists from step 2 are compared, like the slides say |
| simhash looped over 64 bits for every token | all 64 counters kept in one big integer, one addition per token |
| Levenshtein was the normal O(n*m) table in Python | bit-parallel version (Myers/Hyyro), one loop over the characters, after cutting off the common start and end |
| split detection tried every old line with every new line and 4 lengths | done after step 4 as in the slides, only near where the line should be |
| split detection ran before step 4 and grabbed extra lines (`170 -> 168,169`) | runs after step 4, grows both ways only while the similarity goes up |
| no merges (many old -> one new) | added (step 5) |
| `difflib`, `argparse` and `hashlib` took ~40 ms just to import | own copy of difflib's matching, plus a quick check for a common start and end (same mappings as difflib on 51 of the 59 file pairs, one line apart in score), plain `sys.argv`, C blake2b directly |
| only matched lines were printed (`1 - 2`) | every old line is printed, one-based, -1 when it has no match |

Other speed tricks: the pair scores go into a heap with an upper bound first,
and the real edit distance is only worked out when a pair reaches the top
(same answer, far fewer edit distances). Blocks of moved code whose text and
context are the same are matched before step 3. For very big files (more than
2 million pairs) we use simhash bands (LSH) instead of comparing every pair.

### Tests

```
python -m unittest discover -s tests
```

50 tests in all:
- `test_lhdiff.py` (14) and `test_lhdiff_cli.py` (2): reordering, spacing,
  splits, merges, blank lines, braces far from their neighbours, edited lines,
  repeated lines, deletions, a split with edits, and the command line
  output with -1.
- `test_main.py` (18): the examples from the slides (the `foo()` example, the
  `arrangeRR` split from step 5, the else-if split/merge and reordering from
  the editing taxonomy slide), moved blocks, empty files, CRLF files, the
  example from the project description, the fast Levenshtein checked against
  the normal table on 3000 random pairs, and a check that the provided
  dataset score doesn't drop below 90%.
- `test_evaluate.py` (4): the scoring rules and both dataset layouts.
- `test_szz.py` (12): the bonus task, on small git repos built by the test.

## Task 2 - new dataset

The dataset is in [`dataset/`](dataset): **31 file pairs** with **501
ground-truth mappings** (the project asks for at least 5 pairs and 50
mappings). Each pair is `old_versions/NAME.ext` and `new_versions/NAME.ext`,
and its answers are in `ground_truth/NAME.xml`:

```xml
<TEST NAME="Excluder" FILE="Excluder.java">
  <LOCATION ORIG="159" NEW="168" />      <!-- old line 159 is now line 168 -->
  <LOCATION ORIG="160" NEW="-1" />       <!-- old line 160 was deleted -->
  <LOCATION ORIG="285" NEW="255" >       <!-- split line: first part ... -->
    <ALT NEW="257"/>                     <!-- ... other part also accepted -->
  </LOCATION>
</TEST>
```

It has two parts:

1. **26 pairs from real open-source commits (451 mappings)**, 25 different
   files (cJSON.c is in there twice, from two different commits) from 7
   projects in 4 languages: 12 Java (gson, commons-lang, junit4), 8 Python
   (requests, flask), 3 JavaScript (express) and 3 C (cJSON).
   `dataset/SOURCES.txt` lists the project, commit and path of each one.
   We picked commits whose messages say refactor / rename / clean up /
   simplify / extract, so the changes are the hard kinds: extracted and
   inlined methods, renamed variables, moved code, if/else <-> switch,
   nested ifs flattened, parameter lists packed onto fewer lines, and copied
   code that has to be told apart.
2. **5 pairs added by Drew** (NcursesSnake.cpp, Portfolio.html,
   SnakeGame.py, TicTacToe.java, TodoApp.tsx), which add C++, HTML and
   TypeScript, with 10 answers each (50 in all).

13% of the mappings are lines that were really deleted (15% in the
provided dataset), so a tool that says "everything was deleted" would get
13%. The answers were written by hand by reading each diff. For the 26
open-source pairs, `dataset/truth_notes.txt` has every answer with a note on
what changed in each file, it was checked by printing every old line next
to its answer (`python scripts/build_xml.py --show`), and
`python scripts/build_xml.py` writes the XML from it. Rules we followed:

- a line that still does the same job maps to its new place, even if it was
  edited (renamed variables, changed arguments, `if` -> `case`)
- `NEW="-1"` if the line is really gone
- a split line gives the first piece as the answer and the other pieces as
  `<ALT>`; merged lines all point at the one new line
- when there are two fair answers (e.g. a method renamed *and* a deprecated
  wrapper with the old signature added) both are accepted with `<ALT>`
- lines with no clear answer were left out instead of guessed

We wrote the answers before running our tool on these files, so the dataset
was not tuned to the tool.

**Review pass.** After the first draft of the dataset we checked the
answers again:

- a script looked for the usual mistakes: an answer that points at the
  wrong copy of a line that appears more than once, a line marked deleted
  whose exact text still exists, answers that cross each other, and many
  old lines pointing at one new line. Every flag was either one of the
  moves/merges described in the notes, or the other copy belonged to a
  different old line, so none of them were mistakes.
- we re-read every judgment call by hand. Two answers changed: in cJSON.c
  the old `size_t i` was both the offset (now `output_offset`) and a loop
  counter (now a local `i` at line 1418), so both places are accepted now,
  and `size_t j` was dropped because "moved" and "deleted" are both fair.
  In FieldNamingPolicy the old `return` of the upper-cased name now also
  accepts the new fast-path `return` (line 173). These changes happen to
  agree with our tool on one line, which moved its score by about 0.3%.
- the first draft only had 24 *different* files (cJSON.c twice), so we
  added flask's `cli.py` (optional imports moved into the functions that
  use them), which makes 25 different files.

## Task 3 - evaluation

```
python scripts/evaluate.py                     # both datasets + results/summary.txt
python scripts/evaluate.py dataset             # one dataset
python scripts/evaluate.py -v dataset          # also list every wrong line
python scripts/evaluate.py --tool other.py     # score another tool (needs line_mappings)
```

With no arguments it scores the provided dataset and ours, writes
`results.csv` (one row per file pair) and `summary.txt` for each into
`results/old_dataset/` and `results/new_dataset/`, and writes the combined
table below to `results/summary.txt`. Runs with `--tool` never write into
`results/`.

### How it is scored

Each ground-truth mapping is checked against the tool's answer for that old
line. Accuracy (%) = correct mappings / total ground-truth mappings x 100.
A predicted -1 is correct only when the ground truth also says -1. When the
ground truth gives more than one accepted answer (`<ALT>`, e.g. a split
line), any of them counts, and for a line the tool split, its first (lowest)
new line is the one checked. Incorrect mappings come in three kinds, the
same as in the LHDiff paper: mapped to the wrong line, mapped a line that
was really deleted, and *missing*, said -1 when the line is still there.

In the professor's dataset, DoubleCache is marked `CHECKED="FALSE"` (its
authors never checked those answers). We looked at them and they are right
(a 6-line call packed into 1 line), so we count it, and `evaluate.py` marks
it with a `*`.

### Results

| Dataset | Total | Correct | Incorrect | Accuracy |
|---|---|---|---|---|
| Provided dataset (eclipseTest) | 298 | 272 | 26 | 91.28% |
| New dataset (ours) | 501 | 446 | 55 | 89.02% |
| Combined dataset | 799 | 718 | 81 | 89.86% |

The incorrect ones on the provided dataset are 9 mapped to the wrong line,
12 that mapped a deleted line, and 5 missing. On our dataset they are 15,
10 and 30. Per file: 451 mappings from the open-source pairs (399 correct) and
50 from Drew's five pairs (47 correct).

Compared with simpler approaches (time is the mapping time inside Python,
summed over all file pairs, on a normal laptop). Every row is scored on the
same 298 and 501 mappings; the older versions are the `src/lhdiff/main.py`
of commits 17326a1 (first version) and a0c0ca4 (team version), run with
`python scripts/evaluate.py --tool FILE`:

| tool | provided | time | new | time | combined |
|---|---|---|---|---|---|
| plain diff only (step 2) | 30.20% | 0.1 s | 40.12% | 0.03 s | 36.42% |
| first version (Adam's) | 81.21% | 713 s | 76.65% | 219 s | 78.35% |
| team version on `main` before the merge | 88.93% | 18.5 s | 81.84% | 4.8 s | 84.48% |
| **final** | **91.28%** | **0.6 s** | **89.02%** | **0.2 s** | **89.86%** |

For comparison, the LHDiff paper reports 82.8% on the eclipse benchmark
(diff 41.0%, ldiff 72.4%, W_BESTI_LINE 52.6%).

Running the command on a small file takes only about 13 ms more than Python
needs just to start, so almost all of the time is Python starting up. A
2200-line file takes about 0.1 s. We also tried bad cases:
two completely unrelated 2000-line files take about 1 s, and a 13,000-line
file with every block moved around takes about 2.5 s.

**Where it works well and where it fails** (`python scripts/evaluate.py -v`
lists every wrong line). It does well on renamed variables, moved lines,
re-indented code, if/else <-> switch rewrites, split and merged lines
(DoubleCache, RefreshLocal, the parameter lists in sessions.py) and copied
code whose surroundings differ. It still gets these wrong:

- lines that were rewritten so much that neither the text nor the context
  is close (e.g. `} else if (parent instanceof MethodInvocation) {` ->
  `case ASTNode.METHOD_INVOCATION:`)
- copied code where both copies have almost the same context, so it picks
  the wrong copy (TabFolder, FontData)
- a line that was split *and* given new words at the same time. In
  TodoApp the `<h2>` "no tasks" message was split over three lines and its
  class was changed, so the first piece is mostly new words and the line is
  matched to its most similar single piece (102 instead of 101). The import
  in the same file, `import { AddTodo, Todo, Layout } from './components'`
  -> three imports with new paths, is now found, because every piece is
  made of the old line's words
- a few lines that the dataset calls deleted but that look like edits
  (DeltaProcessor has `rootProject = (IJavaProject)...` marked as deleted
  but the same kind of change on `HashSet set = ...` marked as kept), and
  step 6 sometimes matches a really deleted line to something in its gap
  (that cost 3 lines on eclipse but gained 14 on the first 25 pairs of the
  new data)

The settings (0.45, 0.75, 0.35, gap of 10) were picked by trying a grid of
values on both datasets together and taking one that does well on both,
not the best for either one alone. Context of 4 lines and k = 15 are the
values from the slides, and they also came out best. The 0.2 text
similarity needed in steps 4 and 6 was added later, after the bonus task
showed a real case where step 6 matched a line of code to a new comment.
On the two datasets it changes only 3 lines (+2 on eclipse, -1 on the new
data). The weak-line rule (two letters or digits or fewer) came from the
team's test for braces far from their neighbours; it gains one line on the
provided dataset and loses none (allowing 3 or more letters started to
cost lines on ours).

### Extra experiments

`python scripts/experiments.py` (about 4 minutes, mostly the held-out
check) writes four files to `results/experiments/`:

| File | What it checks | Result |
|---|---|---|
| `ablation.txt` | one step turned off at a time | context matters most (89.86% -> 82.73% combined without it); split/merge -2.8, gap filling -1.3, step 2 -1.5; the simhash shortlist costs almost nothing (+0.13 without it) |
| `tokenize.txt` | tokenizing lines first, as asked on the LHDiff slides | worse: 86.86% tokenized, 86.11% with identifiers split too, vs 89.86% |
| `heldout.txt` | settings picked on one dataset, scored on the other (135 settings) | tuned on provided only: 87.23% on ours (vs 89.02%); tuned on ours only: 90.27% on provided (vs 91.28%) |
| `kinds.txt` | accuracy for each kind of ground-truth line | same text 98%, edited 93% / 85%, deleted 73% / 84%, split 100% (2 lines) / 83% (provided / ours) |

So our settings are about 1-2 points better than they would be on data we
had never seen, and deleted lines (on the provided data) and edited lines
(on ours) are where most errors are.

## Bonus - bug-introducing changes

```
python src/bug_tracking/szz.py REPO                     # every bug-fix commit on HEAD
python src/bug_tracking/szz.py REPO --limit 20 --blame  # 20 newest fixes, compared with git blame
python src/bug_tracking/szz.py REPO --commit abc123     # one commit
python src/bug_tracking/szz.py REPO --csv lines.csv     # also save every buggy line
python src/bug_tracking/szz.py --classify "Fix login error (#123)"
```

`src/bug_tracking/szz.py` is the SZZ method (Sliwerski, Zimmermann and Zeller 2005), but it
uses our line tracker from Task 1 to follow lines back through history instead of
`git blame`:

1. **Find bug-fix commits** from the commit message: the words fix / fixes /
   fixed / bug / bugfix / hotfix / defect / fault / regression / crash
   (as whole words, so "prefix", "fixture" and "debug" don't count). An issue
   number on its own isn't enough, because on GitHub every merged pull
   request has one. `docs:` and `style:` commits are skipped. With the
   slide's examples, "Fix login error (#123)" and "Fix typo in user
   documentation closes #234" are fix commits, and the other two aren't. The
   typo fix only changes documentation, so step 2 finds nothing in it.
2. **Find the buggy lines**: our tool maps the file before the fix onto the
   file after it. Old lines that were deleted or changed are the buggy lines
   (a line that was only split up or re-indented doesn't count). Blank lines,
   lines that are only brackets and comment lines are skipped, as in the
   improved SZZ versions. Documentation files are skipped.
3. **Trace each buggy line back**: from a version of the file, git gives the
   last commit that changed it. We map that commit's parent's version onto
   it with our tool. If the line is still there with the same text (spaces
   ignored), even if it was **moved** or **split/merged**, we keep going back.
   Otherwise this commit added or changed the line, and it is the
   bug-introducing commit. At a merge the line is followed into the parent
   that already had it, so the answer is the real commit and not the merge.

**Why use our tool instead of git blame?** Blame can't follow a line that
was moved within the file or split over several lines, so it blames the
commit that moved or reformatted the code. `tests/test_szz.py` has small repos for
both cases (blame gets them wrong, we get them right), plus a bug made on a
branch and merged, a renamed file, a bug from the very first commit, and the
docs-only fix (12 tests).

### Results on a real project: cJSON (C, 1113 commits)

Every bug-fix commit in the history (`python src/bug_tracking/szz.py cJSON --blame`,
full output in `results/bug_tracking/cjson_all_fixes.txt` and `.csv`):

| | |
|---|---|
| bug-fix commits found | 207 |
| buggy lines traced | 1370 |
| bug-introducing commits | 154 |
| same answer as `git blame -w` | 1363 of 1370 lines (99.5%) |
| time | about 3 minutes |

Most of the time we give the same answer as blame, which is what should
happen when the code just stayed where it was. We checked all 7 lines where
the answers were different by reading the commits:

| buggy line | git blame says | we say | who's right |
|---|---|---|---|
| `item->type &= ~cJSON_StringIsConst;` | de729a1, *extract add_item_to_object* (moved the line) | cf862d0, wrote the line | **us** |
| `if (compare_strings(first->string, ...` | 7f22948 (moved the line) | 2616db9, changed it to `compare_strings` | **us** |
| `static const char *skip(...)` | 6d50358 (moved the line) | 805b652, cJSON 1.0 (wrote it) | **us** |
| `if (from->type != to->type)` | 8879ed5, *reformatting* (split a one-liner into 5 lines) | 060e656, wrote the condition | **us** |
| `return false;` in print_number | c08f7e1 (adds no `return false;` at all) | 1749de0, added the returns | **us** |
| `return 0;` in cJSON_CreateRaw | 06008b0, added CreateRaw | the same line in CreateString | blame |
| `const UNITY_INT actual,` (test framework) | b7bfe1e, added the function | an identical line elsewhere | blame |

So we were right in 5 of the 7. The other 2 have the same weakness as the
line tracker: a
new function copied from an existing one, where an identical short line
(`return 0;`) is matched with the old copy instead of being called new.

### Second project: requests (Python)

The 100 newest bug-fix commits (`python src/bug_tracking/szz.py requests --limit 100 --blame`,
full output in `results/bug_tracking/requests_100_newest_fixes.txt`):
623 buggy lines, 84 bug-introducing commits, 611 of 623 lines (98.1%) the
same as `git blame`, in about 2.5 minutes. We checked all 12 differences by hand and **our
answer was right in all 12**:

- 6 lines were only re-wrapped by a formatter, by the *Add automatic code
  formatting* commit (Black) or a *pep-8 cleanups* commit. For example
  `warnings.warn("urllib3 ... supported "` was split into two lines. Blame
  gives the formatting commit; we skip it because the joined text didn't
  change, and find the commit that actually wrote the code.
- 2 were a `</li>` moved onto its own line in an HTML template and an
  `import` that was only reordered.
- 4 were lines that were re-indented, moved within a list and then split,
  or that blame matched to the wrong identical line.

So over both projects there were 19 lines where we and blame disagree: we
were right in 17 and blame in 2. Almost all of our wins come from the things
our tool was built for: moved lines and split/merged lines. Every one of the
19 is listed in `results/bug_tracking/blame_disagreements.md`.

**Limits** (the usual SZZ ones, plus ours):
- a fix that only *adds* code (like a missing null check) has no buggy
  lines, so it can't point at anything
- finding fixes from keywords misses fixes with vague messages and catches
  some commits that aren't really bug fixes; real SZZ also checks the issue
  tracker, which we don't have
- we don't check that the bug-introducing commit is older than the bug
  report (no issue dates)
- copied code with identical short lines (above)
- it calls git once or twice per step back in history, so it is much slower
  than the line tracker (about 0.1 s per buggy line on cJSON)
- a random check of 50 lines where we agree with blame
  (`results/bug_tracking/spot_check_50.md`) found the line tracking right
  every time, but only about 10 of the 50 commits look like real
  bug-introducing changes: the rest are a copied test library, `Pipfile.lock`,
  docs, or formatting-only commits. Skipping those files and commits is the
  next thing to add

## Acknowledgements

Existing techniques, data and tools this project builds on:

- **LHDiff**: M. Asaduzzaman, C. K. Roy, K. A. Schneider and M. Di Penta,
  "LHDiff: A Language-Independent Hybrid Approach for Tracking Source Code
  Lines", ICSM 2013. Our steps 1-5, the 0.6/0.4 weights, the 4-line context
  and k = 15 come from this paper and the course slides.
- **Simhash**: M. Charikar, "Similarity Estimation Techniques from Rounding
  Algorithms", STOC 2002. Simhash bands for very big files follow G. S. Manku,
  A. Jain and A. Das Sarma, "Detecting Near-Duplicates for Web Crawling",
  WWW 2007.
- **Bit-parallel edit distance**: G. Myers, "A Fast Bit-Vector Algorithm for
  Approximate String Matching Based on Dynamic Programming", JACM 1999, and
  H. Hyyrö's explanation of it for Levenshtein distance (2001).
- **Diff step**: the longest-matching-block method used by Python's
  `difflib.SequenceMatcher` (Ratcliff/Obershelp). We wrote our own copy and
  checked that it gives the same blocks.
- **SZZ**: J. Sliwerski, T. Zimmermann and A. Zeller, "When Do Changes
  Induce Fixes?", MSR 2005, and S. Kim et al., "Automatic Identification of
  Bug-Introducing Changes", ASE 2006 (ignoring blank, comment and
  formatting-only lines). `git blame` is used only as the baseline we
  compare against.
- **Data**: the eclipseTest benchmark provided by the instructor
  (S. P. Reiss, "Tracking Source Locations", ICSE 2008). Our dataset and
  the bonus runs use public open-source projects: google/gson,
  apache/commons-lang, junit-team/junit4, psf/requests, pallets/flask,
  expressjs/express and DaveGamble/cJSON (see `dataset/SOURCES.txt`).
- **Libraries**: only the Python 3 standard library (the BLAKE2b hash from
  `hashlib` is used to hash tokens for simhash). The bonus task also runs
  `git`.
- Team work this builds on (see `git log`): Adam Harb's first version of the
  tool and the sample files in `tests/examples/`; Adam's and Drew
  Van Kesteren's improvements on `main` (split and merge detection, spacing
  around symbols, short lines kept near their neighbours, blank lines) and
  their tests in `tests/test_lhdiff.py`, `tests/test_lhdiff_cli.py` and
  `tests/test_evaluate.py`; Drew's evaluation script, which the final
  `scripts/evaluate.py` is built on; and Drew's five dataset pairs.
  Hayden Longerich set up the repository and its folder layout.
