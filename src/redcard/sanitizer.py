"""Automated de-identification sanitizer and post-run isolation auditor."""

from __future__ import annotations

from pathlib import Path
import re

from .models import (
    IsolationAuditReport,
    MechanismCandidate,
    PhysicalActionCost,
    SanitizationReport,
    StageTrace,
    XRayArtifact,
)

__all__ = [
    "IsolationAuditor",
    "LeakSanitizer",
    "SanitizedPayloads",
]

_FILE_PATH_RE = re.compile(
    r"(?<![\w.-])(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|jsx|rs|go|java|kt|sql|md|toml|yaml|yml|json)(?::\d+(?:-\d+)?)?",
)
_BARE_FILE_RE = re.compile(
    r"\b[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|jsx|rs|go|java|kt|sql|toml)(?::\d+(?:-\d+)?)?\b",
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


class SanitizedPayloads:
    """De-identified views of Stage 1 output safe to hand to blank Stages 2 and 3."""

    def __init__(
        self,
        *,
        deployment_premises: tuple[str, ...],
        business_goals: tuple[str, ...],
        architecture_plain: str,
        physical_bill: tuple[PhysicalActionCost, ...],
        mechanisms_plain: tuple[tuple[str, str], ...],
        failure_chain_plain: str,
        report: SanitizationReport,
    ) -> None:
        self.deployment_premises = deployment_premises
        self.business_goals = business_goals
        self.architecture_plain = architecture_plain
        self.physical_bill = physical_bill
        self.mechanisms_plain = mechanisms_plain
        self.failure_chain_plain = failure_chain_plain
        self.report = report


class LeakSanitizer:
    """Strips file paths, repo names, and status-biasing wording before blind stages."""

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
            xray.current_architecture_plain,
            "current_architecture_plain",
            neutralize_status=True,
        )
        failure_plain = clean_text(
            xray.failure_chain_plain,
            "failure_chain_plain",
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

        # Check for suspicious technical terms inside pure business goals
        tech_goal_re = re.compile(r"\b(?:RPC|SQL|Postgres|PostgreSQL|SQLite|Redis|Kafka|outbox|revision|table)\b", re.I)
        for i, goal in enumerate(goals):
            m = tech_goal_re.search(goal)
            if m:
                warnings.append(
                    f"business_goals[{i}] still mentions technical term '{m.group(0)}'; "
                    "consider reviewing Stage 1 goals with --pause-after-xray."
                )

        return SanitizedPayloads(
            deployment_premises=premises,
            business_goals=goals,
            architecture_plain=arch_plain,
            physical_bill=tuple(clean_bill),
            mechanisms_plain=tuple(clean_mechs),
            failure_chain_plain=failure_plain,
            report=SanitizationReport(
                replaced_items=tuple(replacements),
                warnings=tuple(warnings),
            ),
        )


class IsolationAuditor:
    """Verifies physical isolation and anti-leakage guarantees across all 4 stages."""

    def __init__(self, repo_root: Path) -> None:
        self._repo_root = repo_root.resolve()

    def audit(self, traces: tuple[StageTrace, ...]) -> IsolationAuditReport:
        checks: list[str] = []
        violations: list[str] = []

        for trace in traces:
            stage = trace.stage
            cwd_path = Path(trace.cwd).resolve()

            if stage in ("cleanslate", "blind_court"):
                if cwd_path == self._repo_root or self._repo_root in cwd_path.parents or cwd_path in self._repo_root.parents:
                    violations.append(
                        f"[{stage}] CWD ({cwd_path}) overlaps target repo ({self._repo_root}); "
                        "blank stages must run in an isolated empty directory."
                    )
                else:
                    checks.append(f"[{stage}] ran in isolated empty directory outside target repo")

                if trace.commands_executed:
                    violations.append(
                        f"[{stage}] executed {len(trace.commands_executed)} shell command(s) "
                        "in a zero-tool blind stage."
                    )
                else:
                    checks.append(f"[{stage}] executed 0 shell commands / 0 file reads")

            elif stage in ("xray", "verify"):
                bad_cmds = self._find_external_access(trace.commands_executed)
                if bad_cmds:
                    violations.append(
                        f"[{stage}] accessed forbidden external paths in {len(bad_cmds)} command(s): "
                        + "; ".join(bad_cmds[:3])
                    )
                else:
                    checks.append(
                        f"[{stage}] read-only repo inspection ({len(trace.commands_executed)} command(s), 0 external memory leaks)"
                    )

        return IsolationAuditReport(
            passed=len(violations) == 0,
            checks=tuple(checks),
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
