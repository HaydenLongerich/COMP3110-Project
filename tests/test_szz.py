"""
COMP-3110 Project - tests for src/bug_tracking/szz.py (Question 3).
Group: Hayden Longerich, Adam Harb, Drew VanKesteren, Ayushmaan Roy (110168184)

The repo tests build small git repositories where we know which commit
really added the bug, including the two cases where plain `git blame` gets it
wrong: the buggy code was moved later, or the buggy line was split in two.

Run with:  python -m unittest discover -v -s tests
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "bug_tracking"))

import szz  # noqa: E402

HAVE_GIT = shutil.which("git") is not None


class TestClassify(unittest.TestCase):

    def test_slide_examples(self):
        # the four commit messages from the project slides
        self.assertFalse(szz.classify("Refactor authentication logic")[0])
        self.assertTrue(szz.classify("Fix login error (#123)")[0])
        self.assertTrue(szz.classify("Fix typo in user documentation closes #234")[0])
        self.assertFalse(szz.classify("Update README to reflect new installation instructions")[0])

    def test_words_inside_other_words_dont_count(self):
        for message in ("Add prefix option", "Use a fixture", "Better debug output",
                        "Change the default value", "Merge pull request #55",
                        "docs: fix outdated CMake version in README (#990)",
                        "style(parser): fix indentation"):
            self.assertFalse(szz.classify(message)[0], message)
        for message in ("bugfix: null check", "Fixes #12", "fixed crash on empty input",
                        "Hotfix for the parser", "Revert regression in 2.1"):
            self.assertTrue(szz.classify(message)[0], message)

    def test_documentation_files(self):
        self.assertTrue(szz.is_documentation("README.md"))
        self.assertTrue(szz.is_documentation("docs/guide.rst"))
        self.assertTrue(szz.is_documentation("LICENSE"))
        self.assertFalse(szz.is_documentation("src/main.c"))


class TestBuggyLines(unittest.TestCase):

    def test_deleted_and_changed_lines_count(self):
        before = ["int f(int x) {", "    int y = x * 2;", "    log(y);", "    return y;", "}"]
        after = ["int f(int x) {", "    int y = x * 3;", "    return y;", "}"]
        # line 2 changed, line 3 deleted; "}" and unchanged lines don't count
        self.assertEqual(szz.buggy_lines(before, after), [1, 2])

    def test_reformatting_is_not_a_fix(self):
        before = ["total = compute(alpha, beta) + adjust(gamma, delta)", "print(total)"]
        after = ["total = compute(alpha, beta)", "    + adjust(gamma, delta)", "print( total )"]
        self.assertEqual(szz.buggy_lines(before, after), [])

    def test_blank_brace_and_comment_lines_are_ignored(self):
        before = ["{", "", "// old note", "# old note", "*ptr = 0;", "--count;", "#include <a.h>"]
        after = ["{"]
        self.assertEqual(szz.buggy_lines(before, after), [4, 5, 6])


@unittest.skipUnless(HAVE_GIT, "git is not installed")
class TestRepositories(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "core.autocrlf", "false")
        self.commits = {}

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.folder, *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, name, message, files):
        for path, text in files.items():
            full = os.path.join(self.folder, path)
            with open(full, "w", newline="\n") as f:
                f.write(text)
            self.git("add", path)
        self.git("commit", "-q", "-m", message)
        self.commits[name] = self.git("rev-parse", "HEAD")

    def analyse(self, name):
        with szz.Git(self.folder) as repo:
            return szz.analyse_fix(repo, self.commits[name], use_blame=True)

    BIGGEST = ("def biggest(values):\n"
               "    best = values[0]\n"
               "    for v in values[1:]:\n"
               "        if v > best:\n"
               "            best = v\n"
               "    return best\n")
    OTHERS = ("\n\ndef smallest(values):\n"
              "    low = values[0]\n"
              "    for v in values[1:]:\n"
              "        if v < low:\n"
              "            low = v\n"
              "    return low\n"
              "\n\ndef average(values):\n"
              "    total = 0\n"
              "    for v in values:\n"
              "        total += v\n"
              "    return total / len(values)\n")

    def test_bug_in_code_that_was_moved_later(self):
        buggy = self.BIGGEST.replace("values[1:]:", "values[1:-1]:")
        self.commit("add", "Add list helpers", {"calc.py": self.BIGGEST + self.OTHERS})
        self.commit("bug", "Speed up biggest", {"calc.py": buggy + self.OTHERS})
        self.commit("move", "Move biggest to the end",
                    {"calc.py": self.OTHERS.lstrip("\n") + "\n\n" + buggy})
        fixed = self.OTHERS.lstrip("\n") + "\n\n" + self.BIGGEST
        self.commit("fix", "Fix biggest() skipping the last value (#7)", {"calc.py": fixed})

        rows = self.analyse("fix")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["text"], "for v in values[1:-1]:")
        self.assertEqual(rows[0]["introduced_by"], self.commits["bug"])
        # plain git blame stops at the commit that moved the code
        self.assertEqual(rows[0]["blame"], self.commits["move"])

    def test_bug_in_a_line_that_was_split_later(self):
        def program(body):
            return "int scaled(int value, int factor)\n{\n" + body + "    return result;\n}\n"
        one_line = "    int result = scale(value, factor) + offset(value, {});\n"
        two_lines = "    int result = scale(value, factor)\n        + offset(value, {});\n"
        self.commit("add", "Add scaled()", {"calc.c": program(one_line.format(2))})
        self.commit("bug", "Tune the offset", {"calc.c": program(one_line.format(3))})
        self.commit("wrap", "Wrap long lines", {"calc.c": program(two_lines.format(3))})
        self.commit("fix", "Fix wrong offset in scaled()", {"calc.c": program(two_lines.format(2))})

        rows = self.analyse("fix")
        self.assertEqual([r["text"] for r in rows], ["+ offset(value, 3);"])
        self.assertEqual(rows[0]["introduced_by"], self.commits["bug"])
        self.assertEqual(rows[0]["blame"], self.commits["wrap"])

    def test_bug_from_the_first_commit_and_reindenting(self):
        self.commit("first", "Add add()", {"m.js": "function add(a, b) {\n  return a - b;\n}\n"})
        self.commit("indent", "Use 4 spaces", {"m.js": "function add(a, b) {\n    return a - b;\n}\n"})
        self.commit("fix", "Fix add() subtracting", {"m.js": "function add(a, b) {\n    return a + b;\n}\n"})
        rows = self.analyse("fix")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["introduced_by"], self.commits["first"])

    def test_documentation_only_fix_has_no_buggy_lines(self):
        self.commit("add", "Add docs", {"README.md": "Instal it with pip\n", "a.py": "x = 1\n"})
        self.commit("fix", "Fix typo in user documentation closes #234",
                    {"README.md": "Install it with pip\n"})
        self.assertEqual(self.analyse("fix"), [])

    def test_bug_made_on_a_branch_is_not_blamed_on_the_merge(self):
        self.commit("add", "Add clamp", {"clamp.py": "def clamp(x):\n    return max(0, min(x, 10))\n"})
        self.git("checkout", "-q", "-b", "feature")
        self.commit("bug", "Allow bigger values", {"clamp.py": "def clamp(x):\n    return max(0, min(x, 100))\n"})
        self.git("checkout", "-q", "-")
        self.commit("other", "Add notes", {"notes.py": "NOTE = 1\n"})
        self.git("merge", "-q", "--no-ff", "-m", "Merge branch feature", "feature")
        self.commit("fix", "Fix clamp upper limit", {"clamp.py": "def clamp(x):\n    return max(0, min(x, 10))\n"})
        rows = self.analyse("fix")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["introduced_by"], self.commits["bug"])

    def test_renamed_file_is_followed(self):
        self.commit("bug", "Add parser", {"old_name.py": "def parse(s):\n    return s.split(',')[1:]\n"})
        self.git("mv", "old_name.py", "parser.py")
        self.git("commit", "-q", "-m", "Rename module")
        self.commit("fix", "Fix parse() dropping the first field",
                    {"parser.py": "def parse(s):\n    return s.split(',')\n"})
        rows = self.analyse("fix")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["introduced_by"], self.commits["bug"])


if __name__ == "__main__":
    unittest.main()
