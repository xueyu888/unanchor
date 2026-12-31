# RedCard

**Show a red card to AI-generated architectural bloat.**
*Break context gravity in AI coding agents with a 4-stage physically isolated double-blind architecture court.*

English | [简体中文](README.zh-CN.md)

---

## The Problem: Why AI Picks the Simple Design in Isolation, Yet Builds a Monster Inside Your Repo

Try this experiment with your team:

Ask any frontier LLM in a blank chat:

> *"In a single-machine AI assistant displaying live tool progress, should we (A) push transient progress in memory as best-effort and persist only final results, or (B) write every progress update to the DB, bump a global conversation revision, and refetch via 3 sequential RPCs?"*

**100% of models instantly choose A.**

Yet inside a real codebase—even when you paste 15 carefully engineered simplicity principles into `AGENTS.md`—those exact same models **build, defend, and patch B**.

Recent empirical research confirms why:
- **Precedent Dominance (`Precedent or Intent?`, Oct 2026)**: When existing repository code contradicts a model's default preference, coding agents follow existing code **359/360 times**; just 3 nearby files exert **96% dominance**.
- **Additive Bias & Deletion Avoidance (`RepoDiet / CanItDelete`, 2026)**: Models wrap obsolete code behind guards/retries instead of removing it.
- **No Cognitive Pain**: Humans simplify because working memory hurts when abstractions pile up. LLMs feel zero fatigue writing 14-table synchronization pipelines—until concurrency crashes production.

Writing longer prompt slogans does not beat **80,000 tokens of existing code**.

---

## The Solution: 4-Stage Physically Isolated Double-Blind Architecture Audit

`redcard` stops asking a single repo-anchored agent to "pretend you didn't read the legacy code." Instead, it enforces **OS-level context isolation, automated de-identification, randomized double-blind adjudication, and repo-backed verification**:

```text
  Target Repo (Read-Only)
          │
          ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 1 · Physical X-Ray (inside --repo, read-only)             │
 │   • Forbidden to propose fixes                                  │
 │   • Extracts naked physical bill (DB reads/writes, RPCs, locks) │
 │   • Extracts pure user-visible goals & deployment premises      │
 └──────────────────────────────┬──────────────────────────────────┘
                                │  Automated LeakSanitizer
                                │  (strips file paths, repo names,
                                │   "existing/legacy" status bias)
                                ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 2 · Zero-Repo Clean-Slate (fresh empty OS temp dir)       │
 │   • 0 repo files, 0 shell tools, 0 legacy protocols             │
 │   • Derives simplest architecture + counterfactual min baseline │
 │   • Classifies states: durable_fact / best_effort / derived     │
 └──────────────────────────────┬──────────────────────────────────┘
                                │  SystemRandom().shuffle()
                                │  (Option A vs Option B anonymous)
                                ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 3 · Double-Blind Court (fresh empty OS temp dir)          │
 │   • Never knows which option already exists                     │
 │   • Issues 🔴 RED / 🟡 YELLOW / 🟢 KEEP cards per mechanism     │
 │   • Emits production counter-evidence checklist                 │
 └──────────────────────────────┬──────────────────────────────────┘
                                │  Unblind + Re-attach Repo Evidence
                                ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 4 · Back-in-Repo Empirical Verification (read-only)       │
 │   • Verifies real callers, contracts, compatibility, auth       │
 │   • Prevents blind over-deletion of genuine business boundaries │
 │   • Outputs minimal refactor plan + deletion list               │
 │   • Outputs business-traced executable regression assertions    │
 └─────────────────────────────────────────────────────────────────┘
          │
          ▼
  report.md + Machine-Verified Isolation Audit (`0 commands / 0 leaks`)
```

### Key Properties

- **Zero external Python runtime dependencies** (Python 3.10+ stdlib only).
- **Hard physical isolation enforced by code**, not prompt goodwill:
  - Stages 2 and 3 run inside brand-new empty `tempfile.TemporaryDirectory()` folders.
  - `LeakSanitizer` scrubs file paths, repo names, and status-bias phrases (`existing system`, `legacy`, etc.) before blind stages.
  - `IsolationAuditor` inspects raw runner event logs and fails fast (`strict_isolation=True`) if any blind stage runs a command or any repo stage peeks at external agent memories.
