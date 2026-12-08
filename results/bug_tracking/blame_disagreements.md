# Where our SZZ and `git blame` disagree (checked by hand)

`src/bug_tracking/szz.py --blame` traces every buggy line with our line
tracker and also asks `git blame -w`. These are all the lines where the two
answers were different, checked by reading the commits.

## cJSON (all 207 bug-fix commits, 1370 buggy lines, 99.5% the same)

| buggy line | git blame says | we say | who's right |
|---|---|---|---|
| `item->type &= ~cJSON_StringIsConst;` | de729a1, *extract add_item_to_object* (moved the line) | cf862d0, wrote the line | **us** |
| `if (compare_strings(first->string, ...` | 7f22948 (moved the line) | 2616db9, changed it to `compare_strings` | **us** |
| `static const char *skip(...)` | 6d50358 (moved the line) | 805b652, cJSON 1.0 (wrote it) | **us** |
| `if (from->type != to->type)` | 8879ed5, *reformatting* (split a one-liner into 5 lines) | 060e656, wrote the condition | **us** |
| `return false;` in print_number | c08f7e1 (adds no `return false;` at all) | 1749de0, added the returns | **us** |
| `return 0;` in cJSON_CreateRaw | 06008b0, added CreateRaw | the same line in CreateString | blame |
| `const UNITY_INT actual,` (test framework) | b7bfe1e, added the function | an identical line elsewhere | blame |

## requests (100 newest bug-fix commits, 623 buggy lines, 98.1% the same)

| buggy line(s) | git blame says | we say | who's right |
|---|---|---|---|
| `__init__.py` 114-116, the `warnings.warn("urllib3 ...` message | 2a6f290, Black formatting (split the lines) | 2ed84f5, wrote the charset_normalizer message | **us** |
| `adapters.py` 511-512, `low_conn.putrequest(` / `request.method,` | 2a6f290, Black formatting (split the call) | 24bcb9e, wrote the call | **us** |
| `adapters.py` 25, `from urllib3.response import HTTPResponse` | 2a6f290 (only reordered imports) | 168109f, added the import | **us** |
| `test_requests.py` 1087, `r = requests.post(` | e2c4da7, *pep-8 cleanups* (split the line) | 20b10ae, wrote it | **us** |
| `sidebarintro.html` 53, Recommended Packages link | 1a7d140, *cleanups* (moved `</li>` to its own line) | e9c94e0, added the link | **us** |
| `sidebarintro.html` 61, Release History link | c1c3931 (line unchanged there) | 589f2f6, *Add Release History to the sidebar* | **us** |
| `setup.py` 57, `'pytest>=2.8.0'` | b9dfc95, PEP8 split of the list | 68fda6b, moved pytest to the end of the list | **us** |
| `test_utils.py` 36, `pytest.mark.skipif('cStringIO is None')(...)` | bbadf47 (joined two lines) | 18b26d2, wrote it | **us** |
| `hacks.html` 100, `<span class="native-cta">...` | 0fc1710, *Fix CSS error* (re-indented) | 2297d33, added the native ad block | **us** |

## Total

19 lines where the answers differ: we were right in 17 and blame in 2.
Our wins are moved lines and lines that a formatter split or joined. Both
of blame's wins are a new function copied from an existing one, where an
identical short line is matched with the old copy (the same weakness the
line tracker has with copied code in Question 1).
