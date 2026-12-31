"""End-to-end deterministic tests for RedcardPipeline with MockRunner."""

from __future__ import annotations

from pathlib import Path
import random
import tempfile
import unittest
from typing import Any

from redcard.models import AuditConfig, StageTrace
from redcard.pipeline import IsolationViolationError, RedcardPipeline
from redcard.runners import MockRunner, RunnerOutput


def _sample_fixtures() -> dict[str, dict[str, Any]]:
    return {
        "xray": {
            "deployment_premises": ["Single machine, single replica, local DB."],
            "business_goals": [
                "Users see live tool progress while waiting.",
                "Final tool inputs and results are persisted durably.",
            ],
            "current_architecture_plain": "Stores progress in DB and refetches 3 times via RPC.",
            "physical_bill": [
                {
                    "action": "Update progress text",
                    "db_reads": 12,
                    "db_writes": 8,
                    "tables_touched": 6,
                    "cross_process_rpcs": 3,
                    "global_version_bumps": 1,
                    "plain_summary": "Writes progress row, increments global version, refetches 3 times.",
                }
            ],
            "mechanisms": [
                {
                    "mechanism_id": "M1",
                    "plain_description": "Persisting ephemeral progress text and bumping global version.",
                    "repo_evidence": "store.py:92 record_tool_progress",
                },
                {
                    "mechanism_id": "M2",
                    "plain_description": "3-step sequential refetch with retry-and-crash on version change.",
                    "repo_evidence": "projection_sync.py:72 _fetch_consistent_snapshot",
                },
            ],
            "failure_chain_plain": "Three parallel tools bump global version across 3 reads and crash service.",
            "repo_notes": "Static trace from store.py and projection_sync.py",
        },
        "cleanslate": {
            "recommended_architecture_plain": "Persist tool calls/results once; push ephemeral progress in memory.",
            "state_classification": [
                {
                    "state_name": "Tool progress text",
                    "tier": "ephemeral_best_effort",
                    "rationale": "Transient display only; overwritten by final result.",
                },
                {
                    "state_name": "Final tool result",
                    "tier": "durable_fact",
                    "rationale": "Must survive reconnect and restart.",
                },
            ],
            "minimal_physical_bill": [
                {
                    "action": "Update progress text",
                    "db_reads": 0,
                    "db_writes": 0,
                    "tables_touched": 0,
                    "cross_process_rpcs": 0,
                    "global_version_bumps": 0,
                    "plain_summary": "Updates active memory state and pushes directly to UI.",
                }
            ],
            "known_risks": ["Reconnect loses transient progress if process restarted."],
        },
        "blind_court": {
            "winner": "Option B",
            "summary": "Option B avoids 20 unnecessary DB ops and eliminates version-conflict crashes.",
            "mechanism_verdicts": [
                {"mechanism_id": "M1", "card": "red", "reason": "No business requirement for durable progress."},
                {"mechanism_id": "M2", "card": "red", "reason": "Direct event payload eliminates refetch race."},
            ],
            "verification_questions": ["Do any downstream callers query persisted progress_text?"],
        },
        "verify": {
            "executive_summary": "Move progress text to in-memory live push and deliver committed changes directly.",
            "decisions": [
                {
                    "mechanism_id": "M1",
                    "blind_card": "red",
                    "final_decision": "delete",
                    "evidence": "Only in-progress UI reads progress_text; BUSINESS_GOALS.md explicitly marks it transient.",
                },
                {
                    "mechanism_id": "M2",
                    "blind_card": "red",
                    "final_decision": "delete",
                    "evidence": "Event already knows committed item; 3-step refetch is removable.",
                },
            ],
            "minimal_refactor_plan": [
                "Push progress updates in memory without writing SQLite or bumping revision.",
                "Include committed item payload on event notifications and delete 3-step refetch.",
            ],
            "deletion_list": ["record_tool_progress DB write", "VersionChangedError retry loop"],
            "deferred_items": ["Evaluate whether mirror projection DB can be removed later."],
            "regression_assertions": [
                {
                    "id": "A1",
                    "assertion": "100 progress updates cause 0 DB writes and 0 thread.revision increments.",
                    "business_basis": "BUSINESS_GOALS.md #5: progress messages do not need historical replay.",
                }
            ],
        },
    }


