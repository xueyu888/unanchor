"""Core immutable data models and strict JSON Schemas for the 4-stage pipeline."""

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
    "SanitizationReport",
    "StageTrace",
    "StateClassification",
    "VerifyArtifact",
    "XRayArtifact",
    "BLIND_COURT_SCHEMA",
    "CLEANSLATE_SCHEMA",
    "VERIFY_SCHEMA",
    "XRAY_SCHEMA",
]


@dataclass(frozen=True)
class PhysicalActionCost:
    action: str
    db_reads: int
    db_writes: int
    tables_touched: int
    cross_process_rpcs: int
    global_version_bumps: int
    plain_summary: str


@dataclass(frozen=True)
class MechanismCandidate:
    mechanism_id: str
    plain_description: str
    repo_evidence: str


@dataclass(frozen=True)
class XRayArtifact:
    deployment_premises: tuple[str, ...]
    business_goals: tuple[str, ...]
    current_architecture_plain: str
    physical_bill: tuple[PhysicalActionCost, ...]
    mechanisms: tuple[MechanismCandidate, ...]
    failure_chain_plain: str
    repo_notes: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> XRayArtifact:
        return cls(
            deployment_premises=tuple(str(x) for x in data["deployment_premises"]),
            business_goals=tuple(str(x) for x in data["business_goals"]),
            current_architecture_plain=str(data["current_architecture_plain"]),
            physical_bill=tuple(
                PhysicalActionCost(
                    action=str(item["action"]),
                    db_reads=int(item["db_reads"]),
                    db_writes=int(item["db_writes"]),
                    tables_touched=int(item["tables_touched"]),
                    cross_process_rpcs=int(item["cross_process_rpcs"]),
                    global_version_bumps=int(item["global_version_bumps"]),
                    plain_summary=str(item["plain_summary"]),
                )
                for item in data["physical_bill"]
            ),
            mechanisms=tuple(
                MechanismCandidate(
                    mechanism_id=str(item["mechanism_id"]),
                    plain_description=str(item["plain_description"]),
                    repo_evidence=str(item["repo_evidence"]),
                )
                for item in data["mechanisms"]
            ),
            failure_chain_plain=str(data["failure_chain_plain"]),
            repo_notes=str(data.get("repo_notes", "")),
        )


@dataclass(frozen=True)
class StateClassification:
    state_name: str
    tier: str  # durable_fact | ephemeral_best_effort | derived_view
    rationale: str


