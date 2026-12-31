"""Best-effort de-identification sanitizer and honest runner-execution auditor."""

from __future__ import annotations

from pathlib import Path
import re

from .models import (
    IsolationAuditReport,
    PhysicalActionCost,
    SanitizationReport,
    StageTrace,
    XRayArtifact,
)

__all__ = [
    "IsolationAuditor",
    "LeakSanitizer",
    "SanitizedPayloads",
    "paths_overlap",
]

_EXT_GROUP = r"(?:py|ts|tsx|js|jsx|rs|go|java|kt|cs|cpp|cc|c|h|hpp|rb|php|swift|sh|sql|md|txt|toml|yaml|yml|json|xml|ini|cfg)"

_FILE_PATH_RE = re.compile(
    rf"(?<![\w.-])(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.{_EXT_GROUP}(?::\d+(?:-\d+)?)?",
)
_BARE_FILE_RE = re.compile(
    rf"\b[A-Za-z0-9_.-]+\.{_EXT_GROUP}(?::\d+(?:-\d+)?)?\b",
)

_PROVENANCE_TAG_RE = re.compile(
    r"(?:\[\s*(?:measured|inferred|estimated|unknown)\s*\]|【\s*(?:实测|推导|估计|未知)\s*】)\s*",
    re.I,
)

_STATUS_BIAS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcurrent\s+(?:implementation|system|architecture|codebase|design)\b", re.I), "this design"),
    (re.compile(r"\bexisting\s+(?:implementation|system|architecture|codebase|design)\b", re.I), "this design"),
    (re.compile(r"\blegacy\s+(?:implementation|system|architecture|codebase|design)\b", re.I), "this design"),
    (re.compile(r"现有(?:系统|实现|架构|代码|方案)"), "该方案"),
    (re.compile(r"当前(?:系统|实现|架构|代码|现状)"), "该方案"),
    (re.compile(r"现状(?:实现|架构|方案)?"), "该方案"),
    (re.compile(r"旧(?:系统|实现|架构|代码|协议)"), "该方案"),
)

_FORBIDDEN_EXTERNAL_MARKERS: tuple[str, ...] = (
    ".codex/memories",
    ".claude/projects",
    ".gemini/antigravity/brain",
)


def paths_overlap(a: Path, b: Path) -> bool:
    """Return True if path `a` equals, contains, or is inside path `b`."""
    ra = a.resolve()
    rb = b.resolve()
    return ra == rb or rb in ra.parents or ra in rb.parents


class SanitizedPayloads:
    """De-identified views of Stage 1 output handed to fresh-context Stages 2 and 3."""

    def __init__(
        self,
        *,
        deployment_premises: tuple[str, ...],
        business_goals: tuple[str, ...],
        architecture_summary_plain: str,
        physical_bill: tuple[PhysicalActionCost, ...],
        mechanisms_plain: tuple[tuple[str, str], ...],
        risk_and_failure_profile_plain: str,
        report: SanitizationReport,
    ) -> None:
        self.deployment_premises = deployment_premises
        self.business_goals = business_goals
        self.architecture_summary_plain = architecture_summary_plain
        self.physical_bill = physical_bill
        self.mechanisms_plain = mechanisms_plain
        self.risk_and_failure_profile_plain = risk_and_failure_profile_plain
        self.report = report


