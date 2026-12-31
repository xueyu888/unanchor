"""4-stage fresh-context architecture audit orchestrator."""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import random
import secrets
import shutil
import subprocess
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
    format_command_observation,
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
from .runners import Runner, create_runner
from .sanitizer import IsolationAuditor, LeakSanitizer, paths_overlap

__all__ = [
    "AuditPaused",
    "IsolationViolationError",
    "UnanchorPipeline",
]


class IsolationViolationError(RuntimeError):
    """Raised when strict isolation is enabled and a stage violates isolation rules."""


class AuditPaused(Exception):
    """Raised cleanly when `--pause-after-xray` stops after Stage 1 for human goal review."""

    def __init__(self, *, run_dir: Path, message: str) -> None:
        super().__init__(message)
        self.run_dir = run_dir
        self.message = message


def _inspect_git_head(repo_root: Path) -> tuple[bool, str | None, str | None]:
    """Return `(is_git_repo, head_sha, error_message)` distinguishing non-git directories from git errors."""
    try:
        probe = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError as exc:
        return False, None, f"git executable unavailable: {exc}"

    if probe.returncode != 0:
        stderr_l = (probe.stderr or "").lower()
        if "not a git repository" in stderr_l:
            return False, None, None
        return False, None, f"git rev-parse failed: {(probe.stderr or probe.stdout).strip()}"

    if probe.stdout.strip().lower() != "true":
        return False, None, None

    try:
        head_proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError as exc:
        return True, None, f"git rev-parse HEAD failed: {exc}"

    if head_proc.returncode != 0:
        return True, None, f"git rev-parse HEAD failed: {(head_proc.stderr or head_proc.stdout).strip()}"
    sha = head_proc.stdout.strip()
    if not sha:
        return True, None, "git rev-parse HEAD returned empty output"
    return True, sha, None


def _create_unique_run_dir(output_dir: Path, prefix: str) -> Path:
    base = output_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for _ in range(16):
        candidate = base / f"{prefix}-{stamp}-{secrets.token_hex(3)}"
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise RuntimeError(f"Failed to allocate unique run directory under {base}")


