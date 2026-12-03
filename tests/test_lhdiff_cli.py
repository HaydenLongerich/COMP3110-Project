import subprocess
import sys
import unittest
from pathlib import Path


class TestLineTrackingCLI(unittest.TestCase):
    def test_cli_prints_compact_line_mappings(self):
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, '-B', 'src/lhdiff/main.py',
             'tests/examples/old.txt', 'tests/examples/new.txt'],
            cwd=root, check=True, capture_output=True, text=True,
        )
        self.assertEqual(result.stdout.splitlines(), ['1-2', '2-1', '3-3,4'])
