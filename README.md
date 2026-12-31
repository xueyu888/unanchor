# Unanchor

**Unanchor your AI coding agent from legacy code.**
*Did your AI just build a distributed system for a progress bar? Audit overengineered code paths with provenance-tagged physical cost bills, fresh-context first-principles comparison, randomized anonymous verdicts, and back-in-repo verification.*

English | [简体中文](README.zh-CN.md)

---

## Why Unanchor Exists

In a blank chat, frontier LLMs usually reject writing temporary UI progress to a database, bumping a global conversation revision on every tick, and refetching full snapshots via 3 sequential RPCs.

In our own production engineering work on dense brownfield codebases—even with explicit simplicity guidelines in `AGENTS.md`—we repeatedly observed coding agents **keeping, defending, and patching around** those exact mechanisms. Empirical research helps explain the underlying gravity:

- **Precedent dominance**: In controlled trials across coding agents and repositories (*Precedent or Intent?*, [arXiv:2610.38244](https://arxiv.org/abs/2610.38244), Oct 2026), when nearby repository code contradicted a model's default preference, agents followed existing code in **359/360 trials**, with 3 local supporting files exerting **96% adoption** vs. 4% for distant files. (The paper also shows that explicit priority rules substantially improve compliance in parts of those controlled settings, though general simplicity rules still compete with dense surrounding legacy code in practice.)
- **Additive bias**: Instead of questioning whether a synchronization layer or mirror table belongs there, agents tend to add retries, caches, fallback branches, and guards on top of it.

`unanchor` does not ask one repo-anchored chat to "pretend you didn't read the legacy code." It runs a **4-stage CLI pipeline** that separates physical fact-finding, fresh-context design, randomized anonymous comparison (with provenance tags hidden), and back-in-repo verification—producing mechanism-by-mechanism **🔴 RED / 🟡 YELLOW / 🟢 KEEP** cards, **provenance-tagged physical cost bills** (`Measured` / `Inferred` / `Estimated` / `Unknown`), and mandatory **`Reconsider If`** reversal conditions so teams review real business justification before deleting anything.

---

## See Real Audits in 10 Seconds (Zero API Keys, Zero Tokens)

Replay three real sample reports committed in this repository right from your terminal (works from any directory after install; recorded right before renaming the package to `unanchor`, with verbatim model findings):

```bash
git clone https://github.com/xueyu888/unanchor.git
cd unanchor

# 1. Overengineering case: 3 parallel tools -> 26 measured SQLite writes, 6 version bumps, 0 UI updates (manual harness)
uv run unanchor demo --case progress-storm

# 2. Reverse case (hint-free source code): paid non-idempotent $0.05/doc OCR worker ->
#    Unanchor keeps durable SQLite checkpoints while flagging real bugs (:memory: default, MAX gap-skip)
uv run unanchor demo --case durable-checkpoint

# 3. Strong single-context baseline on the exact same repo, issue, model, and effort (for transparent comparison)
uv run unanchor demo --case baseline
```

Or read the exact committed reports directly on GitHub (all recorded with `codex`, `gpt-6.3-astra`, `medium`, `--lang en`):
- **[`progress-storm-audit.md`](src/unanchor/sample_reports/progress-storm-audit.md)** — Full 4-stage audit on `examples/progress-storm-demo` (3m 49s, full command telemetry, 0 commands in Stages 2–3).
- **[`durable-checkpoint-audit.md`](src/unanchor/sample_reports/durable-checkpoint-audit.md)** — Hint-free reverse-case 4-stage audit on `examples/durable-checkpoint-demo` (2m 55s, full command telemetry, 0 commands in Stages 2–3).
- **[`progress-storm-baseline.md`](src/unanchor/sample_reports/progress-storm-baseline.md)** — Strong neutral single-context baseline on `examples/progress-storm-demo` using the exact same `--issue` (3m 14s).

### Excerpt From Real Sample Outputs

**Case A — Overengineered Progress & Sync Storm (`examples/progress-storm-demo`, 6 files / ~500 lines including tests & docs)**
In our deterministic manual-trigger repro (`python3 examples/progress-storm-demo/runner.py`, traced via `sqlite3.set_trace_callback`), 3 parallel tool calls trigger **21 measured SQLite reads, 26 measured SQLite writes, 6 simulated RPCs, 6 global revision bumps, and 0 UI updates** before raising a simulated `FatalProjectionCrash` exception (caught by the demo script, which exits `0`). Crucially, Scenario 2 replaces all temporary progress updates with **durable final tool results**—and the exact same 3-RPC sync protocol **still fails identically**. With automatic subscription enabled (`examples/progress-storm-demo/test_demo.py`), earlier/sibling events deliver partial UI snapshots (5 updates) before `FatalProjectionCrash` escapes the writer and skips a downstream subscriber (`[1, 2, 4, 5, 6]`, dropping sequence `3`). Both demo stores default to `:memory:`.

| Mechanism | Blind Card (Stage 3) | Final Decision | Repo Evidence (Summary) | Reconsider If |
| --- | --- | --- | --- | --- |
| `M1` Stable tool row identity (`item_id`) | 🟢 KEEP | **`keep`** | Primary key in `store.py:60-69`; supports per-tool rows (`BUSINESS_GOALS.md:9-11`); add immutable order & terminal guards. | Product removes individual tool rows and per-invocation restoration. |
| `M4` Shared `threads.revision` bump | 🔴 RED | **`delete`** | Incremented for both progress & final results (`store.py:153-163`); causes mismatch 6 vs 7 in both modes; `PROTOCOL.md` marks it historical. | A confirmed consumer requires conversation-wide ordered revisions. |
| `M6` 3-step sequential refetch | 🔴 RED | **`delete`** | Three independently locked reads (`store.py:175-216`); any interleaved sibling commit breaks it. | Separate data owners cannot share one consistent snapshot read. |
| `M9` Mirror DB + outbox writes | 🔴 RED | **`delete`** | Writes N+2 rows per retrieval (`projection_sync.py:37-57,101-120`); never read for display, replay, or recovery. | An independently available read store or guaranteed outbox becomes a business contract. |

**Case B — Reverse Case: Paid Non-Idempotent OCR Checkpoints (`examples/durable-checkpoint-demo`)**
A naive "always delete persistence" tool is dangerous in production. With zero answer-hinting comments in `worker.py`, on a single-machine worker calling a paid non-idempotent \$0.05/document OCR API over 5,000 documents (where losing 3,800 completed docs risks up to \$190 in repeat charges), Unanchor's verdict is:

> *"Keep durable SQLite checkpointing and billing evidence. They protect a \$250 job and prevent up to \$190 in repeat charges after 3,800 completed documents."*

It kept atomic completion & billing persistence (`M5`: 🟢 KEEP → **`keep`**), retained SQLite durability while requiring an explicit file path instead of `:memory:` (`M1`), and caught real bugs in `worker.py` (unchecked `MAX` skipping unfinished document 0, `INSERT OR IGNORE` swallowing conflicting invoice refs, and premature `complete_job`).

> **Honest Note on What Small Demos Show (and Don't Show)**
> On the 6-file synthetic `progress-storm-demo` (where `BUSINESS_GOALS.md` sits right next to ~500 lines of code/tests), a strong neutral single-context review (`unanchor baseline`, see [`progress-storm-baseline.md`](src/unanchor/sample_reports/progress-storm-baseline.md)) **also** identifies both root causes and recommends retiring `ProjectionSyncService`. On small clean repos, `unanchor audit` mainly contributes structured per-mechanism cards with immutable Stage 3 history, provenance-tagged physical cost bills, mandatory `Reconsider If` reversal conditions, and cross-model comparison. Quantifying how much 4-stage isolation outperforms strong single-context prompts across large multi-hundred-file brownfield repositories is an open evaluation milestone—real brownfield case studies and PRs are welcome.

---

## How the 4-Stage Pipeline Works

```text
  Target Repo (Read-Only CLI)
          │
          ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 1 · Physical X-Ray (inside --repo)                        │
 │   • Forbidden to propose fixes                                  │
 │   • Records per-action physical costs (Measured/Inferred/Unknown)│
 │   • Extracts user-visible business goals & deployment premises  │
 └──────────────────────────────┬──────────────────────────────────┘
                                │  LeakSanitizer (best-effort regex)
                                │  scrubs file paths, repo names,
                                │  and "existing/legacy" wording
                                ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 2 · Fresh-Context Clean-Slate (empty OS temp dir)         │
 │   • Fresh empty directory outside --repo (runner-scoped tools)  │
 │   • Classifies states: durable_fact / ephemeral / derived_view  │
 │   • Derives simplest design + estimated per-action costs        │
 └──────────────────────────────┬──────────────────────────────────┘
                                │  SystemRandom().choice(...)
                                │  hides cost_basis & randomizes A/B
                                ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 3 · Randomized Anonymous Comparison (empty OS temp dir)   │
 │   • Identical headings, source & provenance labels hidden       │
 │   • Issues immutable 🔴 RED / 🟡 YELLOW / 🟢 KEEP + Reconsider If│
 │   • Generates counter-evidence checklist for repo verification  │
 └──────────────────────────────┬──────────────────────────────────┘
                                │  Unblind + Re-attach Repo Evidence
                                ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │ Stage 4 · Back-in-Repo Empirical Verification (inside --repo)   │
 │   • Checks real callers, contracts, compatibility, auth         │
 │   • Cannot rewrite Stage 3 cards; must cover every mechanism ID │
 │   • Emits action plan, deletion list & proposed regression specs│
 └─────────────────────────────────────────────────────────────────┘
          │
          ▼
  report.md + Execution & Command Telemetry Audit
```

### Core Engineering Properties

- **Zero third-party Python runtime dependencies** (Python 3.10+ stdlib only).
- **OS-level workspace separation (verified pre-execution)**: Stages 2 and 3 execute inside fresh empty `tempfile.TemporaryDirectory()` directories outside `--repo`, validated *before* invoking the runner so overlapping temp paths abort before any model call.
- **Immutable Stage 3 verdicts & strict schema validation**: Stage 4 cannot rewrite Stage 3's blind card, drop mechanisms, or emit blank `reconsider_if` fields. Core data models (`PhysicalActionCost`, `CleanSlateArtifact`, `BlindCourtArtifact`, `VerifyArtifact`) enforce a 1-to-1 mechanism join across Stages 1, 3, and 4 and reject negative/float/bool physical counts or Stage 2 claiming `measured`.
- **Honest telemetry—never fake "0 commands"**:
  - `StageTrace.command_observation` defaults to `not_observed`.
  - `CodexRunner` marks `observed` **only** when the JSONL lifecycle is complete (`thread.started`, balanced `turn.started`/`turn.completed`, 0 malformed events), captures shell commands (`item.started` & `item.completed`) **and** non-shell external tool calls (`mcp_tool_call`, `web_search`, etc.), and aborts blind stages on unexpected external tool use in strict mode.
  - `ClaudeRunner` passes `--tools ""` on blind stages (disabling built-in tools) and honestly reports `builtin_tools_disabled` (**Partial** telemetry) because `--tools` does not govern MCP tools and shell telemetry is not parsed.
  - CLI progress, `report.md`, and `summary.json` all format telemetry through the single `format_command_observation()` helper so unobserved stages never print `commands=0`.
- **Best-effort de-identification**: `LeakSanitizer` uses regex rules to scrub paths, filenames, repo names, inline provenance tags (`[measured]`/`[estimated]`), and status-bias phrasing, and Stage 3 hides structured `cost_basis` labels before comparison. (As with any text comparison, architectural content itself may still carry implicit clues; Stage 3 promises randomized order and hidden source labels, not cryptographic blindness.)
- **Safe pause & non-destructive resume**: `--pause-after-xray` exits cleanly with code `0` after Stage 1 so you can review or refine `01_xray.json`, then resume with `--resume-from <run_dir>` (add `--confirm-goals` to explicitly mark your reviewed goals as human-confirmed for Stage 4; plain resumes keep goals marked as unreviewed hypotheses). Each resume allocates a fresh run directory (never mutating prior run history) and strictly verifies `run_meta.json` (`repo_root`, `issue`, and `git_head`).
- **Standard Agent Skill**: Ships [`skills/unanchor-arch-audit/SKILL.md`](skills/unanchor-arch-audit/SKILL.md) following the Agent Skills directory convention (`skills/<name>/SKILL.md`).

---

## Runner Capability & Telemetry Matrix

Run `unanchor check` to inspect available runners, telemetry modes, and API credentials on your machine.

| Runner | Stages | Read-Only / Tool Control | Command Telemetry | Notes |
| --- | --- | --- | --- | --- |
| `codex` | Repo (1, 4) & Blind (2, 3) | `--sandbox read-only` | `observed` (**Full** when JSONL lifecycle is complete; `not_observed` if empty/corrupt) | Parses `codex exec --json` shell commands (`command_execution`) and non-shell external tool calls (`mcp_tool_call`, `web_search`, etc.); recommended when full telemetry is desired. |
| `claude` | Repo (1, 4) & Blind (2, 3) | `--permission-mode plan` (repo); `--tools ""` (blind) | `builtin_tools_disabled` (blind) / `not_observed` (repo) — **Partial** | `--tools ""` disables built-in tools only (does not cover MCP tools); telemetry honestly reported as `partial`. |
| `gemini` | Repo (1, 4) & Blind (2, 3) | `--approval-mode plan` (repo); empty temp dir (blind) | `not_observed` (**Partial**) | No structured shell-command log parsed yet; report flags `partial` telemetry. |
| `openai` | Blind (2, 3) only | Pure HTTP `chat/completions` (no tools in request) | `disabled_by_cli` (**Full**) | Sends `response_format: {type: "json_schema", strict: true}`. Verified for OpenAI Structured Outputs; third-party gateways/models must support strict `json_schema` (endpoints supporting only `json_object` are not guaranteed). |

### Data Flow & Local Artifacts

- Using a cross-vendor `--blind-runner` (such as `--blind-runner openai`) sends the extracted deployment premises, business goals, and plain-language summaries to that configured provider.
- By default, `--out .unanchor-runs` saves prompts, raw replies, JSON artifacts, and event logs locally. Add `.unanchor-runs/` to `.gitignore` or pass `--out /tmp/unanchor-runs` outside your repository so audit traces are never committed accidentally.

---

## Install & Usage

### Install

```bash
# With uv (recommended) — `unanchor demo` works from any directory via bundled package data
uv tool install git+https://github.com/xueyu888/unanchor.git

# Or from a local checkout
git clone https://github.com/xueyu888/unanchor.git
cd unanchor
uv run unanchor check
```

### Run on Your Repository

```bash
# Local Codex CLI for all 4 stages (full command telemetry)
unanchor audit \
  --repo /path/to/your/repo \
  --issue "Parallel tool calls trigger VersionChangedError retries and crash the sync worker." \
  --repo-runner codex \
  --blind-runner codex \
  --out /tmp/unanchor-runs

# Cross-model anonymous comparison (Claude inspects repo; OpenAI Structured Outputs runs blind Stages 2 & 3)
export OPENAI_API_KEY="sk-..."
unanchor audit \
  --repo /path/to/your/repo \
  --issue "Document upload triggers excessive DB writes and cross-service sync hops." \
  --repo-runner claude \
  --blind-runner openai \
  --blind-model gpt-4.1 \
  --out /tmp/unanchor-runs

# Compare against a strong neutral single-context baseline on the same repo/issue
unanchor baseline \
  --repo /path/to/your/repo \
  --issue "Parallel tool calls trigger VersionChangedError retries and crash the sync worker." \
  --out /tmp/unanchor-runs
```

### Reproduce the Bundled Demos & Tests Locally

```bash
# Dual-root-cause crash demo (real SQLite statement tracing via set_trace_callback)
python3 examples/progress-storm-demo/runner.py

# Run full unit test suite (22 tests: sanitizer, neutrality, Codex JSONL lifecycle & MCP detection,
# pre-exec CWD guard, Stage 3 immutability, safe pause/resume, Markdown link integrity, demos & CLI replay)
uv run python -m unittest discover -s tests -v
```

---

## When to Use (and When NOT to Use)

- **Use `unanchor`** for recurring concurrency/version/sync bugs, disproportionately heavy code paths, or before refactoring a critical legacy flow—especially when you want empirical repo evidence and explicit `Reconsider If` guardrails before deleting anything.
- **Do NOT use `unanchor`** on every commit, typo fix, or narrow single-function bug. A full 4-stage audit takes ~3–15 minutes depending on repo size and reasoning effort; it is a surgical architecture review tool, not a per-PR linter.

## License

[MIT](LICENSE)