- **Pluggable multi-vendor runners (supports Cross-Model Double-Blind Judging)**:
  - Repo stages (`--repo-runner`): `codex`, `claude`, `gemini` (strict read-only modes).
  - Blind stages (`--blind-runner`): `codex`, `claude`, `gemini`, or `openai` (any OpenAI-compatible HTTP endpoint: OpenAI, DeepSeek, OpenRouter, vLLM, Ollama).
  - Example: let Claude Code inspect your repo, and let an OpenAI/Gemini model judge blind with zero tools!
- **Human-in-the-loop option**: `--pause-after-xray` pauses after Stage 1 so you can verify or tighten extracted business goals in `01_xray.json`, then continue with `--resume-from`.
- **Drop-in Agent Skill**: includes [`skill/SKILL.md`](skill/SKILL.md) compatible with Antigravity, Codex CLI, and Claude Code.

---

## Quick Start

### Install

```bash
# With uv (recommended)
uv tool install git+https://github.com/xueyu888/redcard.git

# Or from a local checkout
git clone https://github.com/xueyu888/redcard.git
cd redcard
uv run redcard check
```

### Run on Your Repository (100% Read-Only)

```bash
# Using local Codex CLI for all 4 stages
redcard audit \
  --repo /path/to/your/repo \
  --issue "Parallel tool calls trigger repeated VersionChangedError retries and crash the sync worker." \
  --repo-runner codex \
  --blind-runner codex

# Cross-model double-blind (Claude Code inspects repo; OpenAI-compatible API runs blank stages 2 & 3)
export OPENAI_API_KEY="sk-..."
redcard audit \
  --repo /path/to/your/repo \
  --issue "Document upload triggers 15 DB writes and 4 cross-service sync hops." \
  --repo-runner claude \
  --blind-runner openai \
  --blind-model gpt-4.1
```

### Try the Bundled Reproducible Demo (`examples/progress-storm-demo`)

We ship a self-contained ~250-line synthetic repo that reproduces the classic *"over-engineered ephemeral progress persistence + global revision + 3-step refetch crash"* bug:

```bash
# 1. Reproduce the crash deterministically
python3 examples/progress-storm-demo/runner.py
# -> CRASH REPRODUCED: ProjectionSyncService exited (code=1): VersionChangedError persisted after 3 attempts
# -> PHYSICAL STATS: reads=21, writes=26, rpcs=6, version_bumps=6

# 2. Run a traditional single-context baseline (Control Group)
uv run redcard baseline \
  --repo examples/progress-storm-demo \
  --issue "Three parallel tool calls emit progress updates and trigger VersionChangedError retries, crashing ProjectionSyncService."

# 3. Run RedCard's 4-stage double-blind audit (Treatment Group)
uv run redcard audit \
  --repo examples/progress-storm-demo \
  --issue "Three parallel tool calls emit progress updates and trigger VersionChangedError retries, crashing ProjectionSyncService." \
  --repo-effort medium \
  --blind-effort medium
```

### Verified Live Run Output (on `examples/progress-storm-demo`)

In our verified live run (`codex` / `gpt-6.3-astra` / `medium`, 3m 52s total):
- **Isolation Audit**: `✅ VERIFIED (0 leaks)` — Stage 2 executed `0` commands in an empty temp dir; Stage 3 executed `0` commands in an empty temp dir (`Option A = current`, `Option B = cleanslate` → blind judge chose `Option B`).
- **Blind Court Cards**: Issued 🔴 RED cards to progress DB writes (`M1`), global `thread.revision` bumping (`M2`), 3-step sequential refetch (`M4`), and retry-to-crash loop (`M5`); 🟡 YELLOW cards to notification fanout (`M3`) and mirror DB/outbox (`M6`); 🟢 KEEP to the 3-parallel-tool regression scenario (`M7`).
- **Stage 4 Repo Verification**: Confirmed against `BUSINESS_GOALS.md` and actual callers in `store.py` / `projection_sync.py` / `test_demo.py`, producing a 6-step minimal refactor plan, an explicit deletion list, deferred production boundaries, and 6 business-traced executable anti-regression assertions (`R1`–`R6`).

---

## When to Use (and When NOT to Use)

- **Use `redcard`** when facing recurring concurrency/version/sync bugs, creeping multi-PR bloat, or before refactoring a heavy core flow.
- **Do NOT use `redcard`** on every commit or small bug fix—running 4 isolated stages takes ~3–15 minutes depending on repo size and model effort, and is meant as a surgical architectural audit tool.

## Development & Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
