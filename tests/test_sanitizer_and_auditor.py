"""Unit tests for LeakSanitizer and IsolationAuditor."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from redcard.models import MechanismCandidate, PhysicalActionCost, StageTrace, XRayArtifact
from redcard.sanitizer import IsolationAuditor, LeakSanitizer


class TestLeakSanitizer(unittest.TestCase):
    def test_strips_paths_repo_name_and_status_bias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "my-secret-app"
            repo.mkdir()
            xray = XRayArtifact(
                deployment_premises=("Single machine deployment for my-secret-app.",),
                business_goals=(
                    "Show live progress without waiting on SQL table sync.",
                    "Persist final results reliably.",
                ),
                current_architecture_plain=(
                    f"The existing system in {repo}/src/store.py writes progress to store.py:88 "
                    "and the 现有系统 syncs via 3 RPCs."
                ),
                physical_bill=(
                    PhysicalActionCost(
                        action="Update progress",
                        db_reads=10,
                        db_writes=5,
                        tables_touched=4,
                        cross_process_rpcs=3,
                        global_version_bumps=1,
                        plain_summary="Current implementation in projection_sync.py refetches 3 times.",
                    ),
                ),
                mechanisms=(
                    MechanismCandidate(
                        mechanism_id="M1",
                        plain_description="Legacy system writes progress in store.py",
                        repo_evidence="store.py:88",
                    ),
                ),
                failure_chain_plain="现有架构 hits retry cap in projection_sync.py:42",
                repo_notes="internal notes",
            )

            sanitized = LeakSanitizer(repo).sanitize(xray)

            self.assertNotIn("my-secret-app", sanitized.architecture_plain)
            self.assertNotIn("store.py", sanitized.architecture_plain)
            self.assertNotIn("existing system", sanitized.architecture_plain.lower())
            self.assertNotIn("现有系统", sanitized.architecture_plain)
            self.assertNotIn("projection_sync.py", sanitized.physical_bill[0].plain_summary)
            self.assertNotIn("store.py", sanitized.mechanisms_plain[0][1])
            self.assertGreater(len(sanitized.report.replaced_items), 0)
            self.assertEqual(len(sanitized.report.warnings), 1)
            self.assertIn("SQL", sanitized.report.warnings[0])


class TestIsolationAuditor(unittest.TestCase):
    def test_passes_clean_isolated_traces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            blank2 = Path(tmp) / "blank2"
            blank3 = Path(tmp) / "blank3"
            for d in (repo, blank2, blank3):
                d.mkdir()
            traces = (
                StageTrace("xray", "codex", "m", str(repo), 1.0, ("rg foo .",), "1.txt"),
                StageTrace("cleanslate", "codex", "m", str(blank2), 1.0, (), "2.txt"),
                StageTrace("blind_court", "codex", "m", str(blank3), 1.0, (), "3.txt"),
                StageTrace("verify", "codex", "m", str(repo), 1.0, ("cat store.py",), "4.txt"),
            )
            report = IsolationAuditor(repo).audit(traces)
            self.assertTrue(report.passed)
            self.assertEqual(report.violations, ())

    def test_detects_command_leak_in_blind_stage_and_memory_leak_in_repo_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            blank = Path(tmp) / "blank"
            repo.mkdir()
            blank.mkdir()
            traces = (
                StageTrace("xray", "codex", "m", str(repo), 1.0, ("cat ~/.codex/memories/MEMORY.md",), "1.txt"),
                StageTrace("cleanslate", "codex", "m", str(blank), 1.0, ("ls -la",), "2.txt"),
                StageTrace("blind_court", "codex", "m", str(repo), 1.0, (), "3.txt"),
            )
            report = IsolationAuditor(repo).audit(traces)
            self.assertFalse(report.passed)
            self.assertEqual(len(report.violations), 3)


if __name__ == "__main__":
    unittest.main()
