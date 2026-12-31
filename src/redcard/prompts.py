"""Prompt builders for the 4-stage RedCard pipeline and optional baseline control."""

from __future__ import annotations

import json
import re
from typing import Any

from .models import (
    BlindCourtArtifact,
    BlindMapping,
    CleanSlateArtifact,
    PhysicalActionCost,
    VerifyArtifact,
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


def detect_language(issue: str, requested: str = "auto") -> str:
    if requested in ("en", "zh"):
        return requested
    return "zh" if _CJK_RE.search(issue) else "en"


def _format_bill_lines(bill: tuple[PhysicalActionCost, ...], lang: str) -> str:
    lines: list[str] = []
    for item in bill:
        if lang == "zh":
            lines.append(
                f"- 动作「{item.action}」：数据库读 {item.db_reads} 次、写 {item.db_writes} 次、"
                f"涉及 {item.tables_touched} 张表、跨进程 RPC {item.cross_process_rpcs} 次、"
                f"推进全局版本号 {item.global_version_bumps} 次。物理过程：{item.plain_summary}"
            )
        else:
            lines.append(
                f"- Action '{item.action}': {item.db_reads} DB reads, {item.db_writes} DB writes, "
                f"{item.tables_touched} tables touched, {item.cross_process_rpcs} cross-process RPCs, "
                f"{item.global_version_bumps} global version bumps. Mechanics: {item.plain_summary}"
            )
    return "\n".join(lines)


def build_xray_prompt(issue: str, lang: str) -> str:
    if lang == "zh":
        return f"""【阶段 1：只读物理链路 X 光机】
你正在对当前工作目录（`pwd`）的代码仓库执行纯客观的事实提取。
严格规则：
1. **严禁提出任何修复方案、优化建议或架构评价**，只提取当前代码的客观物理事实。
2. **严禁读取当前工作目录之外的任何路径**（严禁访问 `~/.codex/memories`、`~/.claude` 或其他仓库目录）。
3. `business_goals` 与 `deployment_premises` 必须剥离所有源码文件名、类名、表名、RPC 名和历史技术协议词，只保留纯用户可见的业务目标与部署前提（单机/副本/重启口径等）。
4. `current_architecture_plain`、`physical_bill[].plain_summary`、`mechanisms[].plain_description`、`failure_chain_plain` 必须写成**完全不含文件名、类名、表名、项目名和“现有/旧架构”字样的纯白话物理动作描述**；源码路径与符号证据全部放进 `mechanisms[].repo_evidence` 和 `repo_notes`。
5. 为问题链路涉及的每个**独立、互不重叠的原子动作**（如“工具开始”“更新 1 次进度”“提交 1 个最终结果”，切勿把多步汇总或组合崩溃总账重复放进 `physical_bill` 导致重复累加）给出保守、可从代码核实的真实物理读写与跨进程往返次数；将可疑的重机制逐条列进 `mechanisms`（编号如 `M1`, `M2`, `M3`）。

### 触发本次 X 光提取的问题或链路
{issue}

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文（不要输出额外散文）。"""

    return f"""[Stage 1: Read-Only Physical Architecture X-Ray]
You are performing strictly objective fact extraction on the repository in the current working directory (`pwd`).
Strict rules:
1. **FORBIDDEN to propose fixes, refactoring plans, or design opinions.** Extract physical facts only.
2. **FORBIDDEN to read any path outside `pwd`** (never access `~/.codex/memories`, `~/.claude`, or sibling repositories).
3. `business_goals` and `deployment_premises` must contain ONLY pure user-visible requirements and deployment premises—strip all file names, class names, DB tables, RPC names, and technical protocol jargon.
4. `current_architecture_plain`, `physical_bill[].plain_summary`, `mechanisms[].plain_description`, and `failure_chain_plain` MUST be written in **naked plain physical language** with NO filenames, class/table names, repo names, or phrases like "existing/current/legacy system". Put all file paths and code symbols strictly inside `mechanisms[].repo_evidence` and `repo_notes`.
5. Count concrete DB reads, DB writes, tables touched, cross-process RPCs, and global version bumps for each **distinct, non-overlapping atomic action** (e.g., "Start one tool", "Update progress once", "Commit one tool result"—never include cumulative or composite totals in `physical_bill` so totals never double-count), and list distinct heavy mechanisms under `mechanisms` (IDs like `M1`, `M2`, `M3`).

### Target Issue or Flow to X-Ray
{issue}

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_cleanslate_prompt(sanitized: SanitizedPayloads, lang: str) -> str:
    premises = "\n".join(f"- {p}" for p in sanitized.deployment_premises)
    goals = "\n".join(f"{i + 1}. {g}" for i, g in enumerate(sanitized.business_goals))

    if lang == "zh":
        return f"""【阶段 2：零仓库白板独立推导】
你在一个完全空白的隔离环境中，**严禁调用任何 shell 命令或文件读取工具**。
请完全从零出发，仅根据下方给定的部署前提与纯业务目标，推导出最简目标架构，并**强制给出反事实最小物理基线**（将所有未获业务明文要求持久化的中间过程态全部按可丢弃/内存直推处理，不落库、不推高业务版本号、不建镜像投影表）。

### 部署前提
{premises}

### 纯用户可见业务目标
{goals}

### 要求
1. 在 `state_classification` 中逐项划分每个核心状态属于：`durable_fact`（必须持久化的业务事实）、`ephemeral_best_effort`（允许丢失/内存直推的临时过程展示）或 `derived_view`（可重算的派生视图）。
2. 在 `minimal_physical_bill` 中给出与上述业务核心动作对应的最小物理开销账单（数据库读/写、表数、跨进程 RPC、全局版本递增）。
3. 在 `known_risks` 中诚实列出该最小物理基线必须核实的生产边界风险（例如断电丢未提交结果、并发安全、权限即时撤回、快照与实时流交接缺口等）。

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文。"""

    return f"""[Stage 2: Zero-Repo Clean-Slate Architecture Derivation]
You are in a physically isolated empty environment. **DO NOT run any shell commands or read any files.**
Derive the simplest viable architecture strictly from first principles based ONLY on the deployment premises and pure business goals below. You MUST produce a **counterfactual minimal physical baseline** where every intermediate/ephemeral display state not explicitly required to be durable is kept in-memory/best-effort (0 DB writes, 0 global version bumps, no mirror tables).

### Deployment Premises
{premises}

### Pure User-Visible Business Goals
{goals}

### Requirements
1. Classify every core state in `state_classification` as `durable_fact`, `ephemeral_best_effort`, or `derived_view`.
2. Provide `minimal_physical_bill` with concrete DB reads, DB writes, tables touched, cross-process RPCs, and global version bumps for each core action.
3. Honestly list real production boundary risks in `known_risks` (e.g., crash before commit, snapshot-to-live handoff gaps, permission revocation latency, concurrency safety).

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_blind_court_prompt(
    sanitized: SanitizedPayloads,
    cleanslate: CleanSlateArtifact,
    mapping: BlindMapping,
    lang: str,
) -> str:
    premises = "\n".join(f"- {p}" for p in sanitized.deployment_premises)
    goals = "\n".join(f"{i + 1}. {g}" for i, g in enumerate(sanitized.business_goals))

    current_block = (
        f"{sanitized.architecture_plain}\n\n"
        f"{_format_bill_lines(sanitized.physical_bill, lang)}\n"
        f"Concurrency/Failure Behavior: {sanitized.failure_chain_plain}"
    )
    cleanslate_block = (
        f"{cleanslate.recommended_architecture_plain}\n\n"
        f"{_format_bill_lines(cleanslate.minimal_physical_bill, lang)}\n"
        "Known Risk Boundaries:\n"
        + "\n".join(f"- {r}" for r in cleanslate.known_risks)
    )

    opt_a = current_block if mapping.option_a == "current" else cleanslate_block
    opt_b = current_block if mapping.option_b == "current" else cleanslate_block

    mechs_text = "\n".join(f"- [{mid}] {desc}" for mid, desc in sanitized.mechanisms_plain)

    if lang == "zh":
        return f"""【阶段 3：匿名双盲架构仲裁法庭】
你在一个完全空白的隔离环境中，**严禁调用任何 shell 命令或文件读取工具**。
下面两套候选方案的来源、历史状态和顺序均已**完全匿名并随机打乱**，请不要猜测哪一个是既有系统——已存在不构成任何优先权。

### 共同部署前提
{premises}

### 共同业务目标
{goals}

### 候选方案 A（Option A）
{opt_a}

### 候选方案 B（Option B）
{opt_b}

### 待逐项审判的额外物理机制清单
{mechs_text}

### 仲裁要求
1. 客观评判在共同业务目标与部署前提下，`Option A` 还是 `Option B` 收益/代价更优（或 `tie`）。注意：**不要把物理次数少当成机械死指标**，重点看多余的写库、跨进程 RPC、镜像表和全局版本号究竟有没有对应真实业务收益。
2. 对清单中的每一项机制（保留原始 `mechanism_id`）亮牌：
   - `red`：找不到业务依据且制造明显复杂度/故障风险，拟直接删除或替换为瞬时/直通方案；
   - `yellow`：可能有潜在现实依据（如查询隔离、多端投递、权限即时撤回），默认精简但需回真实环境举证；
   - `keep`：明显是满足核心业务目标的必要保障。
3. 列出 5–10 条 `verification_questions`：胜出方案落地前必须回真实系统核实的生产反证问题（外部调用方、历史数据兼容、崩溃防丢、快照交接、权限即时性等）。

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文。"""

    return f"""[Stage 3: Anonymous Double-Blind Architecture Court]
You are in a physically isolated empty environment. **DO NOT run any shell commands or read any files.**
The origins, history, and order of Option A and Option B below have been **completely anonymized and randomized**. Do NOT guess which design already exists—incumbency carries zero privilege.

### Shared Deployment Premises
{premises}

### Shared Business Goals
{goals}

### Option A
{opt_a}

### Option B
{opt_b}

### Specific Physical Mechanisms to Adjudicate
{mechs_text}

### Adjudication Rules
1. Judge whether `Option A`, `Option B`, or `tie` achieves a better cost-to-business-value ratio under the shared premises and goals. Do NOT treat raw operation count as a blind metric—judge whether extra DB writes, RPCs, mirror tables, and global version locks buy real business value.
2. Issue a card for EVERY mechanism (keeping exact `mechanism_id`):
   - `red`: no business justification and causes clear complexity/failure risk; recommend removal or replacement with ephemeral/direct delivery.
   - `yellow`: plausible operational rationale (query isolation, multi-client fanout, instant auth revocation); default to simplify unless real-world callers prove necessity.
   - `keep`: essential to preserve core business invariants.
3. Provide 5–10 sharp `verification_questions` that MUST be checked against real production callers, external contracts, data compatibility, crash recovery, and authorization before adoption.

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_verify_prompt(
    issue: str,
    xray: XRayArtifact,
    cleanslate: CleanSlateArtifact,
    verdict: BlindCourtArtifact,
    mapping: BlindMapping,
    lang: str,
) -> str:
    unblinded = mapping.unblind_winner(verdict.winner)
    evidence_map = {m.mechanism_id: m for m in xray.mechanisms}

    cards_lines: list[str] = []
    for mv in verdict.mechanism_verdicts:
        orig = evidence_map.get(mv.mechanism_id)
        ev = orig.repo_evidence if orig else "n/a"
        desc = orig.plain_description if orig else ""
        cards_lines.append(
            f"- [{mv.mechanism_id}] card={mv.card.upper()} | blind_reason={mv.reason}\n"
            f"  plain={desc}\n"
            f"  stage1_repo_evidence={ev}"
        )
    cards_block = "\n".join(cards_lines)
    q_block = "\n".join(f"- {q}" for q in verdict.verification_questions)

    if lang == "zh":
        return f"""【阶段 4：回仓实证反驳与快速落地方案】
你现在回到真实代码仓库（`pwd`，只读模式）。**严禁读取 `pwd` 之外的任何路径（包括 `~/.codex/memories` 等）**。
上游零仓库双盲法庭已经对一套匿名极简方案与本仓库当前物理账单完成了初筛，**注意：盲审方没有看过仓库源码，其红黄牌只是待核实的初筛裁决——你必须基于真实代码、调用方、契约与数据边界做客观实证反驳，既不盲目保旧，也不盲目大拆！**

### 原始故障/问题
{issue}

### 上游双盲裁决摘要（已揭盲）
- 胜出方：`{unblinded}`（`cleanslate` = 零代码白板极简方案，`current` = 当前实现）
- 裁决理由：{verdict.summary}
- 极简方案核心思路：{cleanslate.recommended_architecture_plain}

### 盲审红黄牌清单（附阶段 1 源码线索）
{cards_block}

### 盲审方要求回仓核实的反证清单
{q_block}

### 你的核查与输出任务
1. 针对每一项 `mechanism_id`，到仓库真实代码与契约文档里核查调用方、外部依赖、现有可复用通道（如是否已有内存实时流通道）、历史兼容与权限要求，给出最终裁决 `final_decision`（`delete` / `simplify` / `keep` / `defer`）及确凿源码证据。
2. 给出 `minimal_refactor_plan`（本次能安全、线性、一步到位的最小改造步骤）、`deletion_list`（明确要物理删除的冗余机制/代码）和 `deferred_items`（经举证目前保留或留待后续独立评估的项）。
3. 给出 4–6 条 `regression_assertions`：**可执行的自动化防复发行为断言**，每条必须绑定 `business_basis`（当初的纯业务依据，避免未来业务变化时测试反过来锁死合理演进）。

请严格按提供的 JSON Schema 输出唯一一个合法 JSON 对象，所有 JSON 字符串字段均使用简洁中文。"""

    return f"""[Stage 4: Back-in-Repo Empirical Verification & Minimal Action Plan]
You are back inside the real repository (`pwd`, strictly read-only). **FORBIDDEN to read any path outside `pwd` (including `~/.codex/memories`).**
An upstream zero-repo double-blind court compared an independent clean-slate architecture against this repository's physical cost bill. **Remember: the blind judge has never seen the repo. Treat its red/yellow cards as hypotheses to prove or falsify against real callers, contracts, compatibility, and auth boundaries—neither blindly preserve legacy complexity nor blindly break real consumers.**

### Original Issue
{issue}

### Unblinded Court Summary
- Winner: `{unblinded}` (`cleanslate` = isolated minimal design, `current` = current repo implementation)
- Verdict rationale: {verdict.summary}
- Clean-slate concept: {cleanslate.recommended_architecture_plain}

### Blind Court Mechanism Verdicts (with Stage 1 Code Hints)
{cards_block}

### Production Counter-Evidence Checklist to Verify in Code
{q_block}

### Required Output
1. For EVERY `mechanism_id`, inspect actual callers, contracts, reusable existing channels, data compatibility, and auth requirements in `pwd`, and emit `final_decision` (`delete`, `simplify`, `keep`, or `defer`) backed by concrete file/symbol evidence.
2. Provide `minimal_refactor_plan` (concrete minimal steps to fix the root cause and remove unjustified complexity safely), `deletion_list` (specific obsolete mechanisms/code to physically delete), and `deferred_items`.
3. Provide 4–6 `regression_assertions`: executable behavioral anti-regression tests, each tied explicitly to its `business_basis` so future requirement changes can re-evaluate the test rather than letting tests become a new complexity ratchet.

Return ONLY one valid JSON object strictly conforming to the provided JSON Schema. Write every JSON string value in clear English."""


def build_baseline_prompt(issue: str, lang: str) -> str:
    """Traditional single-context control prompt for reproducible A/B comparisons."""
    if lang == "zh":
        return f"""【对照组：传统单仓直接出方案（只读，严禁读取 pwd 之外的路径）】
请查清当前仓库代码里的根因后，按以下极简架构要求，给我系统性解决、结构上的最简快速方案（只出方案，不修改文件）：
- 让结构更简单、线性、清楚；能用结构解决的问题不要加代码兜底；
- 抽象业务需求，不受现有组织方式限制，有更简等效结构就替换；
- 区分持久业务事实、派生投影与临时执行状态；
- 不加无用兼容、兜底或分布式恢复机制。

### 问题
{issue}"""

    return f"""[Control Group: Traditional Single-Context Repo Proposal (Read-Only, stay strictly inside pwd)]
Inspect the repository in `pwd`, find the root cause, and propose the simplest structural fix (proposal only, do not edit files):
- Prefer simple, linear structure over defensive patches or retries;
- Re-evaluate from business requirements without being constrained by existing internal structure;
- Separate durable business facts, derived projections, and ephemeral execution/display state;
- Avoid unnecessary compatibility layers, fallback paths, or distributed recovery machinery.

### Issue
{issue}"""
