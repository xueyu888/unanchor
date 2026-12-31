---
name: redcard-blind-arch-audit
description: >-
  Runs the 4-stage physically isolated RedCard architecture audit (Physical X-Ray ->
  Zero-Repo Clean-Slate -> Randomized Double-Blind Court -> Repo Empirical Verification)
  via the `redcard` CLI. Use when investigating recurring concurrency/sync/version bugs,
  over-engineered code paths, or before a major structural refactor—NOT for trivial edits.
---

# RedCard: 4-Stage Double-Blind Architecture Audit

Do **NOT** try to simulate the 4 stages inside a single chat context—existing repository tokens anchor attention and defeat simplification. Always run the `redcard` CLI so Stages 2 and 3 execute inside physically empty OS directories with automated de-identification and leak verification.

## When to Use

- Recurring concurrency, version-conflict, or state-synchronization bugs.
- A flow feels disproportionately heavy (excessive DB writes, cross-process RPCs, mirror tables, retries).
- Before refactoring a legacy module where existing protocols/tests may mask simpler architectures.

Skip this skill for typo fixes, local styling tweaks, or narrow single-function bugs.

## Quick Run

1. Check available runners:
   ```bash
   redcard check
   ```
2. Run the read-only 4-stage audit on the target repository:
   ```bash
   redcard audit \
     --repo <path/to/repo> \
     --issue "<concise description of the recurring bug or bloated flow>" \
     --repo-runner codex \
     --blind-runner codex \
     --out .redcard-runs
   ```
   - For **cross-model double-blind judging**, pair different providers (e.g., `--repo-runner codex --blind-runner openai --blind-model gpt-4.1`, or `--repo-runner claude --blind-runner gemini`).
   - To inspect and refine extracted pure business goals before Stages 2–4, pass `--pause-after-xray`, edit `01_xray.json`, and resume with `--resume-from <run_dir>`.
3. Read the generated `<run_dir>/report.md` and present to the user:
   - The **Isolation & Anti-Leakage Audit** badge (`0 commands / 0 leaks` in Stages 2 & 3);
   - The **Physical Cost Bill** comparison (Current vs Clean-Slate Minimal Baseline);
   - The **Red / Yellow / Keep** verdicts and Stage 4 repo-verified final decisions;
   - The **Minimal Refactor Plan** and **Business-Traced Regression Assertions**.
4. Wait for user confirmation before modifying repository code or deleting legacy contracts.
