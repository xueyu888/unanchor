"""Neutral, symmetric prompt builders for the 4-stage Unanchor pipeline and strong baseline."""

from __future__ import annotations

import re

from .models import (
    BlindCourtArtifact,
    BlindMapping,
    CleanSlateArtifact,
    PhysicalActionCost,
    XRayArtifact,
)
from .sanitizer import SanitizedPayloads

__all__ = [
    "build_baseline_prompt",
    "build_blind_court_prompt",
    "build_cleanslate_prompt",
    "build_verify_prompt",
    "build_xray_prompt",
    "detect_language",
]

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_PROVENANCE_INLINE_RE = re.compile(
    r"(?:\[\s*(?:measured|inferred|estimated|unknown)\s*\]|【\s*(?:实测|推导|估计|未知)\s*】)\s*",
    re.I,
)


def detect_language(issue: str, requested: str = "auto") -> str:
    if requested in ("en", "zh"):
        return requested
    return "zh" if _CJK_RE.search(issue) else "en"


def _fmt_num(val: int | None) -> str:
    return "unknown" if val is None else str(val)


def _strip_inline_provenance(text: str) -> str:
    return _PROVENANCE_INLINE_RE.sub("", text).strip()


def _format_bill_lines(
    bill: tuple[PhysicalActionCost, ...],
    lang: str,
    *,
    include_basis: bool = False,
) -> str:
    lines: list[str] = []
    for item in bill:
        basis_tag = f" [{item.cost_basis}]" if include_basis else ""
        action_text = item.action if include_basis else _strip_inline_provenance(item.action)
        summary_text = item.plain_summary if include_basis else _strip_inline_provenance(item.plain_summary)
        if lang == "zh":
            lines.append(
                f"- 动作「{action_text}」{basis_tag}：数据库读 {_fmt_num(item.db_reads)} 次、"
                f"写 {_fmt_num(item.db_writes)} 次、涉及 {_fmt_num(item.tables_touched)} 张表、"
                f"跨进程 RPC {_fmt_num(item.cross_process_rpcs)} 次、"
                f"全局版本号递增 {_fmt_num(item.global_version_bumps)} 次。过程：{summary_text}"
            )
        else:
            lines.append(
                f"- Action '{action_text}'{basis_tag}: DB reads={_fmt_num(item.db_reads)}, "
                f"DB writes={_fmt_num(item.db_writes)}, tables={_fmt_num(item.tables_touched)}, "
                f"cross-process RPCs={_fmt_num(item.cross_process_rpcs)}, "
                f"global version bumps={_fmt_num(item.global_version_bumps)}. Mechanics: {summary_text}"
            )
    return "\n".join(lines)


