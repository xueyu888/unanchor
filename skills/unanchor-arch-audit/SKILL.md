---
name: unanchor-arch-audit
description: >-
  Runs the 4-stage Unanchor architecture review (Physical X-Ray -> Fresh-Context First-Principles
  Design -> Randomized Anonymous Comparison -> Back-in-Repo Verification) via the `unanchor` CLI.
  Use when investigating recurring concurrency/sync/version bugs, disproportionately heavy code
  paths, or before a major structural refactor—NOT for trivial edits.
---

# Unanchor: 4-Stage Architecture Review

Do **NOT** simulate the 4 stages inside a single chat context—existing nearby files anchor model choices. Always invoke the `unanchor` CLI so Stages 2 and 3 execute inside empty OS temporary directories with best-effort path/status scrubbing and honest command/tool telemetry auditing.

## When to Use

- Recurring concurrency, version-conflict, or state-synchronization bugs.
- A code path feels disproportionately heavy (excessive DB writes, sequential refetches, mirror stores, retries).
- Before refactoring a legacy module where historical protocols/tests may mask simpler designs—or where you need evidence before deleting anything.

Skip this skill for typo fixes, local styling tweaks, or narrow single-function bugs.

## Quick Run

1. Check available runners and telemetry support:
   ```bash
   unanchor check
   ```
2. Run the read-only 4-stage review on the target repository:
   ```bash
   unanchor audit \
     --repo <path/to/repo> \
     --issue "<concise description of the recurring bug or heavy flow>" \
     --repo-runner codex \
     --blind-runner codex \
     --out /tmp/unanchor-runs
   ```
   - For **cross-model comparison**, pair different providers (e.g., `--repo-runner codex --blind-runner openai --blind-model gpt-4.1`, or `--repo-runner claude --blind-runner openai`).
   - To review/edit extracted pure business goals before Stages 2–4, pass `--pause-after-xray`, inspect `01_xray.json`, and resume with `--resume-from <run_dir> --confirm-goals`.
3. Read `<run_dir>/report.md` and present to the user:
   - The **Execution & Telemetry Audit** status (noting whether command telemetry was `full` or `partial`);
   - The **Per-Action Physical Cost Breakdown** (`Measured` / `Inferred` / `Estimated` / `Unknown`);
   - The **🔴 RED / 🟡 YELLOW / 🟢 KEEP** repo-verified decisions **and each card's `Reconsider If` condition**;
   - The **Minimal Action Plan** and **Proposed Regression Assertions**.
4. Wait for user confirmation before modifying repository code or removing legacy contracts.

## Data Flow & Local Artifacts

- Pairing a cross-vendor `--blind-runner` (e.g., `--blind-runner openai`) transmits extracted deployment premises, business goals, and plain-language summaries to that configured provider.
- The `--out` directory (default `.unanchor-runs/`) stores raw prompts, raw model replies, JSON artifacts, and event logs locally. Pass `--out /tmp/unanchor-runs` outside the target repository or ensure `.unanchor-runs/` is in `.gitignore` so audit traces are never committed accidentally.
