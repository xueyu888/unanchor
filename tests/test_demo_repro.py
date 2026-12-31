"""Verifies bundled demos, offline CLI replay, and relative Markdown link integrity."""

from __future__ import annotations

from contextlib import redirect_stdout
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from unanchor.cli import main as cli_main

_MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


class TestBundledDemosAndDocs(unittest.TestCase):
    def test_progress_storm_demo_runner_and_unit_tests(self) -> None:
        demo_dir = Path(__file__).resolve().parents[1] / "examples" / "progress-storm-demo"
        res_run = subprocess.run(
            [sys.executable, "-B", "runner.py"],
            cwd=str(demo_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_run.returncode, 0, res_run.stderr)
        self.assertIn("SCENARIO 1", res_run.stdout)
        self.assertIn("SCENARIO 2", res_run.stdout)
        self.assertIn("MEASURED SQLITE STATS: reads=21, writes=26", res_run.stdout)

        res_test = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "test_demo.py"],
            cwd=str(demo_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_test.returncode, 0, res_test.stderr)

    def test_durable_checkpoint_reverse_demo_resumes_after_restart(self) -> None:
        demo_dir = Path(__file__).resolve().parents[1] / "examples" / "durable-checkpoint-demo"
        sys.path.insert(0, str(demo_dir))
        try:
            import worker  # type: ignore[import-not-found]

            with tempfile.TemporaryDirectory() as tmp:
                db_file = str(Path(tmp) / "ocr.sqlite")
                w1 = worker.PaidOcrWorker(db_file)
                w1.create_job("job-1", 5000)
                w1.record_billed_checkpoint("job-1", 0, "inv-0")
                w1.record_billed_checkpoint("job-1", 1, "inv-1")

                w2 = worker.PaidOcrWorker(db_file)
                self.assertEqual(w2.resume_index("job-1"), 2)
        finally:
            sys.path.remove(str(demo_dir))

    def test_offline_demo_cli_replays_all_bundled_reports(self) -> None:
        expected_snippets = {
            "progress-storm": "Unanchor 4-Stage Architecture Audit Report",
            "durable-checkpoint": "Unanchor 4-Stage Architecture Audit Report",
            "baseline": "Architecture",
        }
        for case, snippet in expected_snippets.items():
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["demo", "--case", case])
            output = buf.getvalue()
            self.assertEqual(rc, 0, f"demo --case {case} failed")
            self.assertIn("OFFLINE HISTORICAL REPLAY (0 tokens spent)", output)
            self.assertIn(snippet, output)

    def test_no_broken_relative_markdown_links_in_readmes_and_sample_reports(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        md_files = [
            repo_root / "README.md",
            repo_root / "README.zh-CN.md",
            *sorted((repo_root / "src" / "unanchor" / "sample_reports").glob("*.md")),
        ]
        broken: list[str] = []
        for md_file in md_files:
            text = md_file.read_text(encoding="utf-8")
            for match in _MD_LINK_RE.finditer(text):
                raw_target = match.group(1).strip()
                if raw_target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                target_path = raw_target.split("#", 1)[0]
                if not target_path:
                    continue
                resolved = (md_file.parent / target_path).resolve()
                if not resolved.exists():
                    broken.append(f"{md_file.relative_to(repo_root)} -> {raw_target}")
        self.assertEqual(broken, [], f"Broken relative Markdown links found: {broken}")


if __name__ == "__main__":
    unittest.main()
