"""Command-line interface for RedCard."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .models import AuditConfig
from .pipeline import IsolationViolationError, RedcardPipeline
from .runners import RunnerError, detect_available_runners

__all__ = ["main"]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="redcard",
        description="Break context gravity in AI coding agents via 4-stage isolated double-blind architecture audits.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="Check available local CLI runners and API credentials.")

    for cmd_name, cmd_help in (
        ("audit", "Run the full 4-stage X-Ray -> Clean-Slate -> Double-Blind Court -> Verify pipeline."),
        ("baseline", "Run a traditional single-context control proposal on the same repo/issue for A/B comparison."),
    ):
        p = sub.add_parser(cmd_name, help=cmd_help)
        p.add_argument("--repo", required=True, type=Path, help="Path to the target repository.")
        p.add_argument("--issue", required=True, help="Problem statement or heavy flow to investigate.")
        p.add_argument("--out", type=Path, default=Path(".redcard-runs"), help="Directory to store run artifacts.")
        p.add_argument(
            "--repo-runner",
            default="codex",
            choices=["codex", "claude", "gemini"],
            help="Read-only coding CLI for Stages 1 & 4 (default: codex).",
        )
        p.add_argument(
            "--blind-runner",
            default=None,
            choices=["codex", "claude", "gemini", "openai"],
            help="Runner for zero-repo blind Stages 2 & 3 (defaults to --repo-runner; use `openai` or another vendor for cross-model blind judging).",
        )
        p.add_argument("--repo-model", default=None, help="Optional model override for repo stages (1 & 4).")
        p.add_argument("--blind-model", default=None, help="Optional model override for blind stages (2 & 3).")
        p.add_argument("--repo-effort", default="high", help="Reasoning effort for repo stages (codex only; default: high).")
        p.add_argument("--blind-effort", default="medium", help="Reasoning effort for blind stages (codex only; default: medium).")
        p.add_argument("--lang", default="auto", choices=["auto", "en", "zh"], help="Report & prompt language.")
        p.add_argument("--timeout", type=int, default=600, help="Per-stage timeout in seconds (default: 600).")
        if cmd_name == "audit":
            p.add_argument(
                "--pause-after-xray",
                action="store_true",
                help="Pause after Stage 1 so you can review/edit extracted business goals before running Stages 2-4.",
            )
            p.add_argument(
                "--resume-from",
                type=Path,
                default=None,
                help="Resume Stages 2-4 from a previous Stage 1 run directory.",
            )
            p.add_argument(
                "--no-strict-isolation",
                action="store_true",
                help="Report isolation violations in the report instead of failing fast.",
            )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "check":
        print(json.dumps(detect_available_runners(), ensure_ascii=False, indent=2))
        return 0

    config = AuditConfig(
        repo_path=args.repo,
        issue=args.issue,
        output_dir=args.out,
        repo_runner=args.repo_runner,
        blind_runner=args.blind_runner or args.repo_runner,
        repo_model=args.repo_model,
        blind_model=args.blind_model,
        repo_effort=args.repo_effort,
        blind_effort=args.blind_effort,
        language=args.lang,
        timeout_sec=args.timeout,
        strict_isolation=not getattr(args, "no_strict_isolation", False),
        pause_after_xray=getattr(args, "pause_after_xray", False),
    )

    pipeline = RedcardPipeline(progress_cb=lambda msg: print(msg, file=sys.stderr, flush=True))

    try:
        if args.command == "baseline":
            md_path, trace = pipeline.run_baseline(config)
            print(json.dumps({"baseline_report": str(md_path), "duration_sec": trace.duration_sec}, indent=2))
            return 0

        result = pipeline.run(config, resume_run_dir=args.resume_from)
        print(json.dumps(result.to_summary_dict(), ensure_ascii=False, indent=2))
        return 0
    except (RunnerError, IsolationViolationError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
