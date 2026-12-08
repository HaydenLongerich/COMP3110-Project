"""
COMP-3110 Project - tests for src/lhdiff/main.py (Question 1).
Group: Hayden Longerich, Adam Harb, Drew VanKesteren, Ayushmaan Roy (110168184)
The first six tests are Adam's original ones. The rest were added with the
rewrite (the examples from the project slides, merges, moved code, file
reading and the fast edit distance).

Run with:  python -m unittest discover -v -s tests
"""

import io
import os
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src", "lhdiff"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import main  # noqa: E402
from main import line_mappings  # noqa: E402


def as_pairs(old, new):
    """1-based [(old line, (new lines...)), ...] like the program prints."""
    return [(i + 1, tuple(j + 1 for j in js)) for i, js in line_mappings(old, new)]


class TestLineTracking(unittest.TestCase):

    # ---- Adam's original tests -------------------------------------------

    def check_mapping(self, old, new, expected):
        self.assertEqual(as_pairs(old.splitlines(), new.splitlines()), expected)

    def test_reordered_lines(self):
        self.check_mapping(
            "int a = 5;\nint b = 10;",
            "int b = 10;\nint a = 5;",
            [(1, (2,)), (2, (1,))]
        )

    def test_normalization(self):
        self.check_mapping(
            "int a = 5;",
            "INT   A   =   5;",
            [(1, (1,))]
        )

    def test_line_splitting(self):
        self.check_mapping(
            "int a = 5;\nint b = 10;\nint sum = a + b;",
            "int b = 10;\nint a = 5;\nint sum =\na + b;",
            [(1, (2,)), (2, (1,)), (3, (3, 4))]
        )

    def test_modified_line(self):
        self.check_mapping(
            "int sum = a + b;",
            "int total = a + b;",
            [(1, (1,))]
        )

    def test_repeated_lines(self):
        old = ["int a = 5;", "int a = 5;", "int b = 10;"]
        new = ["int a = 5;", "int b = 10;", "int a = 5;"]
        actual = dict(as_pairs(old, new))
        # Both repeated lines must match different copies
        self.assertEqual(set(actual), {1, 2, 3})
        self.assertEqual({actual[1], actual[2]}, {(1,), (3,)})
        self.assertEqual(actual[3], (2,))

    def test_deleted_line(self):
        self.check_mapping(
            "int a = 5;\nint removed = 99;\nint b = 10;",
            "int a = 5;\nint b = 10;",
            [(1, (1,)), (3, (2,))]
        )

    # ---- examples from the project slides ----------------------------------

    def test_slide_example(self):
        # the old/new foo() example: comment and declaration swap places,
        # variables renamed, + changed to *
        old = ["public int foo(int first, int sec){",
               " //calculate total of two numbers",
               "                int tot = 0;",
               "                tot = first + sec;",
               "                return tot;",
               "}"]
        new = ["public int foo(int first, int second){",
               "                int sum = 0;",
               "   //calculate total of two numbers",
               "                sum = first * second;",
               "                return sum;",
               "}"]
        self.assertEqual(as_pairs(old, new),
                         [(1, (1,)), (2, (3,)), (3, (2,)), (4, (4,)), (5, (5,)), (6, (6,))])

    def test_slide_line_split(self):
        # step 5 example: L40 -> {R20, R21, R22}
        old = ["protected Size2D arrangeRR(Range withRange, Range highRange, Graphics2D g2){",
               "  Double w[]=new double[5];",
               "  double h[]= new double[5];"]
        new = ["protected Size2D arrangeRR",
               " (Range withRange, Range",
               " highRange, Graphics2D g2){",
               "  Double w[]=new double[5];",
               "  double h[]= new double[5];"]
        self.assertEqual(as_pairs(old, new), [(1, (1, 2, 3)), (2, (4,)), (3, (5,))])

    def test_slide_else_if_split_and_merge(self):
        joined = ["if (x > 0)", "  a();", "else if (x == 0)", "  b();"]
        split = ["if (x > 0)", "  a();", "else", "  if (x == 0)", "  b();"]
        self.assertEqual(as_pairs(joined, split), [(1, (1,)), (2, (2,)), (3, (3, 4)), (4, (5,))])
        # the other way around is a merge: two old lines -> one new line
        self.assertEqual(as_pairs(split, joined),
                         [(1, (1,)), (2, (2,)), (3, (3,)), (4, (3,)), (5, (4,))])

    # ---- other cases --------------------------------------------------------

    def test_merge_of_many_lines(self):
        # like DoubleCache in the eclipse dataset: one call over 6 lines
        # becomes one line
        old = ["if (size == keys.length) {",
               "    System.arraycopy(",
               "        keys,",
               "        0,",
               "        (keys = new double[size * 2]),",
               "        0,",
               "        size);",
               "}"]
        new = ["if (size == keys.length) {",
               "    System.arraycopy(keys, 0, (keys = new double[size * 2]), 0, size);",
               "}"]
        self.assertEqual(as_pairs(old, new),
                         [(1, (1,))] + [(k, (2,)) for k in range(2, 8)] + [(8, (3,))])

    def test_moved_block(self):
        block = [f"    total += values[{k}] * weight_{k};" for k in range(6)]
        other = [f"    print('line {k}')" for k in range(30)]
        old = ["def f():"] + block + ["def g():"] + other
        new = ["def g():"] + other + ["def f():"] + block
        mapping = dict(as_pairs(old, new))
        for k in range(len(block)):
            self.assertEqual(mapping[2 + k], (33 + k,))

    def test_deleted_block_is_not_mapped(self):
        old = ["a = 1", "b = 2", "x = compute_something(1, 2, 3)", "y = other_thing()", "c = 3"]
        new = ["a = 1", "b = 2", "c = 3"]
        self.assertEqual(as_pairs(old, new), [(1, (1,)), (2, (2,)), (5, (3,))])

    def test_identical_and_empty_files(self):
        lines = ["x = 1", "", "y = 2"]
        self.assertEqual(as_pairs(lines, lines), [(1, (1,)), (2, (2,)), (3, (3,))])
        self.assertEqual(as_pairs([], lines), [])
        self.assertEqual(as_pairs(lines, []), [])

    def test_read_lines_handles_crlf_and_last_newline(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "f.txt")
            with open(path, "wb") as f:
                f.write(b"one\r\ntwo\r\n\r\nfour\xff\r\n")
            self.assertEqual(main.read_lines(path), ["one", "two", "", "four�"])

    def test_command_line_output(self):
        with tempfile.TemporaryDirectory() as folder:
            old_path = os.path.join(folder, "old.txt")
            new_path = os.path.join(folder, "new.txt")
            with open(old_path, "w") as f:
                f.write("int a = 5;\nint b = 10;\nint sum = a + b;\n")
            with open(new_path, "w") as f:
                f.write("int b = 10;\nint a = 5;\nint sum =\na + b;\n")
            out = io.StringIO()
            with redirect_stdout(out):
                code = main.main(["main.py", old_path, new_path])
            self.assertEqual(code, 0)
            self.assertEqual(out.getvalue().splitlines(), [
                "Old file line    New file line",
                "1 2",
                "2 1",
                "3 3,4",
            ])

    def test_every_old_line_is_listed_with_minus_one_for_deleted(self):
        # built like the example in the project description:
        # 1 -> 1, 2 -> 3, 3 -> -1 (deleted), 4 -> 5, 5 -> 6
        old = ["total = 0", "for x in items:", "    log(x)", "    total += x", "return total"]
        new = ["total = 0", "items.sort()", "for x in items:", "print('sorted')",
               "    total += x", "return total"]
        with tempfile.TemporaryDirectory() as folder:
            old_path = os.path.join(folder, "old.txt")
            new_path = os.path.join(folder, "new.txt")
            with open(old_path, "w") as f:
                f.write("\n".join(old) + "\n")
            with open(new_path, "w") as f:
                f.write("\n".join(new) + "\n")
            rows = main.track_lines(old_path, new_path)
        self.assertEqual([(o, n) for o, n, _ in rows], [(1, 1), (2, 3), (3, -1), (4, 5), (5, 6)])

    def test_levenshtein_matches_normal_table(self):
        def table(a, b):
            prev = list(range(len(b) + 1))
            for i, ca in enumerate(a, 1):
                cur = [i]
                for j, cb in enumerate(b, 1):
                    cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (ca != cb)))
                prev = cur
            return prev[-1]

        rng = random.Random(3110)
        for _ in range(3000):
            a = "".join(rng.choice("ab(){};x =") for _ in range(rng.randint(0, 80)))
            b = "".join(rng.choice("ab(){};x =") for _ in range(rng.randint(0, 80)))
            if rng.random() < 0.3:
                b = a[:rng.randint(0, len(a))] + b[:5]
            self.assertEqual(main.levenshtein(a, b), table(a, b))

    def test_professor_dataset_still_scores_well(self):
        # guard against changes that quietly make the tool worse
        folder = os.path.join(ROOT, "data", "old_dataset", "eclipseTest")
        if not os.path.isdir(folder):
            self.skipTest("data/old_dataset/eclipseTest not found")
        try:
            import evaluate
        except ImportError:
            self.skipTest("scripts/evaluate.py not found")
        if not hasattr(evaluate, "run"):
            self.skipTest("this version of scripts/evaluate.py has no run()")
        from pathlib import Path
        with tempfile.TemporaryDirectory() as out, redirect_stdout(io.StringIO()):
            totals = evaluate.run(Path(folder), Path(out))
        self.assertGreaterEqual(totals["correct"] / sum(totals.values()), 0.90)


if __name__ == "__main__":
    unittest.main()