@dataclass(frozen=True)
class CleanSlateArtifact:
    recommended_architecture_plain: str
    state_classification: tuple[StateClassification, ...]
    minimal_physical_bill: tuple[PhysicalActionCost, ...]
    known_risks: tuple[str, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CleanSlateArtifact:
        return cls(
            recommended_architecture_plain=str(data["recommended_architecture_plain"]),
            state_classification=tuple(
                StateClassification(
                    state_name=str(item["state_name"]),
                    tier=str(item["tier"]),
                    rationale=str(item["rationale"]),
                )
                for item in data["state_classification"]
            ),
            minimal_physical_bill=tuple(
                PhysicalActionCost(
                    action=str(item["action"]),
                    db_reads=int(item["db_reads"]),
                    db_writes=int(item["db_writes"]),
                    tables_touched=int(item["tables_touched"]),
                    cross_process_rpcs=int(item["cross_process_rpcs"]),
                    global_version_bumps=int(item["global_version_bumps"]),
                    plain_summary=str(item["plain_summary"]),
                )
                for item in data["minimal_physical_bill"]
            ),
            known_risks=tuple(str(x) for x in data["known_risks"]),
        )


@dataclass(frozen=True)
class MechanismVerdict:
    mechanism_id: str
    card: str  # red | yellow | keep
    reason: str


@dataclass(frozen=True)
class BlindCourtArtifact:
    winner: str  # Option A | Option B | tie
    summary: str
    mechanism_verdicts: tuple[MechanismVerdict, ...]
    verification_questions: tuple[str, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BlindCourtArtifact:
        return cls(
            winner=str(data["winner"]),
            summary=str(data["summary"]),
            mechanism_verdicts=tuple(
                MechanismVerdict(
                    mechanism_id=str(item["mechanism_id"]),
                    card=str(item["card"]),
                    reason=str(item["reason"]),
                )
                for item in data["mechanism_verdicts"]
            ),
            verification_questions=tuple(str(x) for x in data["verification_questions"]),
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
    blind_card: str
    final_decision: str  # delete | simplify | keep | defer
    evidence: str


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
    def from_dict(cls, data: dict[str, Any]) -> VerifyArtifact:
        return cls(
            executive_summary=str(data["executive_summary"]),
            decisions=tuple(
                VerifiedMechanismDecision(
                    mechanism_id=str(item["mechanism_id"]),
                    blind_card=str(item["blind_card"]),
                    final_decision=str(item["final_decision"]),
                    evidence=str(item["evidence"]),
                )
                for item in data["decisions"]
            ),
            minimal_refactor_plan=tuple(str(x) for x in data["minimal_refactor_plan"]),
            deletion_list=tuple(str(x) for x in data["deletion_list"]),
            deferred_items=tuple(str(x) for x in data["deferred_items"]),
            regression_assertions=tuple(
                RegressionAssertion(
                    id=str(item["id"]),
                    assertion=str(item["assertion"]),
                    business_basis=str(item["business_basis"]),
                )
                for item in data["regression_assertions"]
            ),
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


@dataclass(frozen=True)
class SanitizationReport:
    replaced_items: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class IsolationAuditReport:
    passed: bool
    checks: tuple[str, ...]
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
            "isolation_violations": list(self.isolation.violations),
            "sanitization_replacements": len(self.sanitization.replaced_items),
            "stage_durations_sec": {t.stage: t.duration_sec for t in self.traces},
        }


_PHYSICAL_BILL_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "action",
        "db_reads",
        "db_writes",
        "tables_touched",
        "cross_process_rpcs",
        "global_version_bumps",
        "plain_summary",
    ],
    "properties": {
        "action": {"type": "string"},
        "db_reads": {"type": "integer", "minimum": 0},
        "db_writes": {"type": "integer", "minimum": 0},
        "tables_touched": {"type": "integer", "minimum": 0},
        "cross_process_rpcs": {"type": "integer", "minimum": 0},
        "global_version_bumps": {"type": "integer", "minimum": 0},
        "plain_summary": {"type": "string"},
    },
}

XRAY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "deployment_premises",
        "business_goals",
        "current_architecture_plain",
        "physical_bill",
        "mechanisms",
        "failure_chain_plain",
        "repo_notes",
    ],
    "properties": {
        "deployment_premises": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "business_goals": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "current_architecture_plain": {"type": "string"},
        "physical_bill": {"type": "array", "items": _PHYSICAL_BILL_ITEM_SCHEMA, "minItems": 1},
        "mechanisms": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["mechanism_id", "plain_description", "repo_evidence"],
                "properties": {
                    "mechanism_id": {"type": "string"},
                    "plain_description": {"type": "string"},
                    "repo_evidence": {"type": "string"},
                },
            },
        },
        "failure_chain_plain": {"type": "string"},
        "repo_notes": {"type": "string"},
    },
}

CLEANSLATE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "recommended_architecture_plain",
        "state_classification",
        "minimal_physical_bill",
        "known_risks",
    ],
    "properties": {
        "recommended_architecture_plain": {"type": "string"},
        "state_classification": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["state_name", "tier", "rationale"],
                "properties": {
                    "state_name": {"type": "string"},
                    "tier": {
                        "type": "string",
                        "enum": ["durable_fact", "ephemeral_best_effort", "derived_view"],
                    },
                    "rationale": {"type": "string"},
                },
            },
        },
        "minimal_physical_bill": {"type": "array", "items": _PHYSICAL_BILL_ITEM_SCHEMA, "minItems": 1},
        "known_risks": {"type": "array", "items": {"type": "string"}, "minItems": 1},
    },
}

BLIND_COURT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["winner", "summary", "mechanism_verdicts", "verification_questions"],
    "properties": {
        "winner": {"type": "string", "enum": ["Option A", "Option B", "tie"]},
        "summary": {"type": "string"},
        "mechanism_verdicts": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["mechanism_id", "card", "reason"],
                "properties": {
                    "mechanism_id": {"type": "string"},
                    "card": {"type": "string", "enum": ["red", "yellow", "keep"]},
                    "reason": {"type": "string"},
                },
            },
        },
        "verification_questions": {"type": "array", "items": {"type": "string"}, "minItems": 1},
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
        "executive_summary": {"type": "string"},
        "decisions": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["mechanism_id", "blind_card", "final_decision", "evidence"],
                "properties": {
                    "mechanism_id": {"type": "string"},
                    "blind_card": {"type": "string", "enum": ["red", "yellow", "keep"]},
                    "final_decision": {
                        "type": "string",
                        "enum": ["delete", "simplify", "keep", "defer"],
                    },
                    "evidence": {"type": "string"},
                },
            },
        },
        "minimal_refactor_plan": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "deletion_list": {"type": "array", "items": {"type": "string"}},
        "deferred_items": {"type": "array", "items": {"type": "string"}},
        "regression_assertions": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "assertion", "business_basis"],
                "properties": {
                    "id": {"type": "string"},
                    "assertion": {"type": "string"},
                    "business_basis": {"type": "string"},
                },
            },
        },
    },
}
