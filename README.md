# COMP3110 Project - Line Tracker

Give it two versions of a file and it tells you where each old line ended up in the new one (or `-1` if it's gone). It's based on LHDiff and works on any language. Just plain Python 3, nothing to install.

**Group:** Drew Van Kesteren, Hayden Longerich, Adam Harb, Ayushmaan Roy, Ayeen Ahmed

## Run it

Run everything from the repo folder:

```
python src/lhdiff/main.py OLD_FILE NEW_FILE     # the line tracker
python scripts/evaluate.py                      # score it on both datasets
python -m unittest discover -s tests            # run the tests
```

Example output:

```
Old file line    New file line
1 1
2 3
3 -1
```

If a line got split into a few lines you'll see all of them, like `40 20,21,22`.

## How it works

1. Clean up each line (lowercase it, squash the spaces)
2. Diff the files and match the lines that didn't change
3. Use simhash to shortlist the 15 closest new lines for every leftover old line
4. Score those using the text (Levenshtein) and the lines around it (cosine), and take the best matches
5. Catch lines that got split up or merged together
6. Our own extra step: fill in leftover lines stuck in small gaps between lines we already matched

## Dataset

Our dataset is in `dataset/`: 31 file pairs and 501 mappings we checked by hand, in Java, Python, JS, C, C++, HTML and TypeScript. The old files are in `old_versions/`, the new ones in `new_versions/`, and the answers are in `ground_truth/` as XML. `SOURCES.txt` says where each pair came from.

The prof's dataset is in `data/old_dataset/eclipseTest/`.

## Results

| Dataset | Total | Correct | Incorrect | Accuracy |
|---|---|---|---|---|
| Provided | 298 | 272 | 26 | 91.28% |
| Ours | 501 | 446 | 55 | 89.02% |
| Combined | 799 | 718 | 81 | 89.86% |

The full breakdown is in `results/`. Add `-v` to `evaluate.py` to see every line it got wrong.

## Bonus - finding bug-introducing commits

```
python src/bug_tracking/szz.py PATH_TO_A_GIT_REPO --limit 20 --blame
```

It finds bug-fix commits, figures out which lines each fix changed, then uses our line tracker to follow those lines back to the commit that first wrote them. That's basically SZZ, but with our tool instead of `git blame`. Blame gets lost when code is moved or reformatted, and ours doesn't. The full output from running it on cJSON and requests is in `results/bug_tracking/`.

### Where we and git blame disagreed

We ran it with `--blame` and checked every line where our answer was different from `git blame -w` by reading the commits ourselves.

**cJSON** (all 207 bug-fix commits, 1370 buggy lines, 99.5% the same as blame):

| Buggy line | git blame says | We say | Who's right |
|---|---|---|---|
| `item->type &= ~cJSON_StringIsConst;` | de729a1 (just moved the line) | cf862d0, wrote the line | **us** |
| `if (compare_strings(first->string, ...` | 7f22948 (just moved the line) | 2616db9, changed it to `compare_strings` | **us** |
| `static const char *skip(...)` | 6d50358 (just moved the line) | 805b652, wrote it | **us** |
| `if (from->type != to->type)` | 8879ed5 (reformatting, split it into 5 lines) | 060e656, wrote the condition | **us** |
| `return false;` in print_number | c08f7e1 (doesn't add that line at all) | 1749de0, added the returns | **us** |
| `return 0;` in cJSON_CreateRaw | 06008b0, added CreateRaw | the same line in CreateString | blame |
| `const UNITY_INT actual,` (test framework) | b7bfe1e, added the function | an identical line somewhere else | blame |

**requests** (100 newest bug-fix commits, 623 buggy lines, 98.1% the same as blame):

| Buggy line(s) | git blame says | We say | Who's right |
|---|---|---|---|
| `__init__.py` 114-116, the `warnings.warn("urllib3 ...` message | 2a6f290 (Black formatting split the lines) | 2ed84f5, wrote the message | **us** |
| `adapters.py` 511-512, `low_conn.putrequest(` / `request.method,` | 2a6f290 (Black formatting split the call) | 24bcb9e, wrote the call | **us** |
| `adapters.py` 25, `from urllib3.response import HTTPResponse` | 2a6f290 (only reordered imports) | 168109f, added the import | **us** |
| `test_requests.py` 1087, `r = requests.post(` | e2c4da7 (pep-8 cleanup split the line) | 20b10ae, wrote it | **us** |
| `sidebarintro.html` 53, Recommended Packages link | 1a7d140 (moved `</li>` to its own line) | e9c94e0, added the link | **us** |
| `sidebarintro.html` 61, Release History link | c1c3931 (line didn't change there) | 589f2f6, added Release History | **us** |
| `setup.py` 57, `'pytest>=2.8.0'` | b9dfc95 (PEP8 split of the list) | 68fda6b, moved pytest in the list | **us** |
| `test_utils.py` 36, `pytest.mark.skipif('cStringIO is None')(...)` | bbadf47 (joined two lines) | 18b26d2, wrote it | **us** |
| `hacks.html` 100, `<span class="native-cta">...` | 0fc1710 (just re-indented) | 2297d33, added the ad block | **us** |

**Total:** 19 lines where we disagreed, and we were right on 17. Our wins are all moved lines or lines a formatter split or joined. Blame's 2 wins are both a new function copied from an old one, where an identical short line got matched to the old copy. That's the same weakness the line tracker has with copied code.

### Spot check: are the answers we agree on actually right?

Agreeing with blame doesn't prove much on its own, so we picked 50 random lines where we both agreed (25 from each project, `random.seed(3110)`) and looked at each commit ourselves.

**Did it find the right commit for the line?** Yes, 50 out of 50. Every line really was added in the commit we traced it to.

**Was that commit actually where the bug came from?** Mostly no, but that isn't the line tracker's fault:

| What the commit was | cJSON | requests | Total |
|---|---|---|---|
| Looks like a real bug-introducing change | 2 | 8 | 10 |
| Copied test library (`Squashed 'tests/unity/'`) | 20 | 0 | 20 |
| `Pipfile.lock` (version pins) | 0 | 9 | 9 |
| Formatting or renaming commit | 3 | 3 | 6 |
| Docs or HTML templates | 0 | 3 | 3 |
| Unclear | 0 | 2 | 2 |

The bad ones come from the SZZ parts around the tracker. Keyword matching counts stuff like library updates and CI fixes as "bug fixes", and we still trace lock files, docs and copied libraries. The fix would be to skip those files, skip formatting-only commits, and find fixes through linked issues instead of keywords.

## Credits

- **LHDiff** (Asaduzzaman et al., ICSM 2013) and the course slides for steps 1-5
- **Simhash** (Charikar, 2002), plus LSH bands (Manku et al., 2007) for really big files
- **Myers/Hyyrö** bit-parallel edit distance
- The diff step copies how Python's `difflib` finds matching blocks
- **SZZ** (Sliwerski et al., 2005; Kim et al., 2006) for the bonus
- The prof's eclipseTest dataset (Reiss, ICSE 2008), plus open-source code from gson, commons-lang, junit4, requests, flask, express and cJSON
- Only the Python standard library is used. The bonus also needs `git`
