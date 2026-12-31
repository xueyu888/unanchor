"""Markdown report renderer for RedCard 4-stage audit runs."""

from __future__ import annotations

from .models import AuditResult, PhysicalActionCost

__all__ = ["render_markdown_report"]


def _totals(bill: tuple[PhysicalActionCost, ...]) -> tuple[int, int, int, int]:
    reads = sum(x.db_reads for x in bill)
    writes = sum(x.db_writes for x in bill)
    rpcs = sum(x.cross_process_rpcs for x in bill)
    bumps = sum(x.global_version_bumps for x in bill)
    return reads, writes, rpcs, bumps


def _card_badge(card: str) -> str:
    return {"red": "🔴 RED", "yellow": "🟡 YELLOW", "keep": "🟢 KEEP"}.get(card, card)


def render_markdown_report(result: AuditResult, *, lang: str = "en") -> str:
    unblinded = result.blind_mapping.unblind_winner(result.blind_court.winner)
    cur_r, cur_w, cur_rpc, cur_ver = _totals(result.xray.physical_bill)
    min_r, min_w, min_rpc, min_ver = _totals(result.cleanslate.minimal_physical_bill)

    iso_badge = "✅ VERIFIED (0 leaks)" if result.isolation.passed else "❌ VIOLATION DETECTED"

    lines: list[str] = []
    if lang == "zh":
        lines.append("# RedCard 四步双盲架构体检报告")
        lines.append("")
        lines.append(f"- **隔离防泄漏审计**：`{iso_badge}`")
        lines.append(
            f"- **双盲仲裁揭盲结果**：盲审选出 `{result.blind_court.winner}` → 揭盲对应 **`{unblinded}`**"
            f"（随机映射：`Option A = {result.blind_mapping.option_a}`, `Option B = {result.blind_mapping.option_b}`）"
        )
        lines.append(f"- **去敏清洗**：共自动脱敏替换 `{len(result.sanitization.replaced_items)}` 处")
        lines.append("")
        lines.append("## 1. 最终执行摘要（回仓实证后）")
        lines.append("")
        lines.append(result.verify.executive_summary)
        lines.append("")
        lines.append("## 2. 物理开销总账对比（现状 X 光 vs 零代码最小基线）")
        lines.append("")
        lines.append("| 指标 | 现状（Stage 1 X 光） | 零代码最小基线（Stage 2） |")
        lines.append("| --- | ---: | ---: |")
        lines.append(f"| 数据库读总计 | {cur_r} | {min_r} |")
        lines.append(f"| 数据库写总计 | {cur_w} | {min_w} |")
        lines.append(f"| 数据库读写合计 | {cur_r + cur_w} | {min_r + min_w} |")
        lines.append(f"| 跨进程 RPC 总计 | {cur_rpc} | {min_rpc} |")
        lines.append(f"| 全局版本号递增总计 | {cur_ver} | {min_ver} |")
        lines.append("")
        lines.append("### 现状逐动作账单")
        for item in result.xray.physical_bill:
            lines.append(
                f"- **{item.action}**：读 `{item.db_reads}` / 写 `{item.db_writes}` / 表 `{item.tables_touched}` / "
                f"RPC `{item.cross_process_rpcs}` / 版本递增 `{item.global_version_bumps}` — {item.plain_summary}"
            )
        lines.append("")
        lines.append("### 零代码状态分级表（Stage 2 独立推导）")
        lines.append("")
        lines.append("| 状态 | 分级 | 理由 |")
        lines.append("| --- | --- | --- |")
        for st in result.cleanslate.state_classification:
            lines.append(f"| {st.state_name} | `{st.tier}` | {st.rationale} |")
        lines.append("")
        lines.append("## 3. 双盲红黄牌 → 回仓实证终裁")
        lines.append("")
        lines.append("| 机制 ID | 盲审裁决 | 回仓终裁 | 源码与契约举证 |")
        lines.append("| --- | --- | --- | --- |")
        for dec in result.verify.decisions:
            lines.append(
                f"| `{dec.mechanism_id}` | {_card_badge(dec.blind_card)} | **`{dec.final_decision}`** | {dec.evidence} |"
            )
        lines.append("")
        lines.append("## 4. 最小落地改造方案与删减清单")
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
            lines.append("- （无）")
        if result.verify.deferred_items:
            lines.append("")
            lines.append("### 暂留 / 后续独立评估项")
            for item in result.verify.deferred_items:
                lines.append(f"- {item}")
        lines.append("")
        lines.append("## 5. 带业务依据溯源的可执行防复发断言")
        lines.append("")
        lines.append("| 编号 | 自动化行为断言 | 业务依据（业务变更时同步重审） |")
        lines.append("| --- | --- | --- |")
        for a in result.verify.regression_assertions:
            lines.append(f"| `{a.id}` | {a.assertion} | {a.business_basis} |")
        lines.append("")
        lines.append("## 6. 隔离与运行审计日志")
        lines.append("")
        for chk in result.isolation.checks:
            lines.append(f"- ✅ {chk}")
        for vio in result.isolation.violations:
            lines.append(f"- ❌ {vio}")
        for warn in result.sanitization.warnings:
            lines.append(f"- ⚠️ {warn}")
        lines.append("")
        lines.append("| 阶段 | Runner | Model | 耗时(s) | 执行命令数 |")
        lines.append("| --- | --- | --- | ---: | ---: |")
        for t in result.traces:
            lines.append(
                f"| `{t.stage}` | `{t.runner}` | `{t.model}` | {t.duration_sec} | {len(t.commands_executed)} |"
            )
    else:
        lines.append("# RedCard 4-Stage Double-Blind Architecture Audit Report")
        lines.append("")
        lines.append(f"- **Isolation & Anti-Leakage Audit**: `{iso_badge}`")
        lines.append(
            f"- **Double-Blind Verdict (Unblinded)**: Blind winner `{result.blind_court.winner}` → **`{unblinded}`** "
            f"(randomized map: `Option A = {result.blind_mapping.option_a}`, `Option B = {result.blind_mapping.option_b}`)"
        )
        lines.append(f"- **De-identification**: `{len(result.sanitization.replaced_items)}` automatic scrubbing replacements")
        lines.append("")
        lines.append("## 1. Executive Summary (After Repo Verification)")
        lines.append("")
        lines.append(result.verify.executive_summary)
        lines.append("")
        lines.append("## 2. Physical Cost Comparison (Current X-Ray vs Zero-Repo Clean-Slate)")
        lines.append("")
        lines.append("| Metric | Current (Stage 1 X-Ray) | Clean-Slate Minimal (Stage 2) |")
        lines.append("| --- | ---: | ---: |")
        lines.append(f"| Total DB Reads | {cur_r} | {min_r} |")
        lines.append(f"| Total DB Writes | {cur_w} | {min_w} |")
        lines.append(f"| Total DB Operations | {cur_r + cur_w} | {min_r + min_w} |")
        lines.append(f"| Total Cross-Process RPCs | {cur_rpc} | {min_rpc} |")
        lines.append(f"| Global Version Bumps | {cur_ver} | {min_ver} |")
        lines.append("")
        lines.append("### Current Action-by-Action Physical Bill")
        for item in result.xray.physical_bill:
            lines.append(
                f"- **{item.action}**: `{item.db_reads}` reads / `{item.db_writes}` writes / `{item.tables_touched}` tables / "
                f"`{item.cross_process_rpcs}` RPCs / `{item.global_version_bumps}` version bumps — {item.plain_summary}"
            )
        lines.append("")
        lines.append("### Clean-Slate State Classification (Stage 2)")
        lines.append("")
        lines.append("| State | Tier | Rationale |")
        lines.append("| --- | --- | --- |")
        for st in result.cleanslate.state_classification:
            lines.append(f"| {st.state_name} | `{st.tier}` | {st.rationale} |")
        lines.append("")
        lines.append("## 3. Blind Court Verdicts → Repo Empirical Decisions")
        lines.append("")
        lines.append("| Mechanism | Blind Card | Final Decision | Repo Evidence |")
        lines.append("| --- | --- | --- | --- |")
        for dec in result.verify.decisions:
            lines.append(
                f"| `{dec.mechanism_id}` | {_card_badge(dec.blind_card)} | **`{dec.final_decision}`** | {dec.evidence} |"
            )
        lines.append("")
        lines.append("## 4. Minimal Refactor Plan & Deletion List")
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
        lines.append("## 5. Business-Traced Executable Anti-Regression Assertions")
        lines.append("")
        lines.append("| ID | Behavioral Assertion | Business Basis (Re-evaluate if Goal Changes) |")
        lines.append("| --- | --- | --- |")
        for a in result.verify.regression_assertions:
            lines.append(f"| `{a.id}` | {a.assertion} | {a.business_basis} |")
        lines.append("")
        lines.append("## 6. Isolation & Execution Audit")
        lines.append("")
        for chk in result.isolation.checks:
            lines.append(f"- ✅ {chk}")
        for vio in result.isolation.violations:
            lines.append(f"- ❌ {vio}")
        for warn in result.sanitization.warnings:
            lines.append(f"- ⚠️ {warn}")
        lines.append("")
        lines.append("| Stage | Runner | Model | Duration (s) | Commands Executed |")
        lines.append("| --- | --- | --- | ---: | ---: |")
        for t in result.traces:
            lines.append(
                f"| `{t.stage}` | `{t.runner}` | `{t.model}` | {t.duration_sec} | {len(t.commands_executed)} |"
            )

    lines.append("")
    return "\n".join(lines)