class LeakSanitizer:
    """Best-effort regex scrubbing of file paths, repo names, provenance tags, and status-bias phrases."""

    def __init__(self, repo_root: Path) -> None:
        self._repo_root = repo_root.resolve()
        repo_name = self._repo_root.name.strip()
        self._repo_name_re = (
            re.compile(rf"\b{re.escape(repo_name)}\b", re.I)
            if len(repo_name) >= 3
            else None
        )
        self._abs_root_str = str(self._repo_root)

    def sanitize(self, xray: XRayArtifact) -> SanitizedPayloads:
        replacements: list[str] = []
        warnings: list[str] = []

        def clean_text(text: str, field_name: str, *, neutralize_status: bool) -> str:
            out = text
            if self._abs_root_str in out:
                out = out.replace(self._abs_root_str, "<repo>")
                replacements.append(f"{field_name}: stripped absolute repo path")

            if _FILE_PATH_RE.search(out):
                out = _FILE_PATH_RE.sub("<source-file>", out)
                replacements.append(f"{field_name}: stripped source file path")

            if _BARE_FILE_RE.search(out):
                out = _BARE_FILE_RE.sub("<source-file>", out)
                replacements.append(f"{field_name}: stripped bare filename")

            if self._repo_name_re and self._repo_name_re.search(out):
                out = self._repo_name_re.sub("<system>", out)
                replacements.append(f"{field_name}: masked repo name")

            if neutralize_status:
                if _PROVENANCE_TAG_RE.search(out):
                    out = _PROVENANCE_TAG_RE.sub("", out).strip() or "<redacted>"
                    replacements.append(f"{field_name}: stripped explicit provenance tag")
                for pat, repl in _STATUS_BIAS_PATTERNS:
                    if pat.search(out):
                        out = pat.sub(repl, out)
                        replacements.append(f"{field_name}: neutralized status-bias phrase")

            return out

        premises = tuple(
            clean_text(p, f"deployment_premises[{i}]", neutralize_status=True)
            for i, p in enumerate(xray.deployment_premises)
        )
        goals = tuple(
            clean_text(g, f"business_goals[{i}]", neutralize_status=True)
            for i, g in enumerate(xray.business_goals)
        )
        arch_plain = clean_text(
            xray.architecture_summary_plain,
            "architecture_summary_plain",
            neutralize_status=True,
        )
        risk_plain = clean_text(
            xray.risk_and_failure_profile_plain,
            "risk_and_failure_profile_plain",
            neutralize_status=True,
        )

        clean_bill: list[PhysicalActionCost] = []
        for i, item in enumerate(xray.physical_bill):
            clean_bill.append(
                PhysicalActionCost(
                    action=clean_text(item.action, f"physical_bill[{i}].action", neutralize_status=True),
                    db_reads=item.db_reads,
                    db_writes=item.db_writes,
                    tables_touched=item.tables_touched,
                    cross_process_rpcs=item.cross_process_rpcs,
                    global_version_bumps=item.global_version_bumps,
                    cost_basis=item.cost_basis,
                    plain_summary=clean_text(
                        item.plain_summary,
                        f"physical_bill[{i}].plain_summary",
                        neutralize_status=True,
                    ),
                )
            )

        clean_mechs: list[tuple[str, str]] = []
        for mech in xray.mechanisms:
            desc = clean_text(
                mech.plain_description,
                f"mechanisms[{mech.mechanism_id}].plain_description",
                neutralize_status=True,
            )
            clean_mechs.append((mech.mechanism_id, desc))

        tech_goal_re = re.compile(r"\b(?:RPC|SQL|Postgres|PostgreSQL|SQLite|Redis|Kafka|outbox|revision|table)\b", re.I)
        for i, goal in enumerate(goals):
            m = tech_goal_re.search(goal)
            if m:
                warnings.append(
                    f"business_goals[{i}] mentions technical term '{m.group(0)}'; "
                    "review Stage 1 goals with --pause-after-xray if unintended."
                )

        return SanitizedPayloads(
            deployment_premises=premises,
            business_goals=goals,
            architecture_summary_plain=arch_plain,
            physical_bill=tuple(clean_bill),
            mechanisms_plain=tuple(clean_mechs),
            risk_and_failure_profile_plain=risk_plain,
            report=SanitizationReport(
                replaced_items=tuple(replacements),
                warnings=tuple(warnings),
            ),
        )