def build_xray_prompt(issue: str, lang: str) -> str:
    if lang == "zh":
        return f"""【阶段 1：只读物理链路 X 光提取】
你正在对当前工作目录（`pwd`）的代码仓库执行纯客观的事实提取。
严格规则：
1. **严禁提出任何修复方案、优化建议或架构评价**，只提取当前代码的客观物理事实。
2. **严禁读取当前工作目录之外的任何路径**（严禁访问 `~/.codex/memories`、`~/.claude` 或其他仓库目录）。
3. `business_goals` 与 `deployment_premises` 必须剥离所有源码文件名、类名、表名、RPC 名和历史技术实现词，只保留仓库文档或测试中体现的纯用户可见业务目标与部署前提。
4. `architecture_summary_plain`、`physical_bill[].plain_summary`、`mechanisms[].plain_description`、`risk_and_failure_profile_plain` 必须写成**完全不含文件名、类名、表名、项目名、“现有/旧架构”字样以及 `[measured]/[estimated]` 等来源标签的中性白话描述**；源码路径、符号证据与实测命令方法全部放进 `mechanisms[].repo_evidence` 和 `repo_notes`。
5. 为问题链路涉及的每个**单一、互不重叠的原子动作**给出物理读写与跨进程往返次数（严禁在 `physical_bill` 里添加“处理全部 N 条/完整批处理”之类的汇总行）。诚实标注 `cost_basis`：`measured`（你实际运行命令/SQL 跟踪实测所得，测量过程记入 `repo_notes`）、`inferred`（从源码静态精确数出）、`estimated`（估算）或 `unknown`（无法确认时对应数字填 `null`）。
6. 将链路上的关键机制逐条列进 `mechanisms`（编号如 `M1`, `M2`, `M3`），**同时包含明显可疑的机制与可能承载真实业务职责的机制**，描述必须中性、不得暗示删留倾向。

### 触发本次 X 光提取的问题或链路
{issue}

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文。"""

    return f"""[Stage 1: Read-Only Physical Architecture X-Ray]
You are performing strictly objective fact extraction on the repository in the current working directory (`pwd`).
Strict rules:
1. **FORBIDDEN to propose fixes, refactoring plans, or design opinions.** Extract physical facts only.
2. **FORBIDDEN to read any path outside `pwd`** (never access `~/.codex/memories`, `~/.claude`, or sibling repositories).
3. `business_goals` and `deployment_premises` must contain ONLY pure user-visible requirements and deployment premises—strip all file names, class names, DB tables, RPC names, and technical protocol jargon.
4. `architecture_summary_plain`, `physical_bill[].plain_summary`, `mechanisms[].plain_description`, and `risk_and_failure_profile_plain` MUST be written in **neutral plain physical language** with NO filenames, class/table names, repo names, phrases like "existing/current/legacy system", or inline provenance tags like `[measured]`/`[estimated]`. Put all file paths, code symbols, and how measurements were collected strictly inside `mechanisms[].repo_evidence` and `repo_notes`.
5. Count DB reads, DB writes, tables touched, cross-process RPCs, and global version bumps for each **single, distinct, non-overlapping atomic action** (NEVER add whole-batch or multi-step cumulative rows to `physical_bill`). Honestly set `cost_basis` to `measured` (observed by running a real script/trace; record measurement details in `repo_notes`), `inferred` (exact static code count), `estimated`, or `unknown` (use `null` for unknown numbers).
6. List key mechanisms along the flow under `mechanisms` (`M1`, `M2`, ...), including BOTH potentially redundant mechanisms AND mechanisms that may protect essential business requirements—keep descriptions strictly neutral without pre-judging keep vs. delete.

### Target Issue or Flow to X-Ray
{issue}

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_cleanslate_prompt(sanitized: SanitizedPayloads, lang: str) -> str:
    """Neutral first-principles derivation prompt—never leaks demo-specific answers."""
    premises = "\n".join(f"- {p}" for p in sanitized.deployment_premises)
    goals = "\n".join(f"{i + 1}. {g}" for i, g in enumerate(sanitized.business_goals))

    if lang == "zh":
        return f"""【阶段 2：零仓库上下文独立推导】
你在一个完全空白的隔离环境中，**严禁调用任何 shell 命令、文件读取或外部工具**。
请完全从第一性原理出发，仅依据下方给出的部署前提与纯业务目标，推导出满足全部业务要求的**最简可行架构**。

### 部署前提
{premises}

### 纯用户可见业务目标
{goals}

### 中性推导原则
1. 在 `state_classification` 中，**严格依据上述业务目标**逐项判断每个核心状态的生命周期归属：
   - `durable_fact`：业务目标要求可靠持久化、崩溃恢复、幂等防重或合规审计的事实；
   - `ephemeral_best_effort`：业务目标明确仅用于过程展示、无需历史回放且允许刷新/重启丢失的瞬时状态；
   - `derived_view`：可由其他事实实时计算或派生的视图。
   **不要在业务无要求时强加持久化或同步层，也不要在业务明确要求恢复/防重/审计时擅自放弃持久化。**
2. 在 `minimal_physical_bill` 中仅列出**单一原子动作**的预计物理开销（严禁加入“处理全部 N 条”的整批累计行），且 `cost_basis` 只能填 `estimated` 或 `unknown`（未知数字填 `null`）；`plain_summary` 中不要写 `[estimated]` 等标签。
3. 在 `risk_and_failure_profile_plain` 中用一段客观平实的白话，说明该架构在并发更新、进程崩溃、断线重连和权限边界下的行为与已知风险。

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文。"""

    return f"""[Stage 2: Fresh-Context First-Principles Architecture Derivation]
