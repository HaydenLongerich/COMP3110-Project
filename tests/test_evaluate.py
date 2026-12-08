import tempfile
import unittest
from pathlib import Path

from scripts.evaluate import evaluate, score


class TestScoring(unittest.TestCase):

    def test_each_outcome(self):
        mapping = {1: {1}, 2: {5}, 3: {3}}
        expected = [
            (1, 1),   # right line
            (2, 2),   # wrong line
            (3, -1),  # mapped, but was deleted
            (4, 4),   # missed
            (5, -1),  # correctly left unmapped
        ]

        self.assertEqual(
            score(mapping, expected),
            {'correct': 2, 'change': 1, 'spurious': 1, 'eliminate': 1}
        )


class TestEvaluate(unittest.TestCase):

    def test_writes_results_for_a_small_dataset(self):
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder) / 'data'
            output = Path(folder) / 'out'
            dataset.mkdir()

            (dataset / 'Sum_1.java').write_text(
                'int a = 5;\nint b = 10;\nint sum = a + b;\n')
            (dataset / 'Sum_2.java').write_text(
                'int b = 10;\nint a = 5;\nint sum =\na + b;\n')
            (dataset / 'Sum.xml').write_text(
                '<TEST FILE="Sum.java">\n'
                '<VERSION NUMBER="1">\n'
                '  <LOCATION ORIG="1" NEW="1"/>\n'
                '</VERSION>\n'
                '<VERSION NUMBER="2">\n'
                '  <LOCATION ORIG="1" NEW="2"/>\n'
                '  <LOCATION ORIG="2" NEW="1"/>\n'
                '  <LOCATION ORIG="3" NEW="3"/>\n'
                '</VERSION>\n'
                '</TEST>\n')

            self.assertEqual(evaluate(dataset, output), 0)

            rows = (output / 'results.csv').read_text().splitlines()
            self.assertEqual(len(rows), 2)  # header + version 2
            self.assertIn('Sum,2,3,3,0,0,0,100.0', rows[1])
            self.assertIn('Correct:       3  (100.0%)',
                          (output / 'summary.txt').read_text())

    def test_reads_the_split_folder_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder) / 'new_dataset'
            output = Path(folder) / 'out'
            for sub in ('old_versions', 'new_versions', 'ground_truth'):
                (dataset / sub).mkdir(parents=True)

            (dataset / 'old_versions' / 'calc.py').write_text(
                'a = 5\nremoved = 99\nb = 10\n')
            (dataset / 'new_versions' / 'calc.py').write_text(
                'a = 5\nb = 10\n')
            (dataset / 'ground_truth' / 'calc.xml').write_text(
                '<TEST FILE="calc.py">\n'
                '  <LOCATION ORIG="1" NEW="1"/>\n'
                '  <LOCATION ORIG="2" NEW="-1"/>\n'
                '  <LOCATION ORIG="3" NEW="2"/>\n'
                '</TEST>\n')

            self.assertEqual(evaluate(dataset, output), 0)

            rows = (output / 'results.csv').read_text().splitlines()
            self.assertEqual(len(rows), 2)
            self.assertIn('calc,-,3,3,0,0,0,100.0', rows[1])

    def test_split_layout_skips_answers_without_both_files(self):
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder) / 'new_dataset'
            for sub in ('old_versions', 'new_versions', 'ground_truth'):
                (dataset / sub).mkdir(parents=True)

            (dataset / 'old_versions' / 'lonely.py').write_text('x = 1\n')
            (dataset / 'ground_truth' / 'lonely.xml').write_text(
                '<LOCATION ORIG="1" NEW="1"/>\n')

            self.assertEqual(
                evaluate(dataset, Path(folder) / 'out'), 1
            )


if __name__ == '__main__':
    unittest.main()
