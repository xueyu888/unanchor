# Unanchor

**把你的 AI 编程助手从旧代码的上下文引力里拔出来。**
*你的 AI 为了显示一条进度，搭了一套分布式系统？用带来源标注的物理开销账单、零仓库白板对照、随机匿名评审与回仓实证核验，把过度设计打回原形——同时用强制反转条件提醒团队审慎核验真正有业务依据的持久化机制。*

[English](README.md) | 简体中文

---

## 为什么做 Unanchor

开一个空白对话问前沿模型：“单机 AI 助手展示临时执行进度，应该内存直推 `best effort` + 最终结果落库，还是每次进度写库 + 推高全局版本号 + 3 次顺序 RPC 镜像同步？”模型通常会立刻选前者。

但在我们自己的大型存量仓库工程实践中——哪怕在 `AGENTS.md` 里写满极简原则——编码 Agent 依然频繁**沿着旧结构继续加补丁**。相关实证研究从侧面揭示了背后的上下文引力：

- **先例支配效应**：实证研究 *Precedent or Intent?*（[arXiv:2610.38244](https://arxiv.org/abs/2610.38244)，2026.10）在其多模型、多仓库受控实验中发现，当附近已有代码与模型默认偏好冲突时，编码 Agent 在 **359/360 次实验中跟随旧代码**；任务附近 3 个本地支撑文件的采纳率高达 **96%**（远端同类文件仅 4%）。（论文同时指出，在部分受控场景中明确写清优先级规则能显著提高遵循率，但在复杂存量代码里抽象原则仍常与大量旧实现争夺注意力。）
- **增量偏置**：面对冗余的同步层、镜像表或重试循环，模型倾向于外包一层 fallback / 重试 / 兜底，而不是质疑整套机制本身是否该存在。

`unanchor` 不再指望同一个读满旧代码的会话“靠自觉忘掉旧实现”，而是用 **4 阶段 CLI 流水线**把物理取证、零仓库白板推导、随机匿名比较（隐藏方案来源与账单来源标签）与回仓实证拆开执行：为每项机制产出 **🔴 红牌 / 🟡 黄牌 / 🟢 绿牌**、带**证据来源标签**的逐动作物理账单（`Measured` / `Inferred` / `Estimated` / `Unknown`），以及强制非空的 **`Reconsider If` 反转条件**，帮助团队在删除代码前看清真实业务边界。

---

## 10 秒零成本看真实报告（免 Key、0 Token）

仓库已打包三份真实运行报告，直接离线回放（全局安装后在任意目录均可运行；采集于更名为 `unanchor` 之前，模型分析正文原样保留）：

```bash
git clone https://github.com/xueyu888/unanchor.git
cd unanchor

# 1. 过度设计正例：3 个并行工具在手工触发复现下产生 26 次实测 SQLite 写、6 次版本递增、0 次 UI 更新
uv run unanchor demo --case progress-storm

# 2. 无提示反向用例：付费非幂等 $0.05/份文档 OCR 批处理 ->
#    源码无任何答案暗示注释，Unanchor 依然保留 SQLite 持久化断点，同时揪出 :memory: 默认值与 MAX 跳号等真 Bug
uv run unanchor demo --case durable-checkpoint

# 3. 强中立单上下文基线（同一仓库、同一 issue、同一模型与推理档位，供透明对比）
uv run unanchor demo --case baseline
```

也可以直接在 GitHub 上查看完整原始报告（三组均使用 `codex`、`gpt-6.3-astra`、`medium`、`--lang en` 实跑产出）：
- **[`progress-storm-audit.md`](src/unanchor/sample_reports/progress-storm-audit.md)** — `examples/progress-storm-demo` 四阶段审计实跑报告（3 分 49 秒，完整命令遥测，阶段 2–3 均为 0 命令）。
- **[`durable-checkpoint-audit.md`](src/unanchor/sample_reports/durable-checkpoint-audit.md)** — `examples/durable-checkpoint-demo` 无提示反向用例实跑报告（2 分 55 秒，完整命令遥测，阶段 2–3 均为 0 命令）。
- **[`progress-storm-baseline.md`](src/unanchor/sample_reports/progress-storm-baseline.md)** — `examples/progress-storm-demo` 强中立单上下文基线报告（完全相同的 `--issue`，3 分 14 秒）。

### 真实运行结果节选

**用例 A：并发进度与同步风暴（`examples/progress-storm-demo`，6 个文件 / 含测试与文档约 500 行）**
运行手工触发确定性复现脚本 `python3 examples/progress-storm-demo/runner.py`（通过 `sqlite3.set_trace_callback` 追踪真实 SQL 语句），3 个并行工具触发 **21 次实测 SQLite 读、26 次实测 SQLite 写、6 次模拟 RPC、6 次全局版本递增、0 次 UI 更新** 后抛出模拟的 `FatalProjectionCrash` 异常（脚本捕获并正常退出 `0`）。场景 2 把全部临时进度替换成**正常的持久化最终结果**，这套 3-RPC 反查协议**依然以完全相同的开销崩溃**。在自动订阅模式下（见 `examples/progress-storm-demo/test_demo.py`），前期与交错写入会先送达部分 UI 快照（5 次更新），随后 `FatalProjectionCrash` 逃逸出写入方并导致下游订阅者漏掉第 3 条事件（实收 `[1, 2, 4, 5, 6]`）。两个演示库均默认使用 `:memory:`。

| 机制 | 匿名初筛（Stage 3 原记录） | 回仓终裁 | 仓库证据摘要 | 反转条件（Reconsider If） |
| --- | --- | --- | --- | --- |
| `M1` 工具行稳定主键（`item_id`） | 🟢 KEEP | **`keep`** | `store.py:60-69` 主键支撑逐工具行展示（`BUSINESS_GOALS.md:9-11`）；需补齐顺序位与终态保护。 | 产品取消逐工具行与单次调用恢复需求。 |
| `M4` 共享 `threads.revision` 递增 | 🔴 RED | **`delete`** | 进度与结果共用递增路径（`store.py:153-163`）；双场景均触发 6 vs 7 冲突；`PROTOCOL.md` 标明为历史实现。 | 存在已确认消费者依赖全会话单调版本号同步。 |
| `M6` 3 步顺序反查 | 🔴 RED | **`delete`** | 三次独立加锁查询（`store.py:175-216`）；任意并行提交均会打破一致性。 | 数据分属不同存储且无法提供统一事务快照读。 |
| `M9` 镜像库 + Outbox 写入 | 🔴 RED | **`delete`** | 每次拉取额外写 N+2 行（`projection_sync.py:37-57,101-120`）；无代码用于展示、重放或恢复。 | 业务契约新增独立可读投影库或持久化外发保证。 |

**用例 B：反向用例——付费非幂等 OCR 断点（`examples/durable-checkpoint-demo`）**
如果工具只会“逢持久化就亮红牌”，在真实生产里非常危险。在这个**源码零暗示注释**、处理 5,000 份文档且每份文档调用收费 \$0.05 的非幂等外部 OCR API 案例里（丢失 3,800 份进度意味着最多重扣 \$190），Unanchor 的回仓结论明确指出：

> **保留 SQLite 持久化断点与账单凭据**（保护 \$250 批次任务，防止在完成 3,800 份后重启产生高达 \$190 的重复扣费）。

它保留了完成态与账单的原子提交边界（`M5`：🟢 KEEP → **`keep`**），在保留 SQLite 持久化的同时要求显式落盘路径替代默认 `:memory:`（`M1`），并揪出源码里的真 Bug（无校验 `MAX` 允许跳过未完成的第 0 份、`INSERT OR IGNORE` 吞掉冲突发票号、未完成即可 `complete_job`）。

> **关于实验边界的坦诚说明**
> 在仅 6 个文件、含测试约 500 行且自带清晰 `BUSINESS_GOALS.md` 的合成 Demo（`examples/progress-storm-demo`）上，用同等中立提示词跑强单上下文基线（`unanchor baseline`，见 [`progress-storm-baseline.md`](src/unanchor/sample_reports/progress-storm-baseline.md)）**同样能找到两个根因并建议下线 `ProjectionSyncService`**。在这类小仓库上，`unanchor audit` 带来的直接价值是结构化的红黄绿卡片（含不可篡改的 Stage 3 初筛记录）、带来源标注的物理成本账单、强制反转条件与跨模型匿名比较；而在数百文件的大型存量仓库中量化“4 阶段隔离相比强单上下文基线的胜率提升”，是下一步公开基准评测的目标——欢迎提供真实的存量案例与 PR。

---

## 四步流水线如何运作

```text
  目标代码仓库（只读 CLI）
          │
          ▼
 ① 物理链路 X 光机（仓内执行，禁止提修改建议）
    • 提取逐动作物理开销账单（标明 Measured / Inferred / Unknown）
    • 剥离技术实现词，提取纯用户可见业务目标与部署前提
          │
          │  LeakSanitizer（尽力正则清洗路径、仓库名、“现状/旧架构”措辞）
          ▼
 ② 零仓库白板推导（OS 级全新空临时目录）
    • 独立空目录（位于 --repo 之外，受对应 Runner 工具控制约束）
    • 对状态做三层分级：durable_fact / ephemeral_best_effort / derived_view
    • 独立输出最简设计与估算物理开销（仅允许 Estimated / Unknown）
          │
          │  SystemRandom().choice(...) 隐藏账单来源标签并随机排列 A / B
          ▼
 ③ 随机匿名比较（OS 级全新空临时目录）
    • 隐藏方案来源与账单来源标签，使用完全一致的展示结构
    • 逐项产出不可改写的 🔴 红牌 / 🟡 黄牌 / 🟢 绿牌 + 强制 Reconsider If
    • 生成回仓反证问题清单
          │
          │  揭盲 + 挂载阶段 ① 仓库证据
          ▼
 ④ 回仓实证核验（仓内执行）
    • 核对真实调用方、契约、兼容与权限边界
    • 不可篡改阶段 ③ 初筛牌色，且必须 1:1 覆盖全部机制 ID
    • 输出最小改造步骤、明确删除清单与绑定业务依据的建议回归断言
          │
          ▼
  report.md + 执行环境与命令遥测审计
```

### 核心工程特性

- **零第三方运行时依赖**：纯 Python 3.10+ 标准库。
- **OS 级目录分离（执行前预检）**：阶段 ② 与 ③ 在全新 `tempfile.TemporaryDirectory()` 空目录执行，且在启动 Runner **之前**即校验路径不与 `--repo` 重叠，避免先调模型后报错。
- **初筛裁决单一事实源与严格数据模型校验**：阶段 ④ 的 JSON Schema 不包含 `blind_card`，报告中的初筛牌色严格取自阶段 ③ 原记录；核心数据模型（`PhysicalActionCost`、`CleanSlateArtifact`、`BlindCourtArtifact`、`VerifyArtifact`）跨阶段强制校验机制 ID 1:1 完整一致、非空 `reconsider_if`、非负整数计数（拒绝负数/浮点/布尔），且阶段 ② 禁止自报 `measured`。
- **诚实遥测，不把“未观测”当成“0 命令”**：
  - `StageTrace.command_observation` 默认值即为 `not_observed`；
  - `CodexRunner` 仅在 JSONL 生命周期完整（`thread.started` + 完整配对的 `turn.started`/`turn.completed` 且无损坏事件）时标为 `observed`，同时捕获 Shell 命令（`item.started`/`item.completed`）与非 Shell 外部工具调用（如 `mcp_tool_call`、`web_search`），严格模式下盲审出现未授权外部工具调用即中止；
  - `ClaudeRunner` 在盲审阶段传 `--tools ""` 禁用内置工具，但由于 `--tools` 不覆盖 MCP 工具且未解析命令遥测，诚实标注为 `builtin_tools_disabled`（**部分遥测**）；
  - 终端进度、Markdown 报告与 `summary.json` 全部通过同一个 `format_command_observation()` 函数格式化，未观测阶段绝不打印 `commands=0`。
- **尽力脱敏与匿名边界**：`LeakSanitizer` 基于正则尽力清洗路径、文件名、仓库名、行内来源标签（`[measured]`/`[estimated]`）与偏置词，阶段 ③ 隐藏结构化 `cost_basis` 标签并随机排列 A/B 顺序（技术内容本身仍可能带隐含线索，工具承诺“隐藏来源标签与随机顺序比较”，不做密码学级盲审宣称）。
- **安全暂停与无损续跑**：`--pause-after-xray` 在阶段 ① 后以退出码 `0` 正常暂停，审阅修订 `01_xray.json` 后用 `--resume-from <run_dir>` 续跑（仅在显式传入 `--confirm-goals` 时阶段 ④ 才将其视为人工审阅确认的目标，普通续跑默认仍按待核实假设处理）；每次续跑都会分配全新运行目录（绝不覆盖历史目录），并严格校验 `run_meta.json` 中的 `repo_root`、`issue` 与 `git_head`。
- **标准 Agent Skill**：内置符合 Agent Skills 目录规范的 [`skills/unanchor-arch-audit/SKILL.md`](skills/unanchor-arch-audit/SKILL.md)。

---

## Runner 能力与遥测矩阵

运行 `unanchor check` 可查看本机已安装的引擎、遥测模式与凭据状态。

| Runner | 适用阶段 | 只读 / 工具控制 | 命令遥测 | 说明 |
| --- | --- | --- | --- | --- |
| `codex` | 仓内 (1, 4) & 盲审 (2, 3) | `--sandbox read-only` | `observed`（JSONL 生命周期完整时为**完整**；空/损坏降级为 `not_observed`） | 解析 `codex exec --json` 的 Shell 命令（`command_execution`）及非 Shell 外部工具调用（`mcp_tool_call`、`web_search` 等）；需要完整遥测时的首选。 |
| `claude` | 仓内 (1, 4) & 盲审 (2, 3) | 仓内 `--permission-mode plan`；盲审 `--tools ""` | 盲审 `builtin_tools_disabled` / 仓内 `not_observed`（**部分**） | `--tools ""` 仅禁用内置工具，不覆盖外部 MCP 工具，报告诚实标注为 `partial`。 |
| `gemini` | 仓内 (1, 4) & 盲审 (2, 3) | 仓内 `--approval-mode plan`；盲审空临时目录 | `not_observed`（**部分**） | 尚未解析结构化命令日志，报告诚实标注为 `partial`。 |
| `openai` | 仅盲审 (2, 3) | 纯 HTTP `chat/completions`（请求不传任何工具） | `disabled_by_cli`（**完整**） | 固定发送 `response_format: {type: "json_schema", strict: true}`；已按 OpenAI Structured Outputs 设计，第三方兼容网关/模型需支持严格 `json_schema`（仅支持 `json_object` 的端点不保证可用）。 |

### 数据流向与本地输出提醒

- 使用跨厂商 `--blind-runner`（如 `--blind-runner openai`）时，阶段 ① 提取的部署前提、业务目标与白话摘要会被发送到对应的模型服务商。
- 默认输出目录 `--out .unanchor-runs` 会在本地保存提示词、原始回复、JSON 中间产物与事件日志；建议将 `.unanchor-runs/` 加入 `.gitignore`，或将 `--out` 指向仓库外部路径（例如 `/tmp/unanchor-runs`）。

---

## 安装与使用

### 安装

```bash
# 使用 uv 全局安装（已通过 package-data 打包离线报告，在任意目录均可运行 `unanchor demo`）
uv tool install git+https://github.com/xueyu888/unanchor.git

# 或本地克隆运行
git clone https://github.com/xueyu888/unanchor.git
cd unanchor
uv run unanchor check
```

### 对你的仓库运行体检

```bash
# 全程使用本机 Codex CLI（完整命令遥测）
unanchor audit \
  --repo /path/to/your/repo \
  --issue "并行工具调用频繁触发 VersionChangedError 重试并导致同步服务崩溃" \
  --repo-runner codex \
  --blind-runner codex \
  --out /tmp/unanchor-runs

# 跨模型匿名比较（Claude 查仓；OpenAI Structured Outputs 执行零工具盲审阶段 2 & 3）
export OPENAI_API_KEY="sk-..."
unanchor audit \
  --repo /path/to/your/repo \
  --issue "单次文档上传触发大量写库与跨服务同步跳数" \
  --repo-runner claude \
  --blind-runner openai \
  --blind-model gpt-4.1 \
  --out /tmp/unanchor-runs

# 同一仓库跑强中立单上下文基线，做透明对照
unanchor baseline \
  --repo /path/to/your/repo \
  --issue "并行工具调用频繁触发 VersionChangedError 重试并导致同步服务崩溃" \
  --out /tmp/unanchor-runs
```

### 本地运行 Demo 与测试

```bash
# 复现双根因崩溃 Demo（基于 sqlite3.set_trace_callback 实测 SQL 读写）
python3 examples/progress-storm-demo/runner.py

# 运行完整单元测试（22 项：脱敏、提示词中立性、Codex 生命周期与 MCP 检测、执行前目录隔离预检、
# Stage 3 不可篡改性、无损暂停续跑、Markdown 链接完整性、双 Demo 与离线 CLI 回放）
uv run python -m unittest discover -s tests -v
```

---

## 适用边界

- **适合**：反复复发的并发 / 版本冲突 / 状态同步故障、明显变重的核心链路、重大重构前的架构体检（尤其需要回仓实证与反转条件护栏的场景）。
- **不适合**：日常改错字、局部样式调整或单函数小修。完整四步体检通常耗时 3–15 分钟，定位为按需使用的架构手术刀，而非每次提交的常规门禁。

## 开源协议

[MIT](LICENSE)