class IsolationAuditor:
    """Audits runner working directories and observed command/tool telemetry honestly.

    Never presents missing, corrupt, or partial telemetry as verified zero commands/tools.
    """

    def __init__(self, repo_root: Path) -> None:
        self._repo_root = repo_root.resolve()

    def audit(
        self,
        traces: tuple[StageTrace, ...],
        *,
        extra_warnings: tuple[str, ...] = (),
    ) -> IsolationAuditReport:
        checks: list[str] = []
        warnings: list[str] = list(extra_warnings)
        violations: list[str] = []
        partial_telemetry = False

        for trace in traces:
            stage = trace.stage
            cwd_path = Path(trace.cwd).resolve()
            obs = trace.command_observation

            if stage in ("cleanslate", "blind_court"):
                if paths_overlap(cwd_path, self._repo_root):
                    violations.append(
                        f"[{stage}] CWD ({cwd_path}) overlaps target repo ({self._repo_root}); "
                        "fresh-context stages must run in an empty directory outside the repo."
                    )
                else:
                    checks.append(f"[{stage}] CWD isolated in empty temp directory outside target repo")

                # Always check captured shell commands AND non-shell external tool calls, even on partial logs.
                if trace.commands_executed:
                    violations.append(
                        f"[{stage}] runner executed {len(trace.commands_executed)} shell command(s) "
                        "during a zero-tool fresh-context stage."
                    )
                if trace.tool_calls_observed:
                    violations.append(
                        f"[{stage}] runner invoked {len(trace.tool_calls_observed)} external tool call(s) "
                        f"during a zero-tool fresh-context stage: {', '.join(trace.tool_calls_observed[:3])}"
                    )

                if obs == "disabled_by_cli":
                    checks.append(f"[{stage}] pure no-tool transport (0 tools exposed in request)")
                elif obs == "observed":
                    if not trace.commands_executed and not trace.tool_calls_observed:
                        checks.append(
                            f"[{stage}] complete telemetry observed: 0 shell commands, 0 external tool calls"
                        )
                elif obs == "builtin_tools_disabled":
                    partial_telemetry = True
                    warnings.append(
                        f"[{stage}] runner '{trace.runner}' disabled built-in tools (`--tools \"\"`), "
                        "but external MCP tools and shell telemetry are not observed; 0 tool calls is NOT verified."
                    )
                else:
                    partial_telemetry = True
                    warnings.append(
                        f"[{stage}] runner '{trace.runner}' did not produce complete telemetry "
                        "(command_observation=not_observed); 0 commands/tools is NOT verified."
                    )

            elif stage in ("xray", "verify"):
                bad_cmds = self._find_external_access(trace.commands_executed)
                if bad_cmds:
                    violations.append(
                        f"[{stage}] accessed forbidden external paths in {len(bad_cmds)} command(s): "
                        + "; ".join(bad_cmds[:3])
                    )

                if obs == "observed":
                    if not bad_cmds:
                        tool_note = (
                            f", {len(trace.tool_calls_observed)} external tool call(s)"
                            if trace.tool_calls_observed
                            else ""
                        )
                        checks.append(
                            f"[{stage}] complete telemetry observed ({len(trace.commands_executed)} shell command(s)"
                            f"{tool_note}, 0 matched external memory markers)"
                        )
                else:
                    partial_telemetry = True
                    warnings.append(
                        f"[{stage}] runner '{trace.runner}' did not produce complete telemetry "
                        f"(command_observation={obs}); external path access cannot be fully audited."
                    )

        return IsolationAuditReport(
            passed=len(violations) == 0,
            telemetry_coverage="partial" if partial_telemetry else "full",
            checks=tuple(checks),
            warnings=tuple(warnings),
            violations=tuple(violations),
        )

    def _find_external_access(self, commands: tuple[str, ...]) -> list[str]:
        hits: list[str] = []
        for cmd in commands:
            for marker in _FORBIDDEN_EXTERNAL_MARKERS:
                if marker in cmd:
                    hits.append(f"matched '{marker}' in: {cmd[:100]}")
                    break
        return hits
