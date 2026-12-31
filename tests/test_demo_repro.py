"""Verifies that the bundled synthetic progress-storm-demo reproduces the crash deterministically."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import unittest


class TestBundledDemo(unittest.TestCase):
    def test_demo_runner_and_unit_tests(self) -> None:
        demo_dir = Path(__file__).resolve().parents[1] / "examples" / "progress-storm-demo"
        res_run = subprocess.run(
            [sys.executable, "runner.py"],
            cwd=str(demo_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_run.returncode, 0, res_run.stderr)
        self.assertIn("CRASH REPRODUCED", res_run.stdout)
        self.assertIn("VersionChangedError", res_run.stdout)

        res_test = subprocess.run(
            [sys.executable, "-m", "unittest", "test_demo.py"],
            cwd=str(demo_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_test.returncode, 0, res_test.stderr)


if __name__ == "__main__":
    unittest.main()
