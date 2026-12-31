# RedCard

**给 AI 写出来的过度设计直接亮红牌。**
*用四步物理隔离双盲架构法庭，打破 AI 编程助手的“上下文引力”，控制大型项目复杂度。*

[English](README.md) | 简体中文

---

## 痛点：为什么脱敏问 AI 100% 选极简方案，进项目却写成了过度设计？

你可以立刻和同事做一个 1 分钟对照实验：

开一个空白对话问任意前沿模型：

> “单机 AI 助手前端展示工具执行中进度，方案 A 是内存直推 `best effort` + 最终结果落库；方案 B 是每次进度写库 + 推高全局版本号 + 跨服务 3 次 RPC 镜像同步，哪个更好？”

**几乎 100% 的 AI 都会秒选方案 A。**

可一旦把同一个模型放进真实代码仓库——哪怕你在 `AGENTS.md` 里写满十几条极简架构原则——它依然会**继续维护、捍卫并在方案 B 上叠补丁**。

近期多项实证研究已经直接印证了这一现象：
- **先例支配效应（`Precedent or Intent?`, 2026.10）**：当仓库旧实现与模型默认偏好相反时，编码 Agent 有 **359/360 次跟随旧代码**；仅任务附近的 **3 个文件就能产生 96% 支配力**。
- **增量偏置与删除回避（`RepoDiet / CanItDelete`, 2026）**：模型清理旧逻辑时惯用 `else`/fallback/重试包裹，而不是真正删除。
- **缺乏复杂度痛觉**：人类简化系统是因为工作记忆有限、维护复杂代码会痛苦；AI 写 14 张表的同步代码毫无疲劳感，直到线上并发把服务撞崩。

几百字抽象原则，物理上打不过上下文里几万 tokens 的现存代码。

---

## 解法：四步物理隔离双盲架构体检流水线

`redcard` 不再指望同一个读满旧代码的会话“靠自觉忘掉旧实现”，而是用代码强制执行**物理空目录隔离、自动脱敏去壳、随机顺序双盲仲裁、回仓实证反驳**：

```text
  目标代码仓库（严格只读）
          │
          ▼
 ① 物理链路 X 光机（仓内只读，严禁提修改建议）
    • 提取裸奔物理开销账单（DB 读写、涉及表数、跨进程 RPC、全局版本递增）
    • 剥离技术词，提取纯用户可见业务目标与部署前提
          │
          │  自动 LeakSanitizer（清洗文件路径、仓库名、“现状/旧架构”偏置词）
          ▼
 ② 零仓库白板推导（OS 级全新空临时目录，0 文件、0 命令）
    • 完全看不到旧代码与历史协议
    • 独立输出最简目标架构 + 状态分级表 + 反事实最小物理基线
          │
          │  SystemRandom 随机打乱 Option A / Option B 顺序（防位置偏置）
          ▼
 ③ 匿名双盲法庭（OS 级全新空临时目录，0 文件、0 命令）
    • 不知道哪一套是现有系统，剥离一切历史权威光环
    • 逐项亮出 🔴 红牌（拟删）/ 🟡 黄牌（待举证）/ 🟢 绿牌（保留）
    • 输出回仓反证问题清单
          │
          │  揭盲 + 挂载阶段 1 源码证据
          ▼
 ④ 回仓实证反驳与快速落地方案（仓内只读）
    • 核对真实调用方、契约、历史兼容与权限边界（防止盲目乱拆）
    • 输出最小落地改造步骤、明确删除清单
    • 输出绑定业务依据的可执行防复发断言（防止测试演变成新棘轮）
          │
          ▼
  report.md + 机器校验防泄漏审计徽章（0 commands / 0 leaks）
```

### 核心特性

- **零第三方运行时依赖**：纯 Python 3.10+ 标准库，轻量透明。
- **代码级强制隔离，不靠 AI 自觉**：
  - 阶段 ② 与 ③ 在全新 `tempfile.TemporaryDirectory()` 空目录运行，自动审计原始运行日志，若盲审阶段执行任何命令或仓内阶段读取外部记忆（如 `~/.codex/memories`），默认严格模式直接报错终止。
  - `LeakSanitizer` 自动屏蔽路径、文件名、项目名与“现有系统/旧架构”等暗示词。
- **多引擎可插拔，天然支持跨厂商双盲**：
  - 仓内读写分析（`--repo-runner`）：支持 `codex`、`claude`、`gemini`（只读/plan 模式）。
  - 零代码盲审阶段（`--blind-runner`）：支持 `codex`、`claude`、`gemini` 或 `openai`（任意 OpenAI 兼容 HTTP 接口，如 OpenAI / DeepSeek / OpenRouter / vLLM / Ollama）。
- **支持人类中途核对业务目标**：传入 `--pause-after-xray` 可在阶段 ① 抽出纯业务目标后暂停，确认或修改 `01_xray.json` 后用 `--resume-from` 续跑阶段 ②–④。
- **内置标准 Agent Skill**：[`skill/SKILL.md`](skill/SKILL.md) 可直接安装到 Antigravity、Codex CLI 或 Claude Code。

---

## 快速开始

```bash
git clone https://github.com/xueyu888/redcard.git
cd redcard

# 检查本机可用 CLI / API
uv run redcard check

# 对任意仓库运行只读 4 步盲审体检
uv run redcard audit \
  --repo /path/to/your/repo \
  --issue "三个并行工具上报进度时频繁触发 VersionChangedError 重试并导致服务崩溃" \
  --repo-runner codex \
  --blind-runner codex
```

### 体验内置脱敏可复现 Demo（`examples/progress-storm-demo`）

```bash
# 1. 稳定复现并发进度触发的版本冲突崩溃
python3 examples/progress-storm-demo/runner.py

# 2. 跑对照组（传统单仓直问）
uv run redcard baseline \
  --repo examples/progress-storm-demo \
  --issue "三个并行工具更新进度触发 VersionChangedError 导致 ProjectionSyncService 崩溃，请给结构最简方案。"

# 3. 跑实验组（RedCard 四步物理隔离双盲体检）
uv run redcard audit \
  --repo examples/progress-storm-demo \
  --issue "三个并行工具更新进度触发 VersionChangedError 导致 ProjectionSyncService 崩溃，请给结构最简方案。" \
  --repo-effort medium \
  --blind-effort medium
```

在我们的实机验证中（`codex` / `gpt-6.3-astra` / `medium`，全程 3 分 52 秒），`redcard` 取得了 `✅ VERIFIED (0 leaks)` 隔离审计通过（阶段 ② 与 ③ 均执行 `0` 条命令），双盲法庭自动判废了进度落库、全局版本递增、三步反查与重试崩溃链，回仓实证后输出了完整的 6 步最小改造方案、明确删除清单和 6 条带业务依据溯源的自动化防复发断言。

---

## 适用边界

- **适合**：反复复发的并发/一致性/状态同步故障、多轮迭代后明显变重的核心链路、重大重构前的架构体检。
- **不适合**：日常改错字、局部样式调整或单函数小修（四步独立推理耗时约 3–15 分钟，定位为按需使用的架构手术刀，而非每次提交的常规门禁）。

## 开源协议

[MIT](LICENSE)
