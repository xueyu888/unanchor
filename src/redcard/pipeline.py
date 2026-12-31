"""4-stage physically isolated architecture audit orchestrator."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import random
import tempfile
import time
from typing import Callable

from .models import (
    AuditConfig,
    AuditResult,
    BLIND_COURT_SCHEMA,
    BlindCourtArtifact,
    BlindMapping,
    CLEANSLATE_SCHEMA,
    CleanSlateArtifact,
    StageTrace,
    VERIFY_SCHEMA,
    VerifyArtifact,
    XRAY_SCHEMA,
    XRayArtifact,
)
from .prompts import (
    build_baseline_prompt,
    build_blind_court_prompt,
    build_cleanslate_prompt,
    build_verify_prompt,
    build_xray_prompt,
    detect_language,
)
from .reporter import render_markdown_report
from .runners import Runner, RunnerError, create_runner
from .sanitizer import IsolationAuditor, LeakSanitizer

__all__ = [
    "IsolationViolationError",
    "RedcardPipeline",
]


class IsolationViolationError(RuntimeError):
    """Raised when strict isolation is enabled and a blind stage leaks external access."""


class RedcardPipeline:
    """Executes the 4-stage X-Ray -> Clean-Slate -> Double-Blind Court -> Verify workflow."""

    def __init__(
        self,
        *,
        repo_runner: Runner | None = None,
        blind_runner: Runner | None = None,
        progress_cb: Callable[[str], None] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._repo_runner = repo_runner
        self._blind_runner = blind_runner
        self._progress = progress_cb or (lambda msg: None)
        self._rng = rng or random.SystemRandom()

    def run(self, config: AuditConfig, *, resume_run_dir: Path | None = None) -> AuditResult:
        repo_root = config.repo_path.resolve()
        if not repo_root.is_dir():
            raise ValueError(f"Repository path does not exist or is not a directory: {repo_root}")

        lang = detect_language(config.issue, config.language)
        repo_runner = self._repo_runner or create_runner(config.repo_runner)
        blind_runner = self._blind_runner or create_runner(config.blind_runner)

        if resume_run_dir is not None:
            run_dir = resume_run_dir.resolve()
            xray_file = run_dir / "01_xray.json"
            if not xray_file.is_file():
                raise ValueError(f"Cannot resume: missing {xray_file}")
            xray_dict = json.loads(xray_file.read_text(encoding="utf-8"))
            xray = XRayArtifact.from_dict(xray_dict)
            trace1_file = run_dir / "01_xray.trace.json"
            if trace1_file.is_file():
                t1_data = json.loads(trace1_file.read_text(encoding="utf-8"))
                t1 = StageTrace(
                    stage=t1_data["stage"],
                    runner=t1_data["runner"],
                    model=t1_data["model"],
                    cwd=t1_data["cwd"],
                    duration_sec=float(t1_data["duration_sec"]),
                    commands_executed=tuple(t1_data.get("commands_executed", [])),
                    raw_output_file=t1_data["raw_output_file"],
                    raw_events_file=t1_data.get("raw_events_file"),
                )
            else:
                t1 = StageTrace("xray", repo_runner.name, config.repo_model or "resumed", str(repo_root), 0.0, (), str(xray_file))
            self._progress(f"[1/4] Loaded Stage 1 X-Ray from {xray_file}")
        else:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            run_dir = (config.output_dir.resolve() / f"run-{stamp}")
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "issue.txt").write_text(config.issue, encoding="utf-8")

            self._progress(f"[1/4] Stage 1 (X-Ray) inspecting {repo_root} via {repo_runner.name}...")
            xray_prompt = build_xray_prompt(config.issue, lang)
            (run_dir / "01_xray.prompt.txt").write_text(xray_prompt, encoding="utf-8")
            out1 = repo_runner.run_json(
                stage="xray",
                prompt=xray_prompt,
                schema=XRAY_SCHEMA,
                cwd=repo_root,
                allow_tools=True,
                artifact_dir=run_dir,
                model=config.repo_model,
                effort=config.repo_effort,
                timeout_sec=config.timeout_sec,
            )
            xray = XRayArtifact.from_dict(out1.data)
            t1 = out1.trace
            (run_dir / "01_xray.json").write_text(
                json.dumps(out1.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            (run_dir / "01_xray.trace.json").write_text(
                json.dumps(asdict(t1), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            self._progress(f"[1/4] Stage 1 done in {t1.duration_sec}s ({len(xray.mechanisms)} mechanism(s) extracted)")

        if config.pause_after_xray and resume_run_dir is None:
            raise SystemExit(
                f"Paused after Stage 1. Review/edit business goals in {run_dir / '01_xray.json'}, "
                f"then resume with: redcard audit --repo {repo_root} --issue '...' --resume-from {run_dir}"
            )

        sanitizer = LeakSanitizer(repo_root)
        sanitized = sanitizer.sanitize(xray)
        (run_dir / "01b_sanitization.json").write_text(
            json.dumps(asdict(sanitized.report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        # Stage 2: Physically isolated empty temp directory
        with tempfile.TemporaryDirectory(prefix="redcard-cleanslate-") as blank_dir_2:
            blank_path_2 = Path(blank_dir_2)
            self._progress(f"[2/4] Stage 2 (Clean-Slate) deriving minimal design in empty dir via {blind_runner.name}...")
            cs_prompt = build_cleanslate_prompt(sanitized, lang)
            (run_dir / "02_cleanslate.prompt.txt").write_text(cs_prompt, encoding="utf-8")
            out2 = blind_runner.run_json(
                stage="cleanslate",
                prompt=cs_prompt,
                schema=CLEANSLATE_SCHEMA,
                cwd=blank_path_2,
                allow_tools=False,
                artifact_dir=run_dir,
                model=config.blind_model,
                effort=config.blind_effort,
                timeout_sec=config.timeout_sec,
            )
            cleanslate = CleanSlateArtifact.from_dict(out2.data)
            t2 = out2.trace
            (run_dir / "02_cleanslate.json").write_text(
                json.dumps(out2.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            self._progress(f"[2/4] Stage 2 done in {t2.duration_sec}s (commands={len(t2.commands_executed)})")

        # Stage 3: Physically isolated empty temp directory with randomized A/B order
        if self._rng.choice([True, False]):
            mapping = BlindMapping(option_a="current", option_b="cleanslate")
        else:
            mapping = BlindMapping(option_a="cleanslate", option_b="current")
        (run_dir / "03_blind_mapping.secret.json").write_text(
            json.dumps(asdict(mapping), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        with tempfile.TemporaryDirectory(prefix="redcard-court-") as blank_dir_3:
            blank_path_3 = Path(blank_dir_3)
            self._progress(f"[3/4] Stage 3 (Double-Blind Court) adjudicating Option A vs Option B via {blind_runner.name}...")
            bc_prompt = build_blind_court_prompt(sanitized, cleanslate, mapping, lang)
            (run_dir / "03_blind_court.prompt.txt").write_text(bc_prompt, encoding="utf-8")
            out3 = blind_runner.run_json(
                stage="blind_court",
                prompt=bc_prompt,
                schema=BLIND_COURT_SCHEMA,
                cwd=blank_path_3,
                allow_tools=False,
                artifact_dir=run_dir,
                model=config.blind_model,
                effort=config.blind_effort,
                timeout_sec=config.timeout_sec,
            )
            blind_court = BlindCourtArtifact.from_dict(out3.data)
            t3 = out3.trace
            (run_dir / "03_blind_court.json").write_text(
                json.dumps(out3.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            unblinded = mapping.unblind_winner(blind_court.winner)
            self._progress(
                f"[3/4] Stage 3 done in {t3.duration_sec}s "
                f"(blind winner={blind_court.winner} -> unblinded={unblinded}, commands={len(t3.commands_executed)})"
            )

        # Verify blind isolation BEFORE Stage 4 if strict_isolation is enabled
        prelim_audit = IsolationAuditor(repo_root).audit((t1, t2, t3))
        if config.strict_isolation and not prelim_audit.passed:
            raise IsolationViolationError(
                "Strict isolation check failed before Stage 4:\n- " + "\n- ".join(prelim_audit.violations)
            )

        # Stage 4: Return to repo for empirical verification & actionable refactor plan
        self._progress(f"[4/4] Stage 4 (Verify) checking real callers & contracts in {repo_root} via {repo_runner.name}...")
        v_prompt = build_verify_prompt(config.issue, xray, cleanslate, blind_court, mapping, lang)
        (run_dir / "04_verify.prompt.txt").write_text(v_prompt, encoding="utf-8")
        out4 = repo_runner.run_json(
            stage="verify",
            prompt=v_prompt,
            schema=VERIFY_SCHEMA,
            cwd=repo_root,
            allow_tools=True,
            artifact_dir=run_dir,
            model=config.repo_model,
            effort=config.repo_effort,
            timeout_sec=config.timeout_sec,
        )
        verify = VerifyArtifact.from_dict(out4.data)
        t4 = out4.trace
        (run_dir / "04_verify.json").write_text(
            json.dumps(out4.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self._progress(f"[4/4] Stage 4 done in {t4.duration_sec}s")

        traces = (t1, t2, t3, t4)
        isolation = IsolationAuditor(repo_root).audit(traces)
        if config.strict_isolation and not isolation.passed:
            raise IsolationViolationError(
                "Strict isolation check failed:\n- " + "\n- ".join(isolation.violations)
            )

        report_path = run_dir / "report.md"
        result = AuditResult(
            run_dir=run_dir,
            report_path=report_path,
            xray=xray,
            cleanslate=cleanslate,
            blind_court=blind_court,
            blind_mapping=mapping,
            verify=verify,
            sanitization=sanitized.report,
            isolation=isolation,
            traces=traces,
        )
        report_md = render_markdown_report(result, lang=lang)
        report_path.write_text(report_md, encoding="utf-8")
        (run_dir / "summary.json").write_text(
            json.dumps(result.to_summary_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return result

    def run_baseline(self, config: AuditConfig) -> tuple[Path, StageTrace]:
        """Runs a single-context Control Group proposal for side-by-side A/B testing."""
        repo_root = config.repo_path.resolve()
        if not repo_root.is_dir():
            raise ValueError(f"Repository path does not exist or is not a directory: {repo_root}")
        lang = detect_language(config.issue, config.language)
        repo_runner = self._repo_runner or create_runner(config.repo_runner)

        stamp = time.strftime("%Y%m%d-%H%M%S")
        run_dir = (config.output_dir.resolve() / f"baseline-{stamp}")
        run_dir.mkdir(parents=True, exist_ok=True)
        prompt = build_baseline_prompt(config.issue, lang)
        (run_dir / "baseline.prompt.txt").write_text(prompt, encoding="utf-8")

        self._progress(f"[Baseline] Running traditional single-context proposal in {repo_root} via {repo_runner.name}...")
        out = repo_runner.run_text(
            stage="baseline",
            prompt=prompt,
            cwd=repo_root,
            allow_tools=True,
            artifact_dir=run_dir,
            model=config.repo_model,
            effort=config.repo_effort,
            timeout_sec=config.timeout_sec,
        )
        md_path = run_dir / "baseline.md"
        md_path.write_text(out.raw_text, encoding="utf-8")
        self._progress(f"[Baseline] Done in {out.trace.duration_sec}s -> {md_path}")
        return md_path, out.trace
