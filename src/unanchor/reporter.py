"""Markdown report renderer with safe table escaping, unified telemetry formatting, and immutable Stage 3 cards."""

from __future__ import annotations

import re

from .models import AuditResult, PhysicalActionCost, format_command_observation

__all__ = ["render_markdown_report"]

_NEWLINE_RE = re.compile(r"\r\n|\r|\n")


def _esc_md(text: str) -> str:
    """Escape backslashes, pipes, and CR/LF/CRLF line breaks so model text never corrupts Markdown tables."""
    escaped = text.replace("\\", "\\\\").replace("|", r"\|")
    return _NEWLINE_RE.sub("<br>", escaped)


def _fmt_cell(val: int | None) -> str:
    return "Unknown" if val is None else str(val)


def _card_badge(card: str) -> str:
    return {"red": "🔴 RED", "yellow": "🟡 YELLOW", "keep": "🟢 KEEP"}.get(card, _esc_md(card))


def _basis_badge(basis: str) -> str:
    return {
        "measured": "`Measured`",
        "inferred": "`Inferred`",
        "estimated": "`Estimated`",
        "unknown": "`Unknown`",
    }.get(basis, f"`{_esc_md(basis)}`")


def _render_bill_table(bill: tuple[PhysicalActionCost, ...], *, lang: str) -> list[str]:
    lines: list[str] = []
    if lang == "zh":
        lines.append("| 原子动作 | 数据来源 | DB 读 | DB 写 | 涉及表 | 跨进程 RPC | 全局版本+1 | 物理过程 |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
    else:
        lines.append("| Atomic Action | Basis | DB Reads | DB Writes | Tables | Cross-Proc RPCs | Version Bumps | Mechanics |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for item in bill:
        lines.append(
            f"| {_esc_md(item.action)} | {_basis_badge(item.cost_basis)} | {_fmt_cell(item.db_reads)} | "
            f"{_fmt_cell(item.db_writes)} | {_fmt_cell(item.tables_touched)} | "
            f"{_fmt_cell(item.cross_process_rpcs)} | {_fmt_cell(item.global_version_bumps)} | "
            f"{_esc_md(item.plain_summary)} |"
        )
    return lines


def render_markdown_report(result: AuditResult, *, lang: str = "en") -> str:
    unblinded = result.blind_mapping.unblind_winner(result.blind_court.winner)
    if not result.isolation.passed:
        audit_badge = "❌ VIOLATION DETECTED"
    elif result.isolation.telemetry_coverage == "partial":
        audit_badge = "⚠️ PASSED (partial telemetry — see audit section)"
    else:
        audit_badge = "✅ PASSED (full command telemetry)"

    lines: list[str] = []
    if lang == "zh":
        lines.append("# Unanchor 四阶段架构审查报告")
        lines.append("")
        lines.append(f"- **执行环境与遥测审计**：`{audit_badge}`")
        lines.append(
            f"- **匿名比较揭盲结果**：匿名评审选出 `{result.blind_court.winner}` → 揭盲对应 **`{unblinded}`**"
            f"（随机映射：`Option A = {result.blind_mapping.option_a}`, `Option B = {result.blind_mapping.option_b}`）"
        )
        lines.append(f"- **尽力脱敏清洗**：共替换 `{len(result.sanitization.replaced_items)}` 处路径/仓库名/偏置词")
        lines.append("")
        lines.append("## 1. 最终执行摘要（回仓实证后）")
        lines.append("")
        lines.append(result.verify.executive_summary)
        lines.append("")
        lines.append("## 2. 逐动作物理账单（按数据来源诚实标注，不对异构动作盲目求和）")
        lines.append("")
        lines.append(
            "> 注：不同动作的发生频率不同（例如 1 次工具调用可能伴随多次进度更新），因此按原子动作分别列账。"
            "`Measured` 为模型运行本地脚本/追踪后自报的实测值（非 Unanchor 独立插桩采集）；`Inferred` 为源码静态推导；`Estimated` 为估计；`Unknown` 为未知。"
        )
        lines.append("")
        lines.append("### 现状逐动作账单（Stage 1 X 光）")
        lines.append("")
        lines.extend(_render_bill_table(result.xray.physical_bill, lang=lang))
        lines.append("")
        lines.append("### 独立推导方案逐动作账单（Stage 2 新上下文）")
        lines.append("")
        lines.extend(_render_bill_table(result.cleanslate.minimal_physical_bill, lang=lang))
        lines.append("")
        lines.append("### 状态生命周期分级（Stage 2）")
        lines.append("")
        lines.append("| 状态 | 分级 | 依据 |")
        lines.append("| --- | --- | --- |")
        for st in result.cleanslate.state_classification:
            lines.append(f"| {_esc_md(st.state_name)} | `{_esc_md(st.tier)}` | {_esc_md(st.rationale)} |")
        lines.append("")
        lines.append("## 3. 匿名初筛 → 回仓实证终裁（含撤销条件）")
        lines.append("")
        lines.append("| 机制 ID | 匿名初筛（Stage 3 原记录） | 回仓终裁 | 源码与契约举证 | 何时应撤销此裁决（Reconsider if） |")
        lines.append("| --- | --- | --- | --- | --- |")
        for dec in result.verify.decisions:
            lines.append(
                f"| `{_esc_md(dec.mechanism_id)}` | {_card_badge(dec.blind_card)} | **`{_esc_md(dec.final_decision)}`** | "
                f"{_esc_md(dec.evidence)} | {_esc_md(dec.reconsider_if)} |"
            )
        lines.append("")
        lines.append("## 4. 最小行动方案与删减清单")
        lines.append("")
        lines.append("### 改造步骤")
        for i, step in enumerate(result.verify.minimal_refactor_plan, 1):
            lines.append(f"{i}. {step}")
        lines.append("")
        lines.append("### 明确删除清单")
        if result.verify.deletion_list:
            for item in result.verify.deletion_list:
                lines.append(f"- {item}")
        else:
            lines.append("- （无明确删除项）")
        if result.verify.deferred_items:
            lines.append("")
            lines.append("### 暂留 / 后续独立评估项")
            for item in result.verify.deferred_items:
                lines.append(f"- {item}")
        lines.append("")
        lines.append("## 5. 带业务依据溯源的建议回归断言")
        lines.append("")
        lines.append("| 编号 | 建议行为断言 | 业务依据（业务变更时同步重审） |")
        lines.append("| --- | --- | --- |")
        for a in result.verify.regression_assertions:
            lines.append(f"| `{_esc_md(a.id)}` | {_esc_md(a.assertion)} | {_esc_md(a.business_basis)} |")
        lines.append("")
        lines.append("## 6. 运行环境与命令遥测审计")
        lines.append("")
        for chk in result.isolation.checks:
            lines.append(f"- ✅ {chk}")
        for warn in result.isolation.warnings:
            lines.append(f"- ⚠️ {warn}")
        for vio in result.isolation.violations:
            lines.append(f"- ❌ {vio}")
        for warn in result.sanitization.warnings:
            lines.append(f"- ⚠️ {warn}")
        lines.append("")
        lines.append("| 阶段 | Runner | Model | 耗时(s) | 命令观测方式 | 遥测摘要 |")
        lines.append("| --- | --- | --- | ---: | --- | --- |")
        for t in result.traces:
            lines.append(
                f"| `{_esc_md(t.stage)}` | `{_esc_md(t.runner)}` | `{_esc_md(t.model)}` | "
                f"{t.duration_sec} | `{_esc_md(t.command_observation)}` | `{_esc_md(format_command_observation(t))}` |"
            )
    else:
        lines.append("# Unanchor 4-Stage Architecture Audit Report")
        lines.append("")
        lines.append(f"- **Execution & Telemetry Audit**: `{audit_badge}`")
        lines.append(
            f"- **Anonymous Comparison (Unblinded)**: Anonymous winner `{result.blind_court.winner}` → **`{unblinded}`** "
            f"(randomized map: `Option A = {result.blind_mapping.option_a}`, `Option B = {result.blind_mapping.option_b}`)"
        )
        lines.append(
            f"- **Best-Effort De-identification Scrubbing**: `{len(result.sanitization.replaced_items)}` replacement(s)"
        )
        lines.append("")
        lines.append("## 1. Executive Summary (After Repo Verification)")
        lines.append("")
        lines.append(result.verify.executive_summary)
        lines.append("")
        lines.append("## 2. Per-Action Physical Cost Breakdown (With Explicit Provenance)")
        lines.append("")
        lines.append(
            "> Note: Actions occur at different frequencies in real workloads, so per-action costs are shown separately without naive summing. "
            "`Measured` reflects model-reported results from running local scripts/traces (not instrumented by Unanchor itself); "
            "`Inferred` reflects static code counts; `Estimated` reflects fresh-context estimates; `Unknown` marks indeterminate counts."
        )
        lines.append("")
        lines.append("### Existing Repo Per-Action Bill (Stage 1 X-Ray)")
        lines.append("")
        lines.extend(_render_bill_table(result.xray.physical_bill, lang=lang))
        lines.append("")
        lines.append("### Fresh-Context Design Per-Action Bill (Stage 2)")
        lines.append("")
        lines.extend(_render_bill_table(result.cleanslate.minimal_physical_bill, lang=lang))
        lines.append("")
        lines.append("### State Lifecycle Classification (Stage 2)")
        lines.append("")
        lines.append("| State | Tier | Rationale |")
        lines.append("| --- | --- | --- |")
        for st in result.cleanslate.state_classification:
            lines.append(f"| {_esc_md(st.state_name)} | `{_esc_md(st.tier)}` | {_esc_md(st.rationale)} |")
        lines.append("")
        lines.append("## 3. Anonymous Verdicts → Repo Empirical Decisions (With Reversal Conditions)")
        lines.append("")
        lines.append("| Mechanism | Blind Card (Stage 3) | Final Decision | Repo Evidence | Reconsider If |")
        lines.append("| --- | --- | --- | --- | --- |")
        for dec in result.verify.decisions:
            lines.append(
                f"| `{_esc_md(dec.mechanism_id)}` | {_card_badge(dec.blind_card)} | **`{_esc_md(dec.final_decision)}`** | "
                f"{_esc_md(dec.evidence)} | {_esc_md(dec.reconsider_if)} |"
            )
        lines.append("")
        lines.append("## 4. Minimal Action Plan & Deletion List")
        lines.append("")
        lines.append("### Actionable Steps")
        for i, step in enumerate(result.verify.minimal_refactor_plan, 1):
            lines.append(f"{i}. {step}")
        lines.append("")
        lines.append("### Explicit Deletion List")
        if result.verify.deletion_list:
            for item in result.verify.deletion_list:
                lines.append(f"- {item}")
        else:
            lines.append("- (None)")
        if result.verify.deferred_items:
            lines.append("")
            lines.append("### Deferred / Retained for Follow-Up")
            for item in result.verify.deferred_items:
                lines.append(f"- {item}")
        lines.append("")
        lines.append("## 5. Proposed Regression Assertions (Business-Traced)")
        lines.append("")
        lines.append("| ID | Proposed Behavioral Assertion | Business Basis (Re-evaluate if Goal Changes) |")
        lines.append("| --- | --- | --- |")
        for a in result.verify.regression_assertions:
            lines.append(f"| `{_esc_md(a.id)}` | {_esc_md(a.assertion)} | {_esc_md(a.business_basis)} |")
        lines.append("")
        lines.append("## 6. Execution & Command Telemetry Audit")
        lines.append("")
        for chk in result.isolation.checks:
            lines.append(f"- ✅ {chk}")
        for warn in result.isolation.warnings:
            lines.append(f"- ⚠️ {warn}")
        for vio in result.isolation.violations:
            lines.append(f"- ❌ {vio}")
        for warn in result.sanitization.warnings:
            lines.append(f"- ⚠️ {warn}")
        lines.append("")
        lines.append("| Stage | Runner | Model | Duration (s) | Command Observation | Observed Telemetry |")
        lines.append("| --- | --- | --- | ---: | --- | --- |")
        for t in result.traces:
            lines.append(
                f"| `{_esc_md(t.stage)}` | `{_esc_md(t.runner)}` | `{_esc_md(t.model)}` | "
                f"{t.duration_sec} | `{_esc_md(t.command_observation)}` | `{_esc_md(format_command_observation(t))}` |"
            )

    lines.append("")
    return "\n".join(lines)