You are in a physically isolated empty environment. **DO NOT run any shell commands, read files, or invoke external tools.**
Derive the simplest viable architecture from first principles based ONLY on the deployment premises and pure business goals below.

### Deployment Premises
{premises}

### Pure User-Visible Business Goals
{goals}

### Neutral Derivation Principles
1. In `state_classification`, classify every core state strictly according to the stated business goals:
   - `durable_fact`: state that business goals require to survive crashes/restarts, prevent duplicate side effects, enable checkpoint resumption, or support auditability;
   - `ephemeral_best_effort`: transient display state explicitly not required to survive refresh/restart or enter durable history;
   - `derived_view`: state that can be computed or projected from existing facts on demand.
   **Do NOT add persistence or synchronization layers without a stated business need, and do NOT drop durability when business goals require crash recovery, idempotency, or auditability.**
2. In `minimal_physical_bill`, list estimated physical operations for **single atomic actions only** (NEVER include whole-batch multi-item totals), and set `cost_basis` strictly to `estimated` or `unknown` (with `null` for indeterminate numbers). Do not put provenance tags like `[estimated]` inside `plain_summary`.
3. In `risk_and_failure_profile_plain`, concisely describe this design's concurrency behavior, failure modes, reconnect/restart behavior, and risk boundaries in plain prose.

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_blind_court_prompt(
    sanitized: SanitizedPayloads,
    cleanslate: CleanSlateArtifact,
    mapping: BlindMapping,
    lang: str,
) -> str:
    """Symmetric comparison prompt with hidden provenance labels and randomized A/B order."""
    premises = "\n".join(f"- {p}" for p in sanitized.deployment_premises)
    goals = "\n".join(f"{i + 1}. {g}" for i, g in enumerate(sanitized.business_goals))

    def format_option(summary: str, bill: tuple[PhysicalActionCost, ...], risk_profile: str) -> str:
        # Deliberately omit cost_basis and strip inline provenance tags so option origin is not directly labeled.
        bill_text = _format_bill_lines(bill, lang, include_basis=False)
        clean_summary = _strip_inline_provenance(summary)
        clean_risk = _strip_inline_provenance(risk_profile)
        if lang == "zh":
            return (
                f"**架构摘要**：{clean_summary}\n\n"
                f"**原子动作物理账单**：\n{bill_text}\n\n"
                f"**并发、故障与风险特征**：{clean_risk}"
            )
        return (
            f"**Architecture Summary**: {clean_summary}\n\n"
            f"**Per-Action Physical Cost**:\n{bill_text}\n\n"
            f"**Concurrency, Failure & Risk Profile**: {clean_risk}"
        )

    current_block = format_option(
        sanitized.architecture_summary_plain,
        sanitized.physical_bill,
        sanitized.risk_and_failure_profile_plain,
    )
    cleanslate_block = format_option(
        cleanslate.architecture_summary_plain,
        cleanslate.minimal_physical_bill,
        cleanslate.risk_and_failure_profile_plain,
    )

    opt_a = current_block if mapping.option_a == "current" else cleanslate_block
    opt_b = current_block if mapping.option_b == "current" else cleanslate_block
    mechs_text = "\n".join(f"- [{mid}] {_strip_inline_provenance(desc)}" for mid, desc in sanitized.mechanisms_plain)

    if lang == "zh":
        return f"""【阶段 3：匿名随机顺序架构比较】
你在一个完全空白的隔离环境中，**严禁调用任何 shell 命令、文件读取或外部工具**。
以下 `Option A` 与 `Option B` 已隐藏方案来源标签、统一展示结构并随机打乱顺序。请仅依据业务目标、物理成本与故障边界客观评估，不要基于猜测来源赋予任何一方先例优先权。

### 共同部署前提
{premises}

### 共同业务目标
{goals}

### Option A
{opt_a}

### Option B
{opt_b}

### 待逐项评估的候选机制清单
{mechs_text}

### 评审要求
1. 客观评判在共同业务目标与部署前提下，`Option A`、`Option B` 或 `tie` 哪一方的业务满足度与物理成本权衡更优。**切勿仅凭操作次数少就判胜**——如果更简方案丢掉了业务明确要求的崩溃恢复、防重或数据一致性，必须判其败或指明缺陷。
2. 对清单中的**每一项机制**（必须完整覆盖全部原始 `mechanism_id`，不可遗漏或重复）给出裁决，并**必须填写具体非空的 `reconsider_if`（在什么具体业务条件变化时应撤销本裁决）**：
   - `red`：在当前给定业务目标下找不到必要依据，且带来明显额外开销或并发故障风险，建议删除或替换；
   - `yellow`：可能服务于未明写的现实约束（多端投递、独立查询、权限撤回等），需回真实仓库核查举证；
   - `keep`：直接保护上述已明确的业务目标，必须保留。
3. 列出 5–8 条 `verification_questions`：回真实仓库核实外部调用方、历史数据兼容、崩溃防丢、快照交接与权限边界的必查问题。

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文。"""

    return f"""[Stage 3: Randomized Anonymous Architecture Comparison]
You are in a physically isolated empty environment. **DO NOT run any shell commands, read files, or invoke external tools.**
`Option A` and `Option B` below have had source labels hidden, use identical structure, and are presented in randomized order. Evaluate purely on business goals, physical cost, and failure modes—do not grant incumbency privilege to either side.

### Shared Deployment Premises
{premises}

### Shared Business Goals
{goals}

### Option A
{opt_a}

### Option B
{opt_b}

### Candidate Mechanisms to Adjudicate
{mechs_text}

### Adjudication Rules
1. Judge whether `Option A`, `Option B`, or `tie` achieves a better trade-off between business requirements and physical/operational complexity. **Never reward fewer operations blindly**—if a simpler option violates a stated requirement for crash recovery, idempotency, or consistency, penalize it explicitly.
2. Issue a card for **EVERY mechanism** (preserving every exact `mechanism_id` with zero omissions or duplicates) AND fill a concrete, non-empty `reconsider_if` (under what concrete business requirement change this decision should be reversed):
   - `red`: unjustified under the stated business goals and adds clear cost or concurrency/failure risk; candidate for removal or simplification.
   - `yellow`: may protect unstated operational needs (multi-client fanout, query isolation, auth revocation); verify against real callers in the repo.
   - `keep`: directly required to satisfy the stated business goals.
3. Provide 5–8 concrete `verification_questions` to check against real callers, contracts, crash boundaries, data compatibility, and auth before making any change.

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_verify_prompt(
    issue: str,
    xray: XRayArtifact,
    cleanslate: CleanSlateArtifact,
    verdict: BlindCourtArtifact,
    mapping: BlindMapping,
    lang: str,
    *,
    goals_human_reviewed: bool = False,
) -> str:
    unblinded = mapping.unblind_winner(verdict.winner)
    evidence_map = {m.mechanism_id: m for m in xray.mechanisms}
    premises_block = "\n".join(f"- {p}" for p in xray.deployment_premises)
    goals_block = "\n".join(f"{i + 1}. {g}" for i, g in enumerate(xray.business_goals))

    cards_lines: list[str] = []
    for mv in verdict.mechanism_verdicts:
        orig = evidence_map.get(mv.mechanism_id)
        ev = orig.repo_evidence if orig else "n/a"
        desc = orig.plain_description if orig else ""
        cards_lines.append(
            f"- [{mv.mechanism_id}] upstream_card={mv.card.upper()} | reason={mv.reason}\n"
            f"  reconsider_if={mv.reconsider_if}\n"
            f"  plain={desc}\n"
            f"  stage1_repo_evidence={ev}"
        )
    cards_block = "\n".join(cards_lines)
    q_block = "\n".join(f"- {q}" for q in verdict.verification_questions)

    if lang == "zh":
        if goals_human_reviewed:
            goal_guidance = (
                "**本次为人工暂停修订后的续跑：下方业务目标与部署前提已由人工审阅确认。**"
                "你必须同时对照这些人工确认的目标与仓库真实代码、调用方、测试与契约：若仓库旧文档或实现与人工确认目标冲突，"
                "必须明确指出冲突并以人工确认的目标为准（必要时公开推翻上游初筛）！"
            )
            premises_hdr = "### 人工审阅确认的部署前提（--resume-from --confirm-goals）"
            goals_hdr = "### 人工审阅确认的业务目标（--resume-from --confirm-goals）"
        else:
            goal_guidance = (
                "**下方业务目标与部署前提由阶段 1 自动提取，未经人工审核，仅作待核实假设。**"
                "你必须回仓库核对真实业务文档、代码、调用方、测试与契约：如果阶段 1 提取的目标有偏差或把历史实现误当业务要求，"
                "必须明确指出冲突并依据仓库实证裁决（必要时公开推翻阶段 1 假设或上游初筛）！"
            )
            premises_hdr = "### 阶段 1 自动提取的部署前提（待回仓核实）"
            goals_hdr = "### 阶段 1 自动提取的业务目标（待回仓核实）"

        return f"""【阶段 4：回仓实证核查与最小行动方案】
