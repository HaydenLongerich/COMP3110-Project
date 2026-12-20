# Tests for the command-line output of src/lhdiff/main.py.

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(old, new):
    result = subprocess.run(
        [sys.executable, '-B', 'src/lhdiff/main.py', str(old), str(new)],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    lines = result.stdout.splitlines()
    assert lines[0] == 'Old file line    New file line'
    return lines[1:]


class TestLineTrackingCLI(unittest.TestCase):
    def test_cli_prints_old_and_new_line_columns(self):
        self.assertEqual(
            run_cli('tests/examples/old.txt', 'tests/examples/new.txt'),
            ['1 2', '2 1', '3 3,4']
        )

    def test_cli_prints_minus_one_for_unmatched_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / 'old.txt'
            new = Path(folder) / 'new.txt'
            old.write_text('int a = 5;\nint removed = 99;\nint b = 10;\n')
            new.write_text('int a = 5;\nint b = 10;\n')

            self.assertEqual(run_cli(old, new), ['1 1', '2 -1', '3 2'])
