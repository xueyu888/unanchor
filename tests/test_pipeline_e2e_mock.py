"""End-to-end deterministic tests for UnanchorPipeline, immutability, pre-exec CWD guard, resume provenance, and CLI."""

from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
import copy
import io
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest import mock
from typing import Any, Iterator

from unanchor.cli import main as cli_main
from unanchor.models import AuditConfig, StageTrace
from unanchor.pipeline import AuditPaused, IsolationViolationError, UnanchorPipeline
from unanchor.runners import MockRunner, RunnerOutput


def _sample_fixtures() -> dict[str, dict[str, Any]]:
    return {
        "xray": {
            "deployment_premises": ["Single machine, single replica, local DB."],
            "business_goals": [
                "Users see live tool progress while waiting.",
                "Final tool inputs and results are persisted durably.",
            ],
            "architecture_summary_plain": "Stores progress in DB and refetches 3 times sequentially.",
            "physical_bill": [
                {
                    "action": "Update progress \\| lone\rbreak",
                    "db_reads": 2,
                    "db_writes": 4,
                    "tables_touched": 4,
                    "cross_process_rpcs": 0,
                    "global_version_bumps": 1,
                    "cost_basis": "measured",
                    "plain_summary": "Writes progress row, increments global version, appends event.",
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
            "risk_and_failure_profile_plain": "Three parallel tools bump global version across 3 reads and crash service.",
            "repo_notes": "Measured trace from store.py and projection_sync.py",
        },
        "cleanslate": {
            "architecture_summary_plain": "Persist tool calls/results once; push ephemeral progress in memory.",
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
                    "cost_basis": "estimated",
                    "plain_summary": "Updates active memory state and pushes directly to UI.",
                }
            ],
            "risk_and_failure_profile_plain": "Reconnect loses transient progress if process restarted; final results remain durable.",
        },
        "blind_court": {
            "winner": "Option B",
            "summary": "Option B removes unnecessary progress writes and version-conflict crashes.",
            "mechanism_verdicts": [
                {
                    "mechanism_id": "M1",
                    "card": "red",
                    "reason": "No business requirement for durable progress.",
                    "reconsider_if": "Progress must survive process crashes for audit or resume.",
                },
                {
                    "mechanism_id": "M2",
                    "card": "red",
                    "reason": "Direct committed payload or single-transaction read avoids refetch race.",
                    "reconsider_if": "Cross-service payloads exceed transport limits and require paged fetches.",
                },
            ],
            "verification_questions": ["Do any downstream callers query persisted progress_text?"],
        },
        "verify": {
            "executive_summary": "Move progress text to in-memory live push and deliver committed changes directly.",
            "decisions": [
                {
                    "mechanism_id": "M1",
                    "final_decision": "keep",
                    "evidence": "Overruled upstream red card: downstream audit log requires | preserved\nrecords.",
                    "reconsider_if": "Audit log stops reading progress text.",
                },
                {
                    "mechanism_id": "M2",
                    "final_decision": "delete",
                    "evidence": "Even durable final results crash 3-step refetch; replace with direct payload + single-tx snapshot.",
                    "reconsider_if": "Read isolation must span distributed stores without shared snapshots.",
                },
            ],
            "minimal_refactor_plan": [
                "Push progress updates in memory without writing SQLite or bumping revision.",
                "Include committed item payload on event notifications and delete 3-step refetch.",
            ],
            "deletion_list": [],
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
                command_observation="observed",
            )
            return RunnerOutput(data=out.data, raw_text=out.raw_text, trace=bad_trace)
        return out


class TestUnanchorPipeline(unittest.TestCase):
    def test_full_4_stage_preserves_immutable_stage3_card_escapes_md_and_normalizes_artifacts(self) -> None:
        fixtures = _sample_fixtures()
        # Even if Stage 4 sneaks a forged blind_card, canonical 04_verify.json & report MUST keep Stage 3's RED card!
        fixtures["verify"]["decisions"][0]["blind_card"] = "keep"
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            repo_runner = MockRunner(fixtures)
            blind_runner = MockRunner(fixtures)

            pipeline = UnanchorPipeline(
                repo_runner=repo_runner,
                blind_runner=blind_runner,
                rng=random.Random(1),
            )
            cfg = AuditConfig(repo_path=repo, issue="Parallel tools crash with VersionChangedError", output_dir=out_dir)
            result = pipeline.run(cfg)

            self.assertTrue(result.isolation.passed)
            self.assertEqual(result.isolation.telemetry_coverage, "full")
            self.assertEqual(result.verify.decisions[0].blind_card, "red")
            self.assertEqual(result.verify.decisions[0].final_decision, "keep")

            # Canonical 04_verify.json stores validated Stage 3 blind_card (not forged 'keep')
            saved_verify = json.loads((result.run_dir / "04_verify.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_verify["decisions"][0]["blind_card"], "red")

            report_text = result.report_path.read_text(encoding="utf-8")
            self.assertIn("PASSED (full command telemetry)", report_text)
            self.assertIn("| `M1` | 🔴 RED | **`keep`** |", report_text)
            # Backslash + pipe + lone CR escaped cleanly without breaking Markdown table
            self.assertIn(r"Update progress \\\| lone<br>break", report_text)
            self.assertIn(r"requires \| preserved<br>records.", report_text)
            # Unified formatter string appears in Markdown audit table too
            self.assertIn("`commands=0`", report_text)
            self.assertIn("- (None)", report_text)
            self.assertNotIn("all audited mechanisms are justified", report_text)
            self.assertIn("Proposed Regression Assertions", report_text)

            for call in blind_runner.calls:
                self.assertFalse(call["allow_tools"])
                self.assertNotEqual(Path(call["cwd"]).resolve(), repo.resolve())
                self.assertNotIn("store.py", call["prompt"])
                self.assertNotIn("projection_sync.py", call["prompt"])

            verify_call = [c for c in repo_runner.calls if c["stage"] == "verify"][0]
            self.assertIn("store.py:92", verify_call["prompt"])
            self.assertIn("Users see live tool progress while waiting.", verify_call["prompt"])
            self.assertIn("Single machine, single replica, local DB.", verify_call["prompt"])
            # Unreviewed automatic run MUST mark Stage 1 goals as unreviewed hypotheses, NOT human-reviewed overrides!
            self.assertIn("Unreviewed — Verify Against Repo", verify_call["prompt"])
            self.assertNotIn("Human-Reviewed Business Goals", verify_call["prompt"])

    def test_pre_execution_cwd_overlap_aborts_before_calling_blind_runner(self) -> None:
        fixtures = _sample_fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            nested_tmp = repo / "nested-temp"
            repo.mkdir()
            nested_tmp.mkdir()

            repo_runner = MockRunner(fixtures)
            blind_runner = MockRunner(fixtures)

            @contextmanager
            def fake_tempdir(*args: Any, **kwargs: Any) -> Iterator[str]:
                yield str(nested_tmp)

            pipeline = UnanchorPipeline(repo_runner=repo_runner, blind_runner=blind_runner, rng=random.Random(1))
            cfg = AuditConfig(repo_path=repo, issue="Check pre-exec CWD check", output_dir=out_dir)

            with mock.patch("unanchor.pipeline.tempfile.TemporaryDirectory", side_effect=fake_tempdir):
                with self.assertRaises(IsolationViolationError):
                    pipeline.run(cfg)

            # Blind runner MUST NOT have been invoked at all!
            self.assertEqual(len(blind_runner.calls), 0)

    def test_rejects_omitted_mechanisms_and_blank_reconsider_if(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            cfg = AuditConfig(repo_path=repo, issue="Test issue", output_dir=out_dir)

            f1 = copy.deepcopy(_sample_fixtures())
            f1["blind_court"]["mechanism_verdicts"][0]["reconsider_if"] = "   "
            with self.assertRaises(ValueError):
                UnanchorPipeline(repo_runner=MockRunner(f1), blind_runner=MockRunner(f1), rng=random.Random(1)).run(cfg)

            f2 = copy.deepcopy(_sample_fixtures())
            f2["blind_court"]["mechanism_verdicts"] = [f2["blind_court"]["mechanism_verdicts"][0]]
            with self.assertRaises(ValueError):
                UnanchorPipeline(repo_runner=MockRunner(f2), blind_runner=MockRunner(f2), rng=random.Random(1)).run(cfg)

            f3 = copy.deepcopy(_sample_fixtures())
            f3["verify"]["decisions"] = [f3["verify"]["decisions"][0]]
            with self.assertRaises(ValueError):
                UnanchorPipeline(repo_runner=MockRunner(f3), blind_runner=MockRunner(f3), rng=random.Random(1)).run(cfg)

            f4 = copy.deepcopy(_sample_fixtures())
            f4["verify"]["decisions"][0]["reconsider_if"] = None
            with self.assertRaises(ValueError):
                UnanchorPipeline(repo_runner=MockRunner(f4), blind_runner=MockRunner(f4), rng=random.Random(1)).run(cfg)

    def test_progress_messages_never_report_commands_zero_when_unobserved(self) -> None:
        fixtures = _sample_fixtures()
        messages: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            runner = MockRunner(fixtures, command_observation="not_observed")
            pipeline = UnanchorPipeline(
                repo_runner=runner,
                blind_runner=runner,
                progress_cb=messages.append,
                rng=random.Random(1),
            )
            cfg = AuditConfig(repo_path=repo, issue="Check telemetry output", output_dir=out_dir)
            result = pipeline.run(cfg)

            self.assertEqual(result.isolation.telemetry_coverage, "partial")
            joined = "\n".join(messages)
            self.assertNotIn("commands=0", joined)
            self.assertIn("commands=not_observed", joined)
            self.assertIn("`commands=not_observed`", result.report_path.read_text(encoding="utf-8"))

    def test_strict_isolation_aborts_immediately_after_stage2_before_stage3(self) -> None:
        fixtures = _sample_fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "target-repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            leaky_blind = _LeakyBlindRunner(fixtures)
            pipeline = UnanchorPipeline(
                repo_runner=MockRunner(fixtures),
                blind_runner=leaky_blind,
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
            # Stage 3 (`blind_court`) MUST NOT have been called after Stage 2 violated isolation!
            self.assertEqual([c["stage"] for c in leaky_blind.calls], ["cleanslate"])

    def test_pause_resume_propagates_human_edited_goals_to_stage4_and_keeps_prior_runs_immutable(self) -> None:
        fixtures = _sample_fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            repo_a = Path(tmp) / "repo-a"
            repo_b = Path(tmp) / "repo-b"
            out_dir = Path(tmp) / "runs"
            repo_a.mkdir()
            repo_b.mkdir()
            runner = MockRunner(fixtures)
            pipeline = UnanchorPipeline(repo_runner=runner, blind_runner=runner, rng=random.Random(3))

            cfg_a = AuditConfig(
                repo_path=repo_a,
                issue="并行工具触发版本冲突",
                output_dir=out_dir,
                pause_after_xray=True,
            )
            with self.assertRaises(AuditPaused) as ctx:
                pipeline.run(cfg_a)
            paused_dir = ctx.exception.run_dir

            # Human edits Stage 1 business goals & deployment premises
            xray_path = paused_dir / "01_xray.json"
            xray_data = json.loads(xray_path.read_text(encoding="utf-8"))
            xray_data["business_goals"].append("HUMAN_EDITED_GOAL_7YR_AUDIT")
            xray_data["deployment_premises"].append("HUMAN_EDITED_PREMISE_AIRGAPPED")
            xray_path.write_text(json.dumps(xray_data, ensure_ascii=False, indent=2), encoding="utf-8")

            # Cross-repo & different-issue resume MUST fail explicitly
            with self.assertRaises(ValueError):
                pipeline.run(
                    AuditConfig(repo_path=repo_b, issue="并行工具触发版本冲突", output_dir=out_dir),
                    resume_run_dir=paused_dir,
                )
            with self.assertRaises(ValueError):
                pipeline.run(
                    AuditConfig(repo_path=repo_a, issue="另一个无关问题", output_dir=out_dir),
                    resume_run_dir=paused_dir,
                )

            # goals_confirmed=True without resume_run_dir MUST raise ValueError!
            with self.assertRaises(ValueError):
                pipeline.run(
                    AuditConfig(repo_path=repo_a, issue="并行工具触发版本冲突", output_dir=out_dir, goals_confirmed=True)
                )

            # Plain resume WITHOUT --confirm-goals still keeps Stage 4 goals marked as unreviewed!
            resumed_unconfirmed = pipeline.run(cfg_a, resume_run_dir=paused_dir)
            self.assertNotEqual(resumed_unconfirmed.run_dir, paused_dir)
            self.assertIn(
                "阶段 1 自动提取的业务目标（待回仓核实）",
                (resumed_unconfirmed.run_dir / "04_verify.prompt.txt").read_text(encoding="utf-8"),
            )

            # Matching resume WITH explicit goals_confirmed=True writes into a FRESH run_dir & promotes goals in Stage 4!
            cfg_confirmed = AuditConfig(
                repo_path=repo_a,
                issue="并行工具触发版本冲突",
                output_dir=out_dir,
                goals_confirmed=True,
            )
            resumed1 = pipeline.run(cfg_confirmed, resume_run_dir=paused_dir)
            self.assertNotEqual(resumed1.run_dir, paused_dir)
            self.assertTrue(resumed1.isolation.passed)
            self.assertTrue(any("not a git repository" in w for w in resumed1.isolation.warnings))
            self.assertIn("四阶段架构审查报告", resumed1.report_path.read_text(encoding="utf-8"))

            # Verify human-edited goals & premises reached Stages 2, 3, AND 4!
            for stage_name in ("cleanslate", "blind_court", "verify"):
                prompt_text = (resumed1.run_dir / {
                    "cleanslate": "02_cleanslate.prompt.txt",
                    "blind_court": "03_blind_court.prompt.txt",
                    "verify": "04_verify.prompt.txt",
                }[stage_name]).read_text(encoding="utf-8")
                self.assertIn("HUMAN_EDITED_GOAL_7YR_AUDIT", prompt_text, f"Missing goal in {stage_name}")
                self.assertIn("HUMAN_EDITED_PREMISE_AIRGAPPED", prompt_text, f"Missing premise in {stage_name}")
            # Confirmed resume explicitly marks goals as human-reviewed in Stage 4!
            verify_prompt_resumed = (resumed1.run_dir / "04_verify.prompt.txt").read_text(encoding="utf-8")
            self.assertIn("人工审阅确认的业务目标", verify_prompt_resumed)

            # Repeating --resume-from with a failing Stage 4 MUST NOT corrupt resumed1's directory!
            orig_court_bytes = (resumed1.run_dir / "03_blind_court.json").read_bytes()
            orig_report_bytes = resumed1.report_path.read_bytes()
            bad_fixtures = copy.deepcopy(fixtures)
            bad_fixtures["blind_court"]["mechanism_verdicts"][0]["card"] = "keep"
            bad_fixtures["verify"]["decisions"][0]["reconsider_if"] = "   "
            bad_runner = MockRunner(bad_fixtures)
            with self.assertRaises(ValueError):
                UnanchorPipeline(repo_runner=bad_runner, blind_runner=bad_runner, rng=random.Random(4)).run(
                    cfg_a, resume_run_dir=resumed1.run_dir
                )
            self.assertEqual((resumed1.run_dir / "03_blind_court.json").read_bytes(), orig_court_bytes)
            self.assertEqual(resumed1.report_path.read_bytes(), orig_report_bytes)

    def test_resume_strict_git_head_provenance_rejects_missing_or_mismatched_head(self) -> None:
        fixtures = _sample_fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            runner = MockRunner(fixtures)
            pipeline = UnanchorPipeline(repo_runner=runner, blind_runner=runner, rng=random.Random(1))
            cfg = AuditConfig(repo_path=repo, issue="Check git head", output_dir=out_dir, pause_after_xray=True)

            # 1. Stage 1 recorded git HEAD "aaa...", current dir is non-git -> MUST reject!
            with mock.patch("unanchor.pipeline._inspect_git_head", return_value=(True, "aaa111222333", None)):
                with self.assertRaises(AuditPaused) as ctx:
                    pipeline.run(cfg)
            paused_dir = ctx.exception.run_dir

            with mock.patch("unanchor.pipeline._inspect_git_head", return_value=(False, None, None)):
                with self.assertRaises(ValueError):
                    pipeline.run(cfg, resume_run_dir=paused_dir)

            # 2. Current git probe errors -> MUST reject!
            with mock.patch("unanchor.pipeline._inspect_git_head", return_value=(True, None, "git error")):
                with self.assertRaises(ValueError):
                    pipeline.run(cfg, resume_run_dir=paused_dir)

            # 3. Metadata missing git_head key -> MUST reject!
            meta_file = paused_dir / "run_meta.json"
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            del meta["git_head"]
            meta_file.write_text(json.dumps(meta), encoding="utf-8")
            with mock.patch("unanchor.pipeline._inspect_git_head", return_value=(True, "aaa111222333", None)):
                with self.assertRaises(ValueError):
                    pipeline.run(cfg, resume_run_dir=paused_dir)

            # 4. Stage 1 recorded git_probe_error inside a git repo -> MUST reject even if resumed in non-git dir!
            with mock.patch("unanchor.pipeline._inspect_git_head", return_value=(True, None, "git HEAD unreadable")):
                with self.assertRaises(AuditPaused) as ctx_err:
                    pipeline.run(cfg)
            with mock.patch("unanchor.pipeline._inspect_git_head", return_value=(False, None, None)):
                with self.assertRaises(ValueError):
                    pipeline.run(cfg, resume_run_dir=ctx_err.exception.run_dir)

    def test_baseline_runs_and_records_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            out_dir = Path(tmp) / "runs"
            repo.mkdir()
            runner = MockRunner({"baseline": {"text": "# Review\nClean findings."}})
            pipeline = UnanchorPipeline(repo_runner=runner, blind_runner=runner)
            cfg = AuditConfig(repo_path=repo, issue="Audit heavy path", output_dir=out_dir)
            md_path, trace = pipeline.run_baseline(cfg)
            self.assertTrue(md_path.is_file())
            self.assertIn("Clean findings.", md_path.read_text(encoding="utf-8"))
            self.assertTrue((md_path.parent / "run_meta.json").is_file())
            self.assertEqual(trace.stage, "baseline")
            with self.assertRaises(ValueError):
                pipeline.run_baseline(
                    AuditConfig(repo_path=repo, issue="Audit heavy path", output_dir=out_dir, goals_confirmed=True)
                )

    def test_cli_pause_returns_exit_code_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            paused = AuditPaused(run_dir=Path(tmp) / "run-123", message="Paused cleanly")
            with mock.patch("unanchor.cli.UnanchorPipeline.run", side_effect=paused):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_main(["audit", "--repo", str(repo), "--issue", "test", "--pause-after-xray"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["status"], "paused_after_xray")


if __name__ == "__main__":
    unittest.main()