class _LeakyBlindRunner(MockRunner):
    def run_json(self, **kwargs: Any) -> RunnerOutput:
        out = super().run_json(**kwargs)
        if kwargs["stage"] == "cleanslate":
            bad_trace = StageTrace(
                stage=out.trace.stage,
                runner=out.trace.runner,
                model=out.trace.model,
                cwd=out.trace.cwd,
                duration_sec=out.trace.duration_sec,
                commands_executed=("cat /etc/hosts",),
                raw_output_file=out.trace.raw_output_file,
            )
            return RunnerOutput(data=out.data, raw_text=out.raw_text, trace=bad_trace)
        return out


class TestRedcardPipeline(unittest.TestCase):
    def test_full_4_stage_pipeline_isolation_and_report(self) -> None:
        fixtures = _sample_fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            repo_runner = MockRunner(fixtures)
            blind_runner = MockRunner(fixtures)

            pipeline = RedcardPipeline(
                repo_runner=repo_runner,
                blind_runner=blind_runner,
                rng=random.Random(1),
            )
            cfg = AuditConfig(repo_path=repo, issue="Parallel tools crash with VersionChangedError", output_dir=out_dir)
            result = pipeline.run(cfg)

            self.assertTrue(result.isolation.passed)
            self.assertTrue(result.report_path.is_file())
            report_text = result.report_path.read_text(encoding="utf-8")
            self.assertIn("VERIFIED (0 leaks)", report_text)
            self.assertIn("M1", report_text)
            self.assertIn("A1", report_text)

            # Confirm blind stages received allow_tools=False and empty non-repo CWDs
            self.assertEqual(len(blind_runner.calls), 2)
            for call in blind_runner.calls:
                self.assertFalse(call["allow_tools"])
                self.assertNotEqual(Path(call["cwd"]).resolve(), repo.resolve())
                self.assertNotIn("store.py", call["prompt"])
                self.assertNotIn("projection_sync.py", call["prompt"])

            # Confirm Stage 4 received Stage 1 evidence back
            verify_call = [c for c in repo_runner.calls if c["stage"] == "verify"][0]
            self.assertIn("store.py:92", verify_call["prompt"])

    def test_strict_isolation_aborts_on_blind_command_execution(self) -> None:
        fixtures = _sample_fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            pipeline = RedcardPipeline(
                repo_runner=MockRunner(fixtures),
                blind_runner=_LeakyBlindRunner(fixtures),
                rng=random.Random(2),
            )
            cfg = AuditConfig(
                repo_path=repo,
                issue="并行工具触发版本冲突",
                output_dir=out_dir,
                strict_isolation=True,
            )
            with self.assertRaises(IsolationViolationError):
                pipeline.run(cfg)

    def test_pause_and_resume_after_xray(self) -> None:
        fixtures = _sample_fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            runner = MockRunner(fixtures)
            pipeline = RedcardPipeline(repo_runner=runner, blind_runner=runner, rng=random.Random(3))
            cfg = AuditConfig(
                repo_path=repo,
                issue="并行工具触发版本冲突",
                output_dir=out_dir,
                pause_after_xray=True,
            )
            with self.assertRaises(SystemExit):
                pipeline.run(cfg)

            run_dirs = list(out_dir.glob("run-*"))
            self.assertEqual(len(run_dirs), 1)
            resumed = pipeline.run(cfg, resume_run_dir=run_dirs[0])
            self.assertTrue(resumed.isolation.passed)
            self.assertIn("四步双盲架构体检报告", resumed.report_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
