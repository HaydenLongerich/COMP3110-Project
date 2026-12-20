
import unittest
from src.lhdiff.main import line_mappings


class TestLineTracking(unittest.TestCase):

    def check_mapping(self, old, new, expected):
        result = line_mappings(
            old.splitlines(),
            new.splitlines()
        )

        actual = [
            (i + 1, tuple(j + 1 for j in js))
            for i, js in result
        ]

        self.assertEqual(actual, expected)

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

    def test_spacing_around_symbols_is_ignored(self):
        self.check_mapping(
            "start= stop+1;",
            "start = stop + 1;",
            [(1, (1,))]
        )

    def test_blank_lines_between_unchanged_code_are_mapped(self):
        self.check_mapping(
            "int a = 5;\n\nint b = 10;",
            "int a = 5;\n\nint b = 10;",
            [(1, (1,)), (2, (2,)), (3, (3,))]
        )

    def test_brace_is_not_matched_far_from_its_neighbours(self):
        # The old "}" was deleted; the only other "}" left is in
        # an unrelated spot further down the file
        old = "\n".join([
            "void first() {",
            "    run();",
            "    if (ready) {",
            "        go();",
            "    }",
            "}",
            "int x = 1;",
            "int y = 2;",
            "int z = 3;",
        ])
        new = "\n".join([
            "void first() {",
            "    run();",
            "    go();",
            "}",
            "int x = 1;",
            "int y = 2;",
            "int z = 3;",
            "void second() {",
            "}",
        ])
        result = dict(line_mappings(old.splitlines(), new.splitlines()))

        self.assertNotIn(4, result)  # "    }" (0-based 4) stays unmapped
        self.assertEqual(result[5], (3,))  # closing brace of first()

    def test_line_merging(self):
        self.check_mapping(
            "start();\nint sum =\na + b;\nend();",
            "start();\nint sum = a + b;\nend();",
            [(1, (1,)), (2, (2,)), (3, (2,)), (4, (3,))]
        )

    def test_split_with_edits(self):
        # one import of three names became three imports with new paths,
        # so the joined pieces are too different for edit distance
        self.check_mapping(
            "import { AddTodo, Todo, Layout } from './components'\n\n"
            "function App() {\n  return null\n}",
            "import AddTodo from './components/AddTodo'\n"
            "import Todo from './components/Todo'\n"
            "import Layout from './components/Layout'\n\n"
            "function App() {\n  return null\n}",
            [(1, (1, 2, 3)), (2, (4,)), (3, (5,)), (4, (6,)), (5, (7,))]
        )

    def test_added_line_is_not_taken_as_a_split_piece(self):
        # the edited line keeps all its words, so the added line above it
        # is not joined to it even though its words come from that line
        self.check_mapping(
            "total = add(a, b)\nprint(total)",
            "b = a\ntotal = add(a, b, c)\nprint(total)",
            [(1, (2,)), (2, (3,))]
        )

    def test_long_call_merged_onto_one_line(self):
        old = "\n".join([
            "if (full) {",
            "System.arraycopy(",
            "    keyTable,",
            "    0,",
            "    (keyTable = new double[size * 2]),",
            "    0,",
            "    size);",
            "}",
        ])
        new = "\n".join([
            "if (full) {",
            "System.arraycopy(keyTable, 0, (keyTable = new double[size * 2]), 0, size);",
            "}",
        ])
        self.check_mapping(
            old, new,
            [(1, (1,))] + [(n, (2,)) for n in range(2, 8)] + [(8, (3,))]
        )

    def test_modified_line(self):
        self.check_mapping(
            "int sum = a + b;",
            "int total = a + b;",
            [(1, (1,))]
        )

    def test_edited_line_does_not_absorb_adjacent_brace(self):
        self.check_mapping(
            "before();\nposition.implicitWidening(IntBinding, positionTb);\nafter();",
            "before();\nposition.implicitWidening(IntBinding, positionType);\n}\nafter();",
            [(1, (1,)), (2, (2,)), (3, (4,))]
        )

    def test_repeated_lines(self):
        old = [
            "int a = 5;",
            "int a = 5;",
            "int b = 10;"
        ]

        new = [
            "int a = 5;",
            "int b = 10;",
            "int a = 5;"
        ]

        result = line_mappings(old, new)

        actual = {
            i + 1: tuple(j + 1 for j in js)
            for i, js in result
        }

        # Both repeated lines must match different copies
        self.assertEqual(set(actual), {1, 2, 3})
        self.assertEqual(
            {actual[1], actual[2]},
            {(1,), (3,)}
        )
        self.assertEqual(actual[3], (2,))

    def test_deleted_line(self):
        self.check_mapping(
            "int a = 5;\nint removed = 99;\nint b = 10;",
            "int a = 5;\nint b = 10;",
            [(1, (1,)), (3, (2,))]
        )


if __name__ == "__main__":
    unittest.main()
