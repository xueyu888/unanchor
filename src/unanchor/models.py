"""Core immutable data models, strict validation, and JSON Schemas for the 4-stage pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "AuditConfig",
    "AuditResult",
    "BlindCourtArtifact",
    "BlindMapping",
    "CleanSlateArtifact",
    "IsolationAuditReport",
    "MechanismCandidate",
    "MechanismVerdict",
    "PhysicalActionCost",
    "RegressionAssertion",
    "SanitizationReport",
    "StageTrace",
    "StateClassification",
    "VerifiedMechanismDecision",
    "VerifyArtifact",
    "XRayArtifact",
    "BLIND_COURT_SCHEMA",
    "CLEANSLATE_SCHEMA",
    "VERIFY_SCHEMA",
    "XRAY_SCHEMA",
    "format_command_observation",
]

_ALL_COST_BASES: tuple[str, ...] = ("measured", "inferred", "estimated", "unknown")
_CLEANSLATE_COST_BASES: tuple[str, ...] = ("estimated", "unknown")
_STATE_TIERS: tuple[str, ...] = ("durable_fact", "ephemeral_best_effort", "derived_view")
_CARDS: tuple[str, ...] = ("red", "yellow", "keep")
_WINNERS: tuple[str, ...] = ("Option A", "Option B", "tie")
_FINAL_DECISIONS: tuple[str, ...] = ("delete", "simplify", "keep", "defer")
_COMMAND_OBSERVATIONS: tuple[str, ...] = (
    "observed",
    "disabled_by_cli",
    "builtin_tools_disabled",
    "not_observed",
)


def _opt_nonneg_int(val: Any, field_name: str) -> int | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"{field_name} must be a non-negative integer or null, got {val!r}")
    return val


def _require_nonempty_str(val: Any, field_name: str) -> str:
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"{field_name} must be a non-empty string, got {val!r}")
    return val.strip()


def _require_str(val: Any, field_name: str) -> str:
    if not isinstance(val, str):
        raise ValueError(f"{field_name} must be a string, got {val!r}")
    return val


def _require_enum(val: Any, allowed: tuple[str, ...], field_name: str) -> str:
    if not isinstance(val, str) or val not in allowed:
        raise ValueError(f"{field_name} must be one of {allowed}, got {val!r}")
    return val


def _require_str_list(val: Any, field_name: str, *, min_items: int = 0) -> tuple[str, ...]:
    if not isinstance(val, list):
        raise ValueError(f"{field_name} must be a list, got {type(val).__name__}")
    items = tuple(_require_nonempty_str(x, f"{field_name}[{i}]") for i, x in enumerate(val))
    if len(items) < min_items:
        raise ValueError(f"{field_name} must contain at least {min_items} item(s)")
    return items


@dataclass(frozen=True)
class PhysicalActionCost:
    action: str
    db_reads: int | None
    db_writes: int | None
    tables_touched: int | None
    cross_process_rpcs: int | None
    global_version_bumps: int | None
    cost_basis: str  # measured | inferred | estimated | unknown
    plain_summary: str

    def __post_init__(self) -> None:
        _require_nonempty_str(self.action, "PhysicalActionCost.action")
        _opt_nonneg_int(self.db_reads, "PhysicalActionCost.db_reads")
        _opt_nonneg_int(self.db_writes, "PhysicalActionCost.db_writes")
        _opt_nonneg_int(self.tables_touched, "PhysicalActionCost.tables_touched")
        _opt_nonneg_int(self.cross_process_rpcs, "PhysicalActionCost.cross_process_rpcs")
        _opt_nonneg_int(self.global_version_bumps, "PhysicalActionCost.global_version_bumps")
        _require_enum(self.cost_basis, _ALL_COST_BASES, "PhysicalActionCost.cost_basis")
        _require_nonempty_str(self.plain_summary, "PhysicalActionCost.plain_summary")

    @classmethod
    def from_dict(
        cls,
        item: Any,
        *,
        allowed_bases: tuple[str, ...],
        field_prefix: str,
    ) -> PhysicalActionCost:
        if not isinstance(item, dict):
            raise ValueError(f"{field_prefix} must be an object")
        return cls(
            action=_require_nonempty_str(item.get("action"), f"{field_prefix}.action"),
            db_reads=_opt_nonneg_int(item.get("db_reads"), f"{field_prefix}.db_reads"),
            db_writes=_opt_nonneg_int(item.get("db_writes"), f"{field_prefix}.db_writes"),
            tables_touched=_opt_nonneg_int(item.get("tables_touched"), f"{field_prefix}.tables_touched"),
            cross_process_rpcs=_opt_nonneg_int(item.get("cross_process_rpcs"), f"{field_prefix}.cross_process_rpcs"),
            global_version_bumps=_opt_nonneg_int(
                item.get("global_version_bumps"), f"{field_prefix}.global_version_bumps"
            ),
            cost_basis=_require_enum(item.get("cost_basis"), allowed_bases, f"{field_prefix}.cost_basis"),
            plain_summary=_require_nonempty_str(item.get("plain_summary"), f"{field_prefix}.plain_summary"),
        )


@dataclass(frozen=True)
class MechanismCandidate:
    mechanism_id: str
    plain_description: str
    repo_evidence: str


@dataclass(frozen=True)
class XRayArtifact:
    deployment_premises: tuple[str, ...]
    business_goals: tuple[str, ...]
    architecture_summary_plain: str
    physical_bill: tuple[PhysicalActionCost, ...]
    mechanisms: tuple[MechanismCandidate, ...]
    risk_and_failure_profile_plain: str
    repo_notes: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> XRayArtifact:
        if not isinstance(data, dict):
            raise ValueError("XRayArtifact payload must be a JSON object")
        raw_bill = data.get("physical_bill")
        if not isinstance(raw_bill, list) or not raw_bill:
            raise ValueError("xray.physical_bill must be a non-empty list")
        bill = tuple(
            PhysicalActionCost.from_dict(
                item, allowed_bases=_ALL_COST_BASES, field_prefix=f"xray.physical_bill[{i}]"
            )
            for i, item in enumerate(raw_bill)
        )

        raw_mechs = data.get("mechanisms")
        if not isinstance(raw_mechs, list) or not raw_mechs:
            raise ValueError("xray.mechanisms must be a non-empty list")
        seen_ids: set[str] = set()
        mechanisms: list[MechanismCandidate] = []
        for i, item in enumerate(raw_mechs):
            if not isinstance(item, dict):
                raise ValueError(f"xray.mechanisms[{i}] must be an object")
            mid = _require_nonempty_str(item.get("mechanism_id"), f"xray.mechanisms[{i}].mechanism_id")
            if mid in seen_ids:
                raise ValueError(f"Duplicate mechanism_id in Stage 1 X-Ray: {mid!r}")
            seen_ids.add(mid)
            mechanisms.append(
                MechanismCandidate(
                    mechanism_id=mid,
                    plain_description=_require_nonempty_str(
                        item.get("plain_description"), f"xray.mechanisms[{i}].plain_description"
                    ),
                    repo_evidence=_require_nonempty_str(
                        item.get("repo_evidence"), f"xray.mechanisms[{i}].repo_evidence"
                    ),
                )
            )

        return cls(
            deployment_premises=_require_str_list(data.get("deployment_premises"), "xray.deployment_premises", min_items=1),
            business_goals=_require_str_list(data.get("business_goals"), "xray.business_goals", min_items=1),
            architecture_summary_plain=_require_nonempty_str(
                data.get("architecture_summary_plain"), "xray.architecture_summary_plain"
            ),
            physical_bill=bill,
            mechanisms=tuple(mechanisms),
            risk_and_failure_profile_plain=_require_nonempty_str(
                data.get("risk_and_failure_profile_plain"), "xray.risk_and_failure_profile_plain"
            ),
            repo_notes=_require_str(data.get("repo_notes", ""), "xray.repo_notes"),
        )


@dataclass(frozen=True)
class StateClassification:
    state_name: str
    tier: str  # durable_fact | ephemeral_best_effort | derived_view
    rationale: str


@dataclass(frozen=True)
class CleanSlateArtifact:
    architecture_summary_plain: str
    state_classification: tuple[StateClassification, ...]
    minimal_physical_bill: tuple[PhysicalActionCost, ...]
    risk_and_failure_profile_plain: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CleanSlateArtifact:
        if not isinstance(data, dict):
            raise ValueError("CleanSlateArtifact payload must be a JSON object")
        raw_states = data.get("state_classification")
        if not isinstance(raw_states, list) or not raw_states:
            raise ValueError("cleanslate.state_classification must be a non-empty list")
        states = tuple(
            StateClassification(
                state_name=_require_nonempty_str(
                    item.get("state_name") if isinstance(item, dict) else None,
                    f"cleanslate.state_classification[{i}].state_name",
                ),
                tier=_require_enum(
                    item.get("tier") if isinstance(item, dict) else None,
                    _STATE_TIERS,
                    f"cleanslate.state_classification[{i}].tier",
                ),
                rationale=_require_nonempty_str(
                    item.get("rationale") if isinstance(item, dict) else None,
                    f"cleanslate.state_classification[{i}].rationale",
                ),
            )
            for i, item in enumerate(raw_states)
        )

        raw_bill = data.get("minimal_physical_bill")
        if not isinstance(raw_bill, list) or not raw_bill:
            raise ValueError("cleanslate.minimal_physical_bill must be a non-empty list")
        bill = tuple(
            PhysicalActionCost.from_dict(
                item,
                allowed_bases=_CLEANSLATE_COST_BASES,
                field_prefix=f"cleanslate.minimal_physical_bill[{i}]",
            )
            for i, item in enumerate(raw_bill)
        )

        return cls(
            architecture_summary_plain=_require_nonempty_str(
                data.get("architecture_summary_plain"), "cleanslate.architecture_summary_plain"
            ),
            state_classification=states,
            minimal_physical_bill=bill,
            risk_and_failure_profile_plain=_require_nonempty_str(
                data.get("risk_and_failure_profile_plain"), "cleanslate.risk_and_failure_profile_plain"
            ),
        )


@dataclass(frozen=True)
class MechanismVerdict:
    mechanism_id: str
    card: str  # red | yellow | keep
    reason: str
    reconsider_if: str


@dataclass(frozen=True)
class BlindCourtArtifact:
    winner: str  # Option A | Option B | tie
    summary: str
    mechanism_verdicts: tuple[MechanismVerdict, ...]
    verification_questions: tuple[str, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BlindCourtArtifact:
        if not isinstance(data, dict):
            raise ValueError("BlindCourtArtifact payload must be a JSON object")
        raw_verdicts = data.get("mechanism_verdicts")
        if not isinstance(raw_verdicts, list) or not raw_verdicts:
            raise ValueError("blind_court.mechanism_verdicts must be a non-empty list")
        seen_ids: set[str] = set()
        verdicts: list[MechanismVerdict] = []
        for i, item in enumerate(raw_verdicts):
            if not isinstance(item, dict):
                raise ValueError(f"blind_court.mechanism_verdicts[{i}] must be an object")
            mid = _require_nonempty_str(
                item.get("mechanism_id"), f"blind_court.mechanism_verdicts[{i}].mechanism_id"
            )
            if mid in seen_ids:
                raise ValueError(f"Duplicate mechanism_id in Stage 3 verdicts: {mid!r}")
            seen_ids.add(mid)
            verdicts.append(
                MechanismVerdict(
                    mechanism_id=mid,
                    card=_require_enum(
                        item.get("card"), _CARDS, f"blind_court.mechanism_verdicts[{i}].card"
                    ),
                    reason=_require_nonempty_str(
                        item.get("reason"), f"blind_court.mechanism_verdicts[{i}].reason"
                    ),
                    reconsider_if=_require_nonempty_str(
                        item.get("reconsider_if"), f"blind_court.mechanism_verdicts[{i}].reconsider_if"
                    ),
                )
            )
        return cls(
            winner=_require_enum(data.get("winner"), _WINNERS, "blind_court.winner"),
            summary=_require_nonempty_str(data.get("summary"), "blind_court.summary"),
            mechanism_verdicts=tuple(verdicts),
            verification_questions=_require_str_list(
                data.get("verification_questions"), "blind_court.verification_questions", min_items=1
            ),
        )

    def validate_against_xray(self, xray: XRayArtifact) -> None:
        expected = [m.mechanism_id for m in xray.mechanisms]
        actual = [v.mechanism_id for v in self.mechanism_verdicts]
        if set(actual) != set(expected):
            missing = [m for m in expected if m not in set(actual)]
            extra = [m for m in actual if m not in set(expected)]
            raise ValueError(
                f"Stage 3 mechanism_verdicts do not match Stage 1 mechanisms "
                f"(missing={missing}, extra={extra})"
            )


@dataclass(frozen=True)
class BlindMapping:
    option_a: str  # "current" | "cleanslate"
    option_b: str  # "current" | "cleanslate"

    def unblind_winner(self, winner: str) -> str:
        if winner == "Option A":
            return self.option_a
        if winner == "Option B":
            return self.option_b
        return "tie"


@dataclass(frozen=True)
class VerifiedMechanismDecision:
    mechanism_id: str
    blind_card: str  # Sourced exclusively from Stage 3 BlindCourtArtifact
    final_decision: str  # delete | simplify | keep | defer
    evidence: str
    reconsider_if: str


@dataclass(frozen=True)
class RegressionAssertion:
    id: str
    assertion: str
    business_basis: str


@dataclass(frozen=True)
class VerifyArtifact:
    executive_summary: str
    decisions: tuple[VerifiedMechanismDecision, ...]
    minimal_refactor_plan: tuple[str, ...]
    deletion_list: tuple[str, ...]
    deferred_items: tuple[str, ...]
    regression_assertions: tuple[RegressionAssertion, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, blind_court: BlindCourtArtifact) -> VerifyArtifact:
        """Parse Stage 4 output while enforcing Stage 3 as the immutable single source of truth for blind_card."""
        if not isinstance(data, dict):
            raise ValueError("VerifyArtifact payload must be a JSON object")
        blind_cards = {v.mechanism_id: v.card for v in blind_court.mechanism_verdicts}
        ordered_ids = [v.mechanism_id for v in blind_court.mechanism_verdicts]

        raw_decisions = data.get("decisions")
        if not isinstance(raw_decisions, list) or not raw_decisions:
            raise ValueError("verify.decisions must be a non-empty list")

        by_id: dict[str, VerifiedMechanismDecision] = {}
        for i, item in enumerate(raw_decisions):
            if not isinstance(item, dict):
                raise ValueError(f"verify.decisions[{i}] must be an object")
            mid = _require_nonempty_str(item.get("mechanism_id"), f"verify.decisions[{i}].mechanism_id")
            if mid in by_id:
                raise ValueError(f"Duplicate mechanism_id in Stage 4 decisions: {mid!r}")
            if mid not in blind_cards:
                raise ValueError(f"Stage 4 returned unknown mechanism_id not present in Stage 3: {mid!r}")
            by_id[mid] = VerifiedMechanismDecision(
                mechanism_id=mid,
                blind_card=blind_cards[mid],  # Immutable upstream fact; Stage 4 cannot rewrite history
                final_decision=_require_enum(
                    item.get("final_decision"), _FINAL_DECISIONS, f"verify.decisions[{i}].final_decision"
                ),
                evidence=_require_nonempty_str(item.get("evidence"), f"verify.decisions[{i}].evidence"),
                reconsider_if=_require_nonempty_str(
                    item.get("reconsider_if"), f"verify.decisions[{i}].reconsider_if"
                ),
            )

        missing = [mid for mid in ordered_ids if mid not in by_id]
        if missing:
            raise ValueError(f"Stage 4 verify.decisions omitted mechanism(s) from Stage 1/3: {missing}")

        raw_assertions = data.get("regression_assertions")
        if not isinstance(raw_assertions, list) or not raw_assertions:
            raise ValueError("verify.regression_assertions must be a non-empty list")
        assertions = tuple(
            RegressionAssertion(
                id=_require_nonempty_str(
                    item.get("id") if isinstance(item, dict) else None,
                    f"verify.regression_assertions[{i}].id",
                ),
                assertion=_require_nonempty_str(
                    item.get("assertion") if isinstance(item, dict) else None,
                    f"verify.regression_assertions[{i}].assertion",
                ),
                business_basis=_require_nonempty_str(
                    item.get("business_basis") if isinstance(item, dict) else None,
                    f"verify.regression_assertions[{i}].business_basis",
                ),
            )
            for i, item in enumerate(raw_assertions)
        )

        return cls(
            executive_summary=_require_nonempty_str(data.get("executive_summary"), "verify.executive_summary"),
            decisions=tuple(by_id[mid] for mid in ordered_ids),
            minimal_refactor_plan=_require_str_list(
                data.get("minimal_refactor_plan"), "verify.minimal_refactor_plan", min_items=1
            ),
            deletion_list=_require_str_list(data.get("deletion_list"), "verify.deletion_list", min_items=0),
            deferred_items=_require_str_list(data.get("deferred_items"), "verify.deferred_items", min_items=0),
            regression_assertions=assertions,
        )


@dataclass(frozen=True)
class StageTrace:
    stage: str
    runner: str
    model: str
    cwd: str
    duration_sec: float
    commands_executed: tuple[str, ...]
    raw_output_file: str
    raw_events_file: str | None = None
    command_observation: str = "not_observed"  # observed | disabled_by_cli | builtin_tools_disabled | not_observed
    tool_calls_observed: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.command_observation not in _COMMAND_OBSERVATIONS:
            raise ValueError(
                f"StageTrace.command_observation must be one of {_COMMAND_OBSERVATIONS}, "
                f"got {self.command_observation!r}"
            )


def format_command_observation(trace: StageTrace) -> str:
    """Single source of truth for displaying runner tool/command telemetry across CLI, JSON, and Markdown."""
    obs = trace.command_observation
    cmds = len(trace.commands_executed)
    tools = len(trace.tool_calls_observed)
    tool_suffix = f", external_tools={tools}" if tools > 0 else ""

    if obs == "observed":
        return f"commands={cmds}{tool_suffix}"
    if obs == "disabled_by_cli":
        if cmds > 0 or tools > 0:
            return f"tools=disabled, commands={cmds}{tool_suffix}"
        return "tools=disabled (0 exposed)"
    if obs == "builtin_tools_disabled":
        parts = ["tools=builtin_disabled"]
        parts.append(f"commands>={cmds}" if cmds > 0 else "commands=not_observed")
        if tools > 0:
            parts.append(f"external_tools>={tools}")
        return ", ".join(parts)

    parts = []
    if cmds > 0:
        parts.append(f"commands>={cmds}")
    else:
        parts.append("commands=not_observed")
    if tools > 0:
        parts.append(f"external_tools>={tools}")
    if cmds > 0 or tools > 0:
        return ", ".join(parts) + " (partial telemetry)"
    return "commands=not_observed"


@dataclass(frozen=True)
class SanitizationReport:
    replaced_items: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class IsolationAuditReport:
    passed: bool
    telemetry_coverage: str  # full | partial
    checks: tuple[str, ...]
    warnings: tuple[str, ...]
    violations: tuple[str, ...]


@dataclass(frozen=True)
class AuditConfig:
    repo_path: Path
    issue: str
    output_dir: Path
    repo_runner: str = "codex"
    blind_runner: str = "codex"
    repo_model: str | None = None
    blind_model: str | None = None
    repo_effort: str = "high"
    blind_effort: str = "medium"
    language: str = "auto"  # auto | en | zh
    timeout_sec: int = 600
    strict_isolation: bool = True
    pause_after_xray: bool = False
    goals_confirmed: bool = False


@dataclass(frozen=True)
class AuditResult:
    run_dir: Path
    report_path: Path
    xray: XRayArtifact
    cleanslate: CleanSlateArtifact
    blind_court: BlindCourtArtifact
    blind_mapping: BlindMapping
    verify: VerifyArtifact
    sanitization: SanitizationReport
    isolation: IsolationAuditReport
    traces: tuple[StageTrace, ...] = field(default_factory=tuple)

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "run_dir": str(self.run_dir),
            "report_path": str(self.report_path),
            "unblinded_winner": self.blind_mapping.unblind_winner(self.blind_court.winner),
            "blind_mapping": asdict(self.blind_mapping),
            "isolation_passed": self.isolation.passed,
            "telemetry_coverage": self.isolation.telemetry_coverage,
            "isolation_warnings": list(self.isolation.warnings),
            "isolation_violations": list(self.isolation.violations),
            "sanitization_replacements": len(self.sanitization.replaced_items),
            "stage_durations_sec": {t.stage: t.duration_sec for t in self.traces},
            "stage_command_observation": {t.stage: format_command_observation(t) for t in self.traces},
        }


_OPT_NONNEG_INT: dict[str, Any] = {"type": ["integer", "null"], "minimum": 0}
_NONEMPTY_STR: dict[str, Any] = {"type": "string", "minLength": 1}


def _bill_item_schema(allowed_bases: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "action",
            "db_reads",
            "db_writes",
            "tables_touched",
            "cross_process_rpcs",
            "global_version_bumps",
            "cost_basis",
            "plain_summary",
        ],
        "properties": {
            "action": _NONEMPTY_STR,
            "db_reads": _OPT_NONNEG_INT,
            "db_writes": _OPT_NONNEG_INT,
            "tables_touched": _OPT_NONNEG_INT,
            "cross_process_rpcs": _OPT_NONNEG_INT,
            "global_version_bumps": _OPT_NONNEG_INT,
            "cost_basis": {"type": "string", "enum": allowed_bases},
            "plain_summary": _NONEMPTY_STR,
        },
    }


_XRAY_BILL_ITEM_SCHEMA = _bill_item_schema(list(_ALL_COST_BASES))
_CLEANSLATE_BILL_ITEM_SCHEMA = _bill_item_schema(list(_CLEANSLATE_COST_BASES))

XRAY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "deployment_premises",
        "business_goals",
        "architecture_summary_plain",
        "physical_bill",
        "mechanisms",
        "risk_and_failure_profile_plain",
        "repo_notes",
    ],
    "properties": {
        "deployment_premises": {"type": "array", "items": _NONEMPTY_STR, "minItems": 1},
        "business_goals": {"type": "array", "items": _NONEMPTY_STR, "minItems": 1},
        "architecture_summary_plain": _NONEMPTY_STR,
        "physical_bill": {"type": "array", "items": _XRAY_BILL_ITEM_SCHEMA, "minItems": 1},
        "mechanisms": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["mechanism_id", "plain_description", "repo_evidence"],
                "properties": {
                    "mechanism_id": _NONEMPTY_STR,
                    "plain_description": _NONEMPTY_STR,
                    "repo_evidence": _NONEMPTY_STR,
                },
            },
        },
        "risk_and_failure_profile_plain": _NONEMPTY_STR,
        "repo_notes": {"type": "string"},
    },
}

CLEANSLATE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "architecture_summary_plain",
        "state_classification",
        "minimal_physical_bill",
        "risk_and_failure_profile_plain",
    ],
    "properties": {
        "architecture_summary_plain": _NONEMPTY_STR,
        "state_classification": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["state_name", "tier", "rationale"],
                "properties": {
                    "state_name": _NONEMPTY_STR,
                    "tier": {"type": "string", "enum": list(_STATE_TIERS)},
                    "rationale": _NONEMPTY_STR,
                },
            },
        },
        "minimal_physical_bill": {"type": "array", "items": _CLEANSLATE_BILL_ITEM_SCHEMA, "minItems": 1},
        "risk_and_failure_profile_plain": _NONEMPTY_STR,
    },
}

BLIND_COURT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["winner", "summary", "mechanism_verdicts", "verification_questions"],
    "properties": {
        "winner": {"type": "string", "enum": list(_WINNERS)},
        "summary": _NONEMPTY_STR,
        "mechanism_verdicts": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["mechanism_id", "card", "reason", "reconsider_if"],
                "properties": {
                    "mechanism_id": _NONEMPTY_STR,
                    "card": {"type": "string", "enum": list(_CARDS)},
                    "reason": _NONEMPTY_STR,
                    "reconsider_if": _NONEMPTY_STR,
                },
            },
        },
        "verification_questions": {"type": "array", "items": _NONEMPTY_STR, "minItems": 1},
    },
}

VERIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "executive_summary",
        "decisions",
        "minimal_refactor_plan",
        "deletion_list",
        "deferred_items",
        "regression_assertions",
    ],
    "properties": {
        "executive_summary": _NONEMPTY_STR,
        "decisions": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["mechanism_id", "final_decision", "evidence", "reconsider_if"],
                "properties": {
                    "mechanism_id": _NONEMPTY_STR,
                    "final_decision": {"type": "string", "enum": list(_FINAL_DECISIONS)},
                    "evidence": _NONEMPTY_STR,
                    "reconsider_if": _NONEMPTY_STR,
                },
            },
        },
        "minimal_refactor_plan": {"type": "array", "items": _NONEMPTY_STR, "minItems": 1},
        "deletion_list": {"type": "array", "items": _NONEMPTY_STR},
        "deferred_items": {"type": "array", "items": _NONEMPTY_STR},
        "regression_assertions": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "assertion", "business_basis"],
                "properties": {
                    "id": _NONEMPTY_STR,
                    "assertion": _NONEMPTY_STR,
                    "business_basis": _NONEMPTY_STR,
                },
            },
        },
    },
}
