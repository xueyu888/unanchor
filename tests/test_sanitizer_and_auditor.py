"""Unit tests for LeakSanitizer, IsolationAuditor, Codex JSONL lifecycle/tools, and prompt neutrality."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from unanchor.models import (
    BlindMapping,
    CleanSlateArtifact,
    MechanismCandidate,
    PhysicalActionCost,
    StageTrace,
    StateClassification,
    XRayArtifact,
    format_command_observation,
)
from unanchor.prompts import (
    build_baseline_prompt,
    build_blind_court_prompt,
    build_cleanslate_prompt,
)
from unanchor.runners import CodexRunner
from unanchor.sanitizer import IsolationAuditor, LeakSanitizer


class TestLeakSanitizerAndPrompts(unittest.TestCase):
    def test_strips_paths_repo_name_extensions_provenance_tags_and_status_bias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "my-secret-app"
            repo.mkdir()
            xray = XRayArtifact(
                deployment_premises=("Single machine deployment for my-secret-app.",),
                business_goals=(
                    "Show live progress without waiting on SQL table sync.",
                    "Persist final results reliably per BUSINESS_GOALS.md.",
                ),
                architecture_summary_plain=(
                    f"The existing system in {repo}/src/store.py writes progress to store.py:88, "
                    "reads foo/bar.cs and BUSINESS_GOALS.md, and the 现有系统 syncs via 3 RPCs."
                ),
                physical_bill=(
                    PhysicalActionCost(
                        action="Update progress",
                        db_reads=10,
                        db_writes=5,
                        tables_touched=4,
                        cross_process_rpcs=3,
                        global_version_bumps=1,
                        cost_basis="inferred",
                        plain_summary="[measured] Current implementation in projection_sync.py refetches 3 times.",
                    ),
                ),
                mechanisms=(
                    MechanismCandidate(
                        mechanism_id="M1",
                        plain_description="【实测】Legacy system writes progress in store.py",
                        repo_evidence="store.py:88",
                    ),
                ),
                risk_and_failure_profile_plain="现有架构 hits retry cap in projection_sync.py:42",
                repo_notes="internal notes",
            )

            sanitized = LeakSanitizer(repo).sanitize(xray)

            self.assertNotIn("my-secret-app", sanitized.architecture_summary_plain)
            self.assertNotIn("store.py", sanitized.architecture_summary_plain)
            self.assertNotIn("foo/bar.cs", sanitized.architecture_summary_plain)
            self.assertNotIn("BUSINESS_GOALS.md", sanitized.architecture_summary_plain)
            self.assertNotIn("BUSINESS_GOALS.md", sanitized.business_goals[1])
            self.assertNotIn("existing system", sanitized.architecture_summary_plain.lower())
            self.assertNotIn("现有系统", sanitized.architecture_summary_plain)
            self.assertNotIn("[measured]", sanitized.physical_bill[0].plain_summary.lower())
            self.assertNotIn("【实测】", sanitized.mechanisms_plain[0][1])
            self.assertNotIn("projection_sync.py", sanitized.physical_bill[0].plain_summary)
            self.assertNotIn("store.py", sanitized.mechanisms_plain[0][1])
            self.assertGreater(len(sanitized.report.replaced_items), 0)
            self.assertEqual(len(sanitized.report.warnings), 1)
            self.assertIn("SQL", sanitized.report.warnings[0])

    def test_stage2_neutral_and_stage3_hides_structured_and_free_text_provenance_tags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "demo"
            repo.mkdir()
            xray = XRayArtifact(
                deployment_premises=("Single machine.",),
                business_goals=("Persist paid API checkpoints.",),
                architecture_summary_plain="Writes checkpoint to local DB.",
                physical_bill=(
                    PhysicalActionCost("Checkpoint", 0, 2, 2, 0, 0, "measured", "[measured] Updates checkpoint."),
                    PhysicalActionCost("Lookup", 1, 0, 1, 0, 0, "inferred", "Reads last index."),
                ),
                mechanisms=(MechanismCandidate("M1", "Durable checkpoint write", "worker.py:40"),),
                risk_and_failure_profile_plain="Survives crash without double-billing.",
                repo_notes="",
            )
            sanitized = LeakSanitizer(repo).sanitize(xray)

            for lang in ("en", "zh"):
                cs_prompt = build_cleanslate_prompt(sanitized, lang)
                self.assertNotIn("0 DB writes, 0 global version bumps, no mirror tables", cs_prompt)
                self.assertNotIn("不落库、不推高业务版本号、不建镜像投影表", cs_prompt)

                cs_art = CleanSlateArtifact(
                    architecture_summary_plain="[estimated] Single DB table with checkpoint row.",
                    state_classification=(StateClassification("checkpoint", "durable_fact", "required"),),
                    minimal_physical_bill=(
                        PhysicalActionCost("Checkpoint", 0, 1, 1, 0, 0, "estimated", "[estimated] One row upsert."),
                    ),
                    risk_and_failure_profile_plain="Survives restart; requires idempotent batch key.",
                )
                for mapping in (
                    BlindMapping("current", "cleanslate"),
                    BlindMapping("cleanslate", "current"),
                ):
                    bc_prompt = build_blind_court_prompt(sanitized, cs_art, mapping, lang)
                    self.assertNotIn("Known Risk Boundaries:", bc_prompt)
                    self.assertNotIn("Concurrency/Failure Behavior:", bc_prompt)
                    for leak_tag in ("[measured]", "[inferred]", "[estimated]", "[unknown]", "【实测】", "【估计】"):
                        self.assertNotIn(leak_tag, bc_prompt.lower())
                    if lang == "en":
                        self.assertEqual(bc_prompt.count("**Architecture Summary**:"), 2)
                        self.assertEqual(bc_prompt.count("**Per-Action Physical Cost**:"), 2)
                        self.assertEqual(bc_prompt.count("**Concurrency, Failure & Risk Profile**:"), 2)
                    else:
                        self.assertEqual(bc_prompt.count("**架构摘要**："), 2)
                        self.assertEqual(bc_prompt.count("**原子动作物理账单**："), 2)
                        self.assertEqual(bc_prompt.count("**并发、故障与风险特征**："), 2)

    def test_baseline_prompt_has_no_demo_specific_mechanism_hints(self) -> None:
        en_prompt = build_baseline_prompt("Slow sync issue", "en").lower()
        for hint in ("version counter", "mirror store", "retry loop", "refetch"):
            self.assertNotIn(hint, en_prompt)
        self.assertIn("inline code", en_prompt)

        zh_prompt = build_baseline_prompt("同步过慢", "zh")
        for hint in ("版本号", "反查", "镜像", "重试机制"):
            self.assertNotIn(hint, zh_prompt)
        self.assertIn("行内代码", zh_prompt)

    def test_strict_physical_action_cost_direct_init_and_from_dict_validation(self) -> None:
        base_item = {
            "action": "Save record",
            "db_reads": 0,
            "db_writes": 1,
            "tables_touched": 1,
            "cross_process_rpcs": 0,
            "global_version_bumps": 0,
            "cost_basis": "estimated",
            "plain_summary": "Writes one row.",
        }
        # Reject negative, float, bool via BOTH from_dict AND direct constructor
        with self.assertRaises(ValueError):
            PhysicalActionCost.from_dict({**base_item, "db_reads": -1}, allowed_bases=("estimated",), field_prefix="x")
        with self.assertRaises(ValueError):
            PhysicalActionCost.from_dict({**base_item, "db_writes": 2.98}, allowed_bases=("estimated",), field_prefix="x")
        with self.assertRaises(ValueError):
            PhysicalActionCost.from_dict({**base_item, "db_writes": True}, allowed_bases=("estimated",), field_prefix="x")
        with self.assertRaises(ValueError):
            PhysicalActionCost("A", -1, 0, 0, 0, 0, "estimated", "bad")
        with self.assertRaises(ValueError):
            PhysicalActionCost("A", 0, 2.5, 0, 0, 0, "estimated", "bad")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            PhysicalActionCost("A", 0, True, 0, 0, 0, "estimated", "bad")
        # Reject Stage 2 claiming "measured"
        with self.assertRaises(ValueError):
            CleanSlateArtifact.from_dict(
                {
                    "architecture_summary_plain": "Simple design",
                    "state_classification": [{"state_name": "s", "tier": "durable_fact", "rationale": "r"}],
                    "minimal_physical_bill": [{**base_item, "cost_basis": "measured"}],
                    "risk_and_failure_profile_plain": "Safe",
                }
            )


class TestIsolationAuditorAndCodexEvents(unittest.TestCase):
    def test_stage_trace_defaults_to_not_observed(self) -> None:
        t = StageTrace("cleanslate", "gemini", "m", "/tmp/x", 1.0, (), "out.txt")
        self.assertEqual(t.command_observation, "not_observed")
        self.assertEqual(format_command_observation(t), "commands=not_observed")

    def test_passes_clean_full_telemetry_traces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            blank2 = Path(tmp) / "blank2"
            blank3 = Path(tmp) / "blank3"
            for d in (repo, blank2, blank3):
                d.mkdir()
            traces = (
                StageTrace("xray", "codex", "m", str(repo), 1.0, ("rg foo .",), "1.txt", command_observation="observed"),
                StageTrace("cleanslate", "codex", "m", str(blank2), 1.0, (), "2.txt", command_observation="observed"),
                StageTrace("blind_court", "openai", "m", str(blank3), 1.0, (), "3.txt", command_observation="disabled_by_cli"),
                StageTrace("verify", "codex", "m", str(repo), 1.0, ("cat store.py",), "4.txt", command_observation="observed"),
            )
            report = IsolationAuditor(repo).audit(traces)
            self.assertTrue(report.passed)
            self.assertEqual(report.telemetry_coverage, "full")
            self.assertEqual(report.warnings, ())
            self.assertEqual(report.violations, ())

    def test_marks_unobserved_and_claude_builtin_disabled_honestly_as_partial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            blank = Path(tmp) / "blank"
            repo.mkdir()
            blank.mkdir()
            traces = (
                StageTrace("cleanslate", "claude", "m", str(blank), 1.0, (), "2.txt", command_observation="builtin_tools_disabled"),
                StageTrace("blind_court", "gemini", "m", str(blank), 1.0, (), "3.txt", command_observation="not_observed"),
            )
            report = IsolationAuditor(repo).audit(traces)
            self.assertTrue(report.passed)
            self.assertEqual(report.telemetry_coverage, "partial")
            self.assertEqual(len(report.warnings), 2)
            self.assertIn("MCP tools", report.warnings[0])
            self.assertIn("not_observed", report.warnings[1])

    def test_codex_event_stream_lifecycle_integrity_and_external_tool_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            repo = p / "repo"
            blank = p / "blank"
            repo.mkdir()
            blank.mkdir()

            # 1. Empty file -> incomplete
            empty_log = p / "empty.jsonl"
            empty_log.write_text("", encoding="utf-8")
            cmds, tools, _, _, _, complete = CodexRunner._parse_events(empty_log)
            self.assertFalse(complete)
            self.assertEqual(cmds, [])
            self.assertEqual(tools, [])

            # 2. Only turn.completed without thread.started / turn.started -> incomplete
            bare_complete = p / "bare_complete.jsonl"
            bare_complete.write_text('{"type":"turn.completed"}\n', encoding="utf-8")
            _, _, _, _, _, complete = CodexRunner._parse_events(bare_complete)
            self.assertFalse(complete)

            # 3. Malformed item payload (`item: null`) followed by turn.completed -> incomplete
            null_item = p / "null_item.jsonl"
            null_item.write_text(
                "\n".join(
                    [
                        '{"type":"thread.started"}',
                        '{"type":"turn.started"}',
                        '{"type":"item.started","item":null}',
                        '{"type":"turn.completed"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            _, _, _, _, _, complete = CodexRunner._parse_events(null_item)
            self.assertFalse(complete)

            # 4. Unclosed second turn after turn.completed -> incomplete
            unclosed_turn = p / "unclosed.jsonl"
            unclosed_turn.write_text(
                "\n".join(
                    [
                        '{"type":"thread.started"}',
                        '{"type":"turn.started"}',
                        '{"type":"turn.completed"}',
                        '{"type":"turn.started"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            _, _, _, _, _, complete = CodexRunner._parse_events(unclosed_turn)
            self.assertFalse(complete)

            # 4b. Unknown/missing/non-string event types with embedded command/tool -> incomplete AND evidence salvaged!
            for bad_type in ("item.start", None, "", 99):
                ev_file = p / f"bad_type_{bad_type}.jsonl"
                ev_file.write_text(
                    "\n".join(
                        [
                            '{"type":"thread.started"}',
                            '{"type":"turn.started"}',
                            json.dumps({"type": bad_type, "item": {"id": "c9", "type": "command_execution", "command": "cat secret.txt"}}),
                            json.dumps({"type": bad_type, "item": {"id": "m9", "type": "mcp_tool_call", "server": "docs", "tool": "read"}}),
                            '{"type":"turn.completed"}',
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                cmds, tools, _, _, _, complete = CodexRunner._parse_events(ev_file)
                self.assertFalse(complete, f"Expected incomplete for type={bad_type!r}")
                self.assertEqual(cmds, ["cat secret.txt"], f"Lost command for type={bad_type!r}")
                self.assertEqual(tools, ["mcp_tool_call:docs/read"], f"Lost tool for type={bad_type!r}")

            # 4c. Out-of-order thread.started after turn.completed, and nested turn.started -> incomplete
            bad_order = p / "bad_order.jsonl"
            bad_order.write_text(
                "\n".join(
                    [
                        '{"type":"turn.started"}',
                        '{"type":"turn.completed"}',
                        '{"type":"thread.started"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            _, _, _, _, _, complete = CodexRunner._parse_events(bad_order)
            self.assertFalse(complete)

            nested_turns = p / "nested_turns.jsonl"
            nested_turns.write_text(
                "\n".join(
                    [
                        '{"type":"thread.started"}',
                        '{"type":"turn.started"}',
                        '{"type":"turn.started"}',
                        '{"type":"turn.completed"}',
                        '{"type":"turn.completed"}',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            _, _, _, _, _, complete = CodexRunner._parse_events(nested_turns)
            self.assertFalse(complete)

            # 5. Uncompleted item.started shell command -> incomplete stream BUT command STILL captured & audited!
            started_only = p / "started.jsonl"
            started_only.write_text(
                json.dumps({"type": "item.started", "item": {"id": "c1", "type": "command_execution", "command": "ls -la"}}) + "\n",
                encoding="utf-8",
            )
            cmds, _, _, _, _, complete = CodexRunner._parse_events(started_only)
            self.assertFalse(complete)
            self.assertEqual(cmds, ["ls -la"])
            report = IsolationAuditor(repo).audit(
                (StageTrace("cleanslate", "codex", "m", str(blank), 1.0, tuple(cmds), "out.txt", command_observation="not_observed"),)
            )
            self.assertFalse(report.passed)
            self.assertEqual(report.telemetry_coverage, "partial")

            # 6. Complete stream containing MCP external tool call -> captured AND fails blind stage isolation!
            mcp_log = p / "mcp.jsonl"
            mcp_log.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "thread.started", "model": "gpt-test"}),
                        json.dumps({"type": "turn.started"}),
                        json.dumps({"type": "item.completed", "item": {"id": "m1", "type": "mcp_tool_call", "server": "docs", "tool": "search"}}),
                        json.dumps({"type": "turn.completed"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            cmds, tools, _, _, _, complete = CodexRunner._parse_events(mcp_log)
            self.assertTrue(complete)
            self.assertEqual(cmds, [])
            self.assertEqual(tools, ["mcp_tool_call:docs/search"])
            mcp_trace = StageTrace(
                "cleanslate",
                "codex",
                "m",
                str(blank),
                1.0,
                tuple(cmds),
                "out.txt",
                command_observation="observed",
                tool_calls_observed=tuple(tools),
            )
            self.assertIn("external_tools=1", format_command_observation(mcp_trace))
            mcp_audit = IsolationAuditor(repo).audit((mcp_trace,))
            self.assertFalse(mcp_audit.passed)
            self.assertTrue(any("external tool call" in v for v in mcp_audit.violations))

            # 7. Real-style healthy stream (including benign config warning item.completed:error) -> complete & clean!
            ok_log = p / "ok.jsonl"
            ok_log.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "thread.started", "model": "gpt-test"}),
                        json.dumps({"type": "item.completed", "item": {"id": "item_0", "type": "error", "message": "deprecation notice"}}),
                        json.dumps({"type": "turn.started"}),
                        json.dumps({"type": "item.started", "item": {"id": "c1", "type": "command_execution", "command": "rg foo ."}}),
                        json.dumps({"type": "item.completed", "item": {"id": "c1", "type": "command_execution", "command": "rg foo ."}}),
                        json.dumps({"type": "turn.completed"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            cmds, tools, _, _, model, complete = CodexRunner._parse_events(ok_log)
            self.assertTrue(complete)
            self.assertEqual(cmds, ["rg foo ."])
            self.assertEqual(tools, [])
            self.assertEqual(model, "gpt-test")

    def test_detects_command_leak_in_blind_stage_and_memory_leak_in_repo_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            blank = Path(tmp) / "blank"
            repo.mkdir()
            blank.mkdir()
            traces = (
                StageTrace("xray", "codex", "m", str(repo), 1.0, ("cat ~/.codex/memories/MEMORY.md",), "1.txt", command_observation="observed"),
                StageTrace("cleanslate", "codex", "m", str(blank), 1.0, ("ls -la",), "2.txt", command_observation="observed"),
                StageTrace("blind_court", "codex", "m", str(repo), 1.0, (), "3.txt", command_observation="observed"),
            )
            report = IsolationAuditor(repo).audit(traces)
            self.assertFalse(report.passed)
            self.assertEqual(len(report.violations), 3)


if __name__ == "__main__":
    unittest.main()