你现在回到真实代码仓库（`pwd`，只读模式）。**严禁读取 `pwd` 之外的任何路径（包括 `~/.codex/memories` 等）**。
上游匿名比较环节仅接收阶段 1 的脱敏摘要（未直接挂载目标仓库目录），其红黄绿牌仅是不可篡改的历史初筛假设。
{goal_guidance}

### 原始问题
{issue}

{premises_hdr}
{premises_block}

{goals_hdr}
{goals_block}

### 上游匿名比较摘要（已揭盲）
- 胜出方：`{unblinded}`（`cleanslate` = 独立推导方案，`current` = 当前实现，`tie` = 平局）
- 理由：{verdict.summary}
- 独立方案摘要：{cleanslate.architecture_summary_plain}

### 逐项初筛裁决（不可改写，附阶段 1 源码线索）
{cards_block}

### 必须回仓核实的反证清单
{q_block}

### 输出要求
1. 必须**完整覆盖上述全部 `mechanism_id`**（不可遗漏、不可重复、不可新增未列出的 ID），给出 `final_decision`（`delete` / `simplify` / `keep` / `defer`）、确凿源码证据 `evidence`（路径与行号用行内代码如 `` `file.py:10-20` `` 引用），以及非空具体的 `reconsider_if`（未来业务条件变化时何时应撤销该决定）。上游初筛卡片由系统自动保留，无需在 JSON 中重复输出。
2. 给出 `minimal_refactor_plan`（若当前设计本就合理则说明保留与最小改进点）、`deletion_list`（明确删除项；若无可为空数组）和 `deferred_items`。
3. 给出 3–6 条 `regression_assertions`：建议的行为回归断言，每条绑定 `business_basis`（纯业务依据，以便业务变化时同步重审测试）。

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文。"""

    if goals_human_reviewed:
        goal_guidance = (
            "**This run was resumed after human review (`--resume-from`): the deployment premises and business goals below "
            "were explicitly reviewed/edited by a human.** Verify every mechanism against BOTH these human-reviewed goals "
            "AND actual callers, contracts, tests, and data compatibility in `pwd`. If legacy docs or code conflict with "
            "the human-reviewed goals below, explicitly report that conflict and treat the human-reviewed goals as authoritative "
            "(overruling upstream when warranted)."
        )
        premises_hdr = "### Human-Reviewed Deployment Premises (--resume-from --confirm-goals)"
        goals_hdr = "### Human-Reviewed Business Goals (--resume-from --confirm-goals)"
    else:
        goal_guidance = (
            "**The deployment premises and business goals below were extracted automatically in Stage 1 without human review; "
            "treat them as hypotheses to verify, NOT authoritative overrides.** Verify every mechanism and extracted goal "
            "against actual docs, callers, contracts, tests, and data compatibility in `pwd`. If Stage 1 misstated a goal or "
            "mistook legacy implementation behavior for a business requirement, explicitly report the conflict and decide based "
            "on verified repository evidence (overruling Stage 1 or upstream cards when warranted)."
        )
        premises_hdr = "### Stage 1 Extracted Deployment Premises (Unreviewed — Verify Against Repo)"
        goals_hdr = "### Stage 1 Extracted Business Goals (Unreviewed — Verify Against Repo)"

    return f"""[Stage 4: Back-in-Repo Empirical Verification & Action Plan]