class UnanchorPipeline:
    """Executes the 4-stage X-Ray -> Clean-Slate -> Anonymous Comparison -> Repo Verify workflow."""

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
        if config.goals_confirmed and resume_run_dir is None:
            raise ValueError(
                "`--confirm-goals` requires `--resume-from <run_dir>` so you can review Stage 1 goals before confirming them."
            )
        repo_runner = self._repo_runner or create_runner(config.repo_runner)
        blind_runner = self._blind_runner or create_runner(config.blind_runner)
        resume_warnings: list[str] = []

        if resume_run_dir is not None:
            source_dir = resume_run_dir.resolve()
            xray_file = source_dir / "01_xray.json"
            meta_file = source_dir / "run_meta.json"
            if not xray_file.is_file():
                raise ValueError(f"Cannot resume: missing {xray_file}")
            if not meta_file.is_file():
                raise ValueError(
                    f"Cannot resume safely: missing {meta_file} to verify original repository and issue provenance."
                )

            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                raise ValueError(f"Cannot resume safely: invalid metadata in {meta_file}")
            if "git_head" not in meta:
                raise ValueError(
                    f"Cannot resume safely: {meta_file} is missing required 'git_head' provenance field."
                )

            orig_repo = meta.get("repo_root")
            orig_issue = meta.get("issue")
            orig_head = meta.get("git_head")
            orig_git_err = meta.get("git_probe_error")
            orig_is_git = meta.get("is_git_repo")
            if orig_repo != str(repo_root):
                raise ValueError(
                    f"Cannot resume across repositories: Stage 1 ran on {orig_repo!r}, "
                    f"but current --repo is {str(repo_root)!r}."
                )
            if orig_issue != config.issue:
                raise ValueError(
                    "Cannot resume with a different --issue than the original Stage 1 run."
                )
            if orig_git_err is not None:
                raise ValueError(
                    f"Cannot resume safely: original Stage 1 git provenance probe failed ({orig_git_err})."
                )
            if orig_is_git is True and orig_head is None:
                raise ValueError(
                    "Cannot resume safely: Stage 1 ran inside a git repository without a readable HEAD commit."
                )

            cur_is_git, cur_head, git_err = _inspect_git_head(repo_root)
            if git_err is not None:
                raise ValueError(
                    f"Cannot verify repository commit provenance on resume ({git_err})."
                )
            if orig_head is not None:
                if cur_head is None:
                    raise ValueError(
                        f"Cannot resume safely: Stage 1 recorded git HEAD {str(orig_head)[:12]}, "
                        "but current repository has no readable git HEAD."
                    )
                if cur_head != orig_head:
                    raise ValueError(
                        f"Cannot resume across commits: Stage 1 ran on HEAD {str(orig_head)[:12]}, "
                        f"but repository is now at {cur_head[:12]}."
                    )
            else:
                if cur_head is not None or cur_is_git:
                    raise ValueError(
                        "Cannot resume safely: Stage 1 ran outside a git commit, "
                        f"but current repository is a git repo at HEAD {str(cur_head)[:12]}."
                    )
                resume_warnings.append(
                    "[resume] Target directory is not a git repository; commit consistency between Stage 1 and Stage 4 could not be verified."
                )

            xray_dict = json.loads(xray_file.read_text(encoding="utf-8"))
            xray = XRayArtifact.from_dict(xray_dict)

            # Always allocate a fresh run directory on resume so prior paused/completed runs stay immutable.
            run_dir = _create_unique_run_dir(config.output_dir, "run")
            (run_dir / "issue.txt").write_text(config.issue, encoding="utf-8")
            shutil.copy2(xray_file, run_dir / "01_xray.json")

            trace1_file = source_dir / "01_xray.trace.json"
            if trace1_file.is_file():
                shutil.copy2(trace1_file, run_dir / "01_xray.trace.json")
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
                    command_observation=t1_data.get("command_observation", "not_observed"),
                    tool_calls_observed=tuple(t1_data.get("tool_calls_observed", [])),
                )
            else:
                t1 = StageTrace(
                    "xray",
                    repo_runner.name,
                    config.repo_model or "resumed",
                    str(repo_root),
                    0.0,
                    (),
                    str(run_dir / "01_xray.json"),
                    command_observation="not_observed",
                )

            run_meta = {
                "repo_root": str(repo_root),
                "issue": config.issue,
                "lang": lang,
                "is_git_repo": cur_is_git,
                "git_head": cur_head,
                "resumed_from": str(source_dir),
                "repo_runner": repo_runner.name,
                "blind_runner": blind_runner.name,
                "repo_model": config.repo_model,
                "blind_model": config.blind_model,
                "repo_effort": config.repo_effort,
                "blind_effort": config.blind_effort,
            }
            (run_dir / "run_meta.json").write_text(
                json.dumps(run_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            self._progress(f"[1/4] Loaded verified Stage 1 X-Ray from {xray_file} into fresh run dir {run_dir}")
        else:
            is_git, head_sha, git_err = _inspect_git_head(repo_root)
            run_dir = _create_unique_run_dir(config.output_dir, "run")
            (run_dir / "issue.txt").write_text(config.issue, encoding="utf-8")
            run_meta = {
                "repo_root": str(repo_root),
                "issue": config.issue,
                "lang": lang,
                "is_git_repo": is_git,
                "git_head": head_sha,
                "git_probe_error": git_err,
                "repo_runner": repo_runner.name,
                "blind_runner": blind_runner.name,
                "repo_model": config.repo_model,
                "blind_model": config.blind_model,
                "repo_effort": config.repo_effort,
                "blind_effort": config.blind_effort,
            }
            (run_dir / "run_meta.json").write_text(
                json.dumps(run_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )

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
                json.dumps(asdict(xray), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            (run_dir / "01_xray.trace.json").write_text(
                json.dumps(asdict(t1), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            self._progress(
                f"[1/4] Stage 1 done in {t1.duration_sec}s "
                f"({len(xray.mechanisms)} mechanism(s) extracted, {format_command_observation(t1)})"
            )

        if config.pause_after_xray and resume_run_dir is None:
            raise AuditPaused(
                run_dir=run_dir,
                message=(
                    f"Paused after Stage 1. Review/edit business goals in {run_dir / '01_xray.json'}, "
                    f"then resume with: unanchor audit --repo {repo_root} --issue '...' --resume-from {run_dir} --confirm-goals"
                ),
            )

        sanitizer = LeakSanitizer(repo_root)
        sanitized = sanitizer.sanitize(xray)
        (run_dir / "01b_sanitization.json").write_text(
            json.dumps(asdict(sanitized.report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        # Stage 2: Fresh empty temp directory (pre-checked BEFORE invoking the runner)
        with tempfile.TemporaryDirectory(prefix="unanchor-cleanslate-") as blank_dir_2:
            blank_path_2 = Path(blank_dir_2).resolve()
            if config.strict_isolation and paths_overlap(blank_path_2, repo_root):
                raise IsolationViolationError(
                    f"[cleanslate] Temp CWD ({blank_path_2}) overlaps target repo ({repo_root}); "
                    "aborting before invoking fresh-context runner."
                )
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
                json.dumps(asdict(cleanslate), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            self._progress(f"[2/4] Stage 2 done in {t2.duration_sec}s ({format_command_observation(t2)})")

        # Verify Stage 2 isolation IMMEDIATELY before invoking Stage 3 so a compromised blind stage never feeds Stage 3.
        stage2_audit = IsolationAuditor(repo_root).audit((t1, t2), extra_warnings=tuple(resume_warnings))
        if config.strict_isolation and not stage2_audit.passed:
            raise IsolationViolationError(
                "Strict isolation check failed after Stage 2 (before Stage 3):\n- "
                + "\n- ".join(stage2_audit.violations)
            )

        # Stage 3: Fresh empty temp directory with randomized A/B order (pre-checked BEFORE invoking the runner)
        if self._rng.choice([True, False]):
            mapping = BlindMapping(option_a="current", option_b="cleanslate")
        else:
            mapping = BlindMapping(option_a="cleanslate", option_b="current")
        (run_dir / "03_blind_mapping.secret.json").write_text(
            json.dumps(asdict(mapping), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        with tempfile.TemporaryDirectory(prefix="unanchor-compare-") as blank_dir_3:
            blank_path_3 = Path(blank_dir_3).resolve()
            if config.strict_isolation and paths_overlap(blank_path_3, repo_root):
                raise IsolationViolationError(
                    f"[blind_court] Temp CWD ({blank_path_3}) overlaps target repo ({repo_root}); "
                    "aborting before invoking fresh-context runner."
                )
            self._progress(
                f"[3/4] Stage 3 (Anonymous Comparison) evaluating Option A vs Option B via {blind_runner.name}..."
            )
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
            blind_court.validate_against_xray(xray)
            t3 = out3.trace
            (run_dir / "03_blind_court.json").write_text(
                json.dumps(asdict(blind_court), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            unblinded = mapping.unblind_winner(blind_court.winner)
            self._progress(
                f"[3/4] Stage 3 done in {t3.duration_sec}s "
                f"(anonymous winner={blind_court.winner} -> unblinded={unblinded}, {format_command_observation(t3)})"
            )

        # Verify blind isolation BEFORE Stage 4 if strict_isolation is enabled
        prelim_audit = IsolationAuditor(repo_root).audit((t1, t2, t3), extra_warnings=tuple(resume_warnings))
        if config.strict_isolation and not prelim_audit.passed:
            raise IsolationViolationError(
                "Strict isolation check failed before Stage 4:\n- " + "\n- ".join(prelim_audit.violations)
            )

        # Stage 4: Return to repo for empirical verification & actionable refactor plan
        self._progress(f"[4/4] Stage 4 (Verify) checking real callers & contracts in {repo_root} via {repo_runner.name}...")
        v_prompt = build_verify_prompt(
            config.issue,
            xray,
            cleanslate,
            blind_court,
            mapping,
            lang,
            goals_human_reviewed=config.goals_confirmed,
        )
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
        verify = VerifyArtifact.from_dict(out4.data, blind_court=blind_court)
        t4 = out4.trace
        # Persist the validated, canonical Stage 4 artifact (raw model text remains in verify.reply.txt).
        (run_dir / "04_verify.json").write_text(
            json.dumps(asdict(verify), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        self._progress(f"[4/4] Stage 4 done in {t4.duration_sec}s ({format_command_observation(t4)})")

        traces = (t1, t2, t3, t4)
        isolation = IsolationAuditor(repo_root).audit(traces, extra_warnings=tuple(resume_warnings))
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
        """Runs a strong single-context Control Group proposal for side-by-side comparison."""
        repo_root = config.repo_path.resolve()
        if not repo_root.is_dir():
            raise ValueError(f"Repository path does not exist or is not a directory: {repo_root}")
        if config.goals_confirmed:
            raise ValueError("`goals_confirmed` is only supported when resuming a 4-stage `audit` run.")
        lang = detect_language(config.issue, config.language)
        repo_runner = self._repo_runner or create_runner(config.repo_runner)
        is_git, head_sha, git_err = _inspect_git_head(repo_root)

        run_dir = _create_unique_run_dir(config.output_dir, "baseline")
        (run_dir / "issue.txt").write_text(config.issue, encoding="utf-8")
        (run_dir / "run_meta.json").write_text(
            json.dumps(
                {
                    "repo_root": str(repo_root),
                    "issue": config.issue,
                    "lang": lang,
                    "is_git_repo": is_git,
                    "git_head": head_sha,
                    "git_probe_error": git_err,
                    "repo_runner": repo_runner.name,
                    "repo_model": config.repo_model,
                    "repo_effort": config.repo_effort,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        prompt = build_baseline_prompt(config.issue, lang)
        (run_dir / "baseline.prompt.txt").write_text(prompt, encoding="utf-8")

        self._progress(f"[Baseline] Running strong single-context review in {repo_root} via {repo_runner.name}...")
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
        self._progress(
            f"[Baseline] Done in {out.trace.duration_sec}s ({format_command_observation(out.trace)}) -> {md_path}"
        )
        return md_path, out.trace