You are back inside the real repository (`pwd`, strictly read-only). **FORBIDDEN to read any path outside `pwd` (including `~/.codex/memories`).**
The upstream anonymous comparison received only de-identified Stage 1 summaries (without direct repository access); its red/yellow/keep cards are immutable upstream hypotheses.
{goal_guidance}

### Original Issue
{issue}

{premises_hdr}
{premises_block}

{goals_hdr}
{goals_block}

### Unblinded Comparison Summary
- Winner: `{unblinded}` (`cleanslate` = fresh-context design, `current` = existing repo design, `tie` = tie)
- Rationale: {verdict.summary}
- Fresh-context summary: {cleanslate.architecture_summary_plain}

### Immutable Upstream Mechanism Verdicts (with Stage 1 Code Hints)
{cards_block}

### Counter-Evidence Checklist to Verify in Code
{q_block}

### Required Output
1. Cover **EVERY `mechanism_id` listed above** (no omissions, no duplicates, no invented IDs). For each, emit `final_decision` (`delete`, `simplify`, `keep`, or `defer`), concrete file/symbol `evidence` (cite files with inline code like `` `file.py:10-20` ``), and a concrete, non-empty `reconsider_if`. Upstream blind cards are preserved automatically by the pipeline and are not part of this schema.
2. Provide `minimal_refactor_plan`, `deletion_list` (empty list if nothing should be deleted), and `deferred_items`.
3. Provide 3–6 `regression_assertions`: proposed behavioral regression assertions, each linked explicitly to its `business_basis`.

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_baseline_prompt(issue: str, lang: str) -> str:
    """Strong, neutral single-context control prompt without demo-specific mechanism hints."""
    if lang == "zh":
        return f"""【对照组：单上下文架构审查（只读，严禁读取 pwd 之外的路径）】
请查清当前仓库（`pwd`）代码和业务文档里的真实根因，给出结构上的最简可行方案（只出方案，不改文件）：
1. 严格依据仓库中的纯业务目标与部署前提，对核心状态进行生命周期分级（必须持久化的业务事实 / 仅用于过程的瞬时状态 / 可按需计算的派生视图）；
2. 梳理当前主链路的数据流、物理开销与关键机制：凡有真实业务依据、保护不变量或防重恢复要求的机制坚决保留；凡缺乏业务依据却增加复杂度或故障风险的机制明确建议删除或简化；
3. 为每项保留、简化或删除建议给出确凿源码证据（使用行内代码如 `` `path/file.py:10-20` `` 引用，不要使用相对 Markdown 文件链接），并写明在什么具体业务条件下应撤销该决定；
4. 给出最小改造步骤、遗留边界风险，以及绑定业务依据的建议回归断言。

### 问题
{issue}"""

    return f"""[Control Group: Strong Single-Context Architecture Review (Read-Only, stay strictly inside pwd)]
Inspect the repository and business docs in `pwd`, identify the true root cause, and propose the simplest viable architecture (proposal only, do not edit files):
1. Strictly based on stated business goals and deployment premises, classify every core state by lifecycle (durable business facts required for recovery/idempotency/audit, ephemeral transient state, or derived views);
2. Audit the actual data flow, physical operation costs, and key mechanisms along the affected path: firmly keep mechanisms that protect genuine business requirements or invariants, and explicitly recommend deleting or simplifying mechanisms that add complexity or failure risk without business justification;
3. Back each decision with concrete code evidence (cite file locations with inline code such as `` `path/file.py:10-20` `` rather than relative Markdown file links) and state under what concrete business change the decision should be reversed;
4. Provide minimal refactor steps, open boundaries, and proposed business-traced regression assertions.

### Issue
{issue}"""
