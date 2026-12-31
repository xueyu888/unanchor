"""Pluggable read-only runners for Codex CLI, Claude Code CLI, Gemini CLI, OpenAI HTTP, and Mock."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Protocol
import urllib.error
import urllib.request

from .models import StageTrace

__all__ = [
    "ClaudeRunner",
    "CodexRunner",
    "GeminiRunner",
    "MockRunner",
    "OpenAIHttpRunner",
    "Runner",
    "RunnerError",
    "RunnerOutput",
    "create_runner",
    "detect_available_runners",
]


class RunnerError(RuntimeError):
    """Raised explicitly when a runner fails; never silently swallowed."""


class RunnerOutput:
    """Raw structured payload plus trace telemetry from one isolated stage run."""

    def __init__(self, *, data: dict[str, Any], raw_text: str, trace: StageTrace) -> None:
        self.data = data
        self.raw_text = raw_text
        self.trace = trace


class Runner(Protocol):
    name: str

    def run_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict[str, Any],
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput: ...

    def run_text(
        self,
        *,
        stage: str,
        prompt: str,
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput: ...


_FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.S)


def _extract_json_object(raw_text: str, stage: str) -> dict[str, Any]:
    text = raw_text.strip()
    if not text:
        raise RunnerError(f"[{stage}] runner produced empty output; expected JSON object.")
    candidates = [text]
    for match in _FENCE_RE.finditer(text):
        candidates.append(match.group(1).strip())
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(text[first_brace : last_brace + 1])

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    raise RunnerError(f"[{stage}] failed to parse valid JSON object from runner output:\n{text[:800]}")


def _write_schema(artifact_dir: Path, stage: str, schema: dict[str, Any]) -> Path:
    schema_path = artifact_dir / f"{stage}.schema.json"
    schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return schema_path


class CodexRunner:
    """Runs OpenAI Codex CLI in strict ephemeral read-only sandbox mode."""

    name = "codex"

    def __init__(self, binary: str | None = None) -> None:
        self._bin = binary or shutil.which("codex")
        if not self._bin:
            raise RunnerError("`codex` CLI not found in PATH.")

    def run_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict[str, Any],
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        schema_path = _write_schema(artifact_dir, stage, schema)
        return self._exec(
            stage=stage,
            prompt=prompt,
            schema_path=schema_path,
            expect_json=True,
            cwd=cwd,
            artifact_dir=artifact_dir,
            model=model,
            effort=effort,
            timeout_sec=timeout_sec,
        )

    def run_text(
        self,
        *,
        stage: str,
        prompt: str,
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        return self._exec(
            stage=stage,
            prompt=prompt,
            schema_path=None,
            expect_json=False,
            cwd=cwd,
            artifact_dir=artifact_dir,
            model=model,
            effort=effort,
            timeout_sec=timeout_sec,
        )

    def _exec(
        self,
        *,
        stage: str,
        prompt: str,
        schema_path: Path | None,
        expect_json: bool,
        cwd: Path,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        assert self._bin is not None
        reply_file = artifact_dir / f"{stage}.reply.txt"
        events_file = artifact_dir / f"{stage}.events.jsonl"
        stderr_file = artifact_dir / f"{stage}.stderr.log"

        cmd = [
            self._bin,
            "exec",
            "-s",
            "read-only",
            "-C",
            str(cwd),
            "--ephemeral",
            "--ignore-rules",
            "--skip-git-repo-check",
            "--json",
            "-o",
            str(reply_file),
            "-c",
            f'model_reasoning_effort="{effort}"',
        ]
        if model:
            cmd.extend(["-m", model])
        if schema_path is not None:
            cmd.extend(["--output-schema", str(schema_path)])
        cmd.append("-")

        started = time.monotonic()
        with events_file.open("wb") as ev_out, stderr_file.open("wb") as err_out:
            try:
                proc = subprocess.run(
                    cmd,
                    input=prompt.encode("utf-8"),
                    stdout=ev_out,
                    stderr=err_out,
                    cwd=str(cwd),
                    timeout=timeout_sec,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise RunnerError(
                    f"[{stage}] codex timed out after {timeout_sec}s. See {events_file}"
                ) from exc
        duration = round(time.monotonic() - started, 2)

        commands, last_msg, errors, resolved_model = self._parse_events(events_file)
        if proc.returncode != 0 or errors:
            stderr_tail = stderr_file.read_text(encoding="utf-8", errors="replace")[-1200:]
            raise RunnerError(
                f"[{stage}] codex failed (exit={proc.returncode}, duration={duration}s). "
                f"Errors: {errors}. Stderr tail:\n{stderr_tail}\nEvents: {events_file}"
            )

        raw_text = (
            reply_file.read_text(encoding="utf-8", errors="replace")
            if reply_file.exists() and reply_file.stat().st_size > 0
            else (last_msg or "")
        )
        if not raw_text.strip():
            raise RunnerError(f"[{stage}] codex exited 0 but produced empty reply. See {events_file}")

        data = _extract_json_object(raw_text, stage) if expect_json else {"text": raw_text}
        trace = StageTrace(
            stage=stage,
            runner=self.name,
            model=model or resolved_model or "codex-default",
            cwd=str(cwd),
            duration_sec=duration,
            commands_executed=tuple(commands),
            raw_output_file=str(reply_file),
            raw_events_file=str(events_file),
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)

    @staticmethod
    def _parse_events(events_file: Path) -> tuple[list[str], str | None, list[str], str | None]:
        commands: list[str] = []
        errors: list[str] = []
        last_msg: str | None = None
        resolved_model: str | None = None
        for raw_line in events_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw_line.strip():
                continue
            try:
                ev = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
            ev_type = ev.get("type")
            if ev_type == "thread.started" and isinstance(ev.get("model"), str):
                resolved_model = ev["model"]
            elif ev_type in ("error", "turn.failed"):
                msg = ev.get("message") or (ev.get("error") or {}).get("message") or str(ev)
                errors.append(str(msg))
            elif ev_type == "item.completed" and isinstance(ev.get("item"), dict):
                item = ev["item"]
                itype = item.get("type")
                if itype == "command_execution":
                    commands.append(str(item.get("command") or ""))
                elif itype in ("agent_message", "assistant_message") and isinstance(item.get("text"), str):
                    last_msg = item["text"]
        return commands, last_msg, errors, resolved_model


class ClaudeRunner:
    """Runs Anthropic Claude Code CLI in read-only plan mode (and zero-tool mode for blind stages)."""

    name = "claude"

    def __init__(self, binary: str | None = None) -> None:
        self._bin = binary or shutil.which("claude")
        if not self._bin:
            raise RunnerError("`claude` CLI not found in PATH.")

    def run_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict[str, Any],
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        schema_str = json.dumps(schema, ensure_ascii=False)
        full_prompt = f"{prompt}\n\nJSON Schema:\n```json\n{schema_str}\n```"
        return self._exec(
            stage=stage,
            prompt=full_prompt,
            expect_json=True,
            cwd=cwd,
            allow_tools=allow_tools,
            artifact_dir=artifact_dir,
            model=model,
            timeout_sec=timeout_sec,
        )

    def run_text(
        self,
        *,
        stage: str,
        prompt: str,
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        return self._exec(
            stage=stage,
            prompt=prompt,
            expect_json=False,
            cwd=cwd,
            allow_tools=allow_tools,
            artifact_dir=artifact_dir,
            model=model,
            timeout_sec=timeout_sec,
        )

    def _exec(
        self,
        *,
        stage: str,
        prompt: str,
        expect_json: bool,
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        timeout_sec: int,
    ) -> RunnerOutput:
        assert self._bin is not None
        reply_file = artifact_dir / f"{stage}.reply.txt"
        stderr_file = artifact_dir / f"{stage}.stderr.log"
        cmd = [self._bin, "-p", "--permission-mode", "plan", "--output-format", "json"]
        if not allow_tools:
            cmd.extend(["--tools", ""])
        if model:
            cmd.extend(["--model", model])

        started = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                cwd=str(cwd),
                timeout=timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RunnerError(f"[{stage}] claude timed out after {timeout_sec}s.") from exc
        duration = round(time.monotonic() - started, 2)
        stderr_file.write_text(proc.stderr or "", encoding="utf-8")

        if proc.returncode != 0:
            raise RunnerError(
                f"[{stage}] claude failed (exit={proc.returncode}, duration={duration}s):\n{proc.stderr[-1200:]}"
            )

        raw_stdout = proc.stdout.strip()
        try:
            envelope = json.loads(raw_stdout)
            raw_text = str(envelope.get("result", raw_stdout)) if isinstance(envelope, dict) else raw_stdout
        except json.JSONDecodeError:
            raw_text = raw_stdout
        reply_file.write_text(raw_text, encoding="utf-8")

        data = _extract_json_object(raw_text, stage) if expect_json else {"text": raw_text}
        trace = StageTrace(
            stage=stage,
            runner=self.name,
            model=model or "claude-default",
            cwd=str(cwd),
            duration_sec=duration,
            commands_executed=(),
            raw_output_file=str(reply_file),
            raw_events_file=None,
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)


class GeminiRunner:
    """Runs Gemini CLI in read-only plan mode."""

    name = "gemini"

    def __init__(self, binary: str | None = None) -> None:
        self._bin = binary or shutil.which("gemini")
        if not self._bin:
            raise RunnerError("`gemini` CLI not found in PATH.")

    def run_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict[str, Any],
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        schema_str = json.dumps(schema, ensure_ascii=False)
        full_prompt = f"{prompt}\n\nJSON Schema:\n```json\n{schema_str}\n```"
        return self._exec(
            stage=stage,
            prompt=full_prompt,
            expect_json=True,
            cwd=cwd,
            artifact_dir=artifact_dir,
            model=model,
            timeout_sec=timeout_sec,
        )

    def run_text(
        self,
        *,
        stage: str,
        prompt: str,
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        return self._exec(
            stage=stage,
            prompt=prompt,
            expect_json=False,
            cwd=cwd,
            artifact_dir=artifact_dir,
            model=model,
            timeout_sec=timeout_sec,
        )

    def _exec(
        self,
        *,
        stage: str,
        prompt: str,
        expect_json: bool,
        cwd: Path,
        artifact_dir: Path,
        model: str | None,
        timeout_sec: int,
    ) -> RunnerOutput:
        assert self._bin is not None
        reply_file = artifact_dir / f"{stage}.reply.txt"
        stderr_file = artifact_dir / f"{stage}.stderr.log"
        cmd = [self._bin, "--approval-mode", "plan", "-o", "json", "-p", ""]
        if model:
            cmd.extend(["-m", model])

        started = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                cwd=str(cwd),
                timeout=timeout_sec,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RunnerError(f"[{stage}] gemini timed out after {timeout_sec}s.") from exc
        duration = round(time.monotonic() - started, 2)
        stderr_file.write_text(proc.stderr or "", encoding="utf-8")

        if proc.returncode != 0:
            raise RunnerError(
                f"[{stage}] gemini failed (exit={proc.returncode}, duration={duration}s):\n{proc.stderr[-1200:]}"
            )

        raw_stdout = proc.stdout.strip()
        try:
            envelope = json.loads(raw_stdout)
            raw_text = str(envelope.get("response", raw_stdout)) if isinstance(envelope, dict) else raw_stdout
        except json.JSONDecodeError:
            raw_text = raw_stdout
        reply_file.write_text(raw_text, encoding="utf-8")

        data = _extract_json_object(raw_text, stage) if expect_json else {"text": raw_text}
        trace = StageTrace(
            stage=stage,
            runner=self.name,
            model=model or "gemini-default",
            cwd=str(cwd),
            duration_sec=duration,
            commands_executed=(),
            raw_output_file=str(reply_file),
            raw_events_file=None,
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)


class OpenAIHttpRunner:
    """Zero-tool OpenAI-compatible HTTP runner ideal for isolated blank Stages 2 & 3."""

    name = "openai"

    def __init__(self, *, api_key: str | None = None, base_url: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("REDCARD_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not self._api_key:
            raise RunnerError("Missing OPENAI_API_KEY (or REDCARD_API_KEY) for `openai` runner.")
        self._base_url = (
            base_url
            or os.environ.get("REDCARD_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1"
        ).rstrip("/")

    def run_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict[str, Any],
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        if allow_tools:
            raise RunnerError(
                f"[{stage}] `openai` HTTP runner has no filesystem tools and is intended for "
                "zero-repo blind stages (`--blind-runner openai`). Use `codex`, `claude`, or `gemini` for `--repo-runner`."
            )
        chosen_model = model or os.environ.get("REDCARD_BLIND_MODEL") or "gpt-4.1"
        payload = {
            "model": chosen_model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": f"redcard_{stage}",
                    "strict": True,
                    "schema": schema,
                },
            },
        }
        return self._post(
            stage=stage,
            payload=payload,
            expect_json=True,
            cwd=cwd,
            artifact_dir=artifact_dir,
            model=chosen_model,
            timeout_sec=timeout_sec,
        )

    def run_text(
        self,
        *,
        stage: str,
        prompt: str,
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        chosen_model = model or os.environ.get("REDCARD_BLIND_MODEL") or "gpt-4.1"
        payload = {
            "model": chosen_model,
            "messages": [{"role": "user", "content": prompt}],
        }
        return self._post(
            stage=stage,
            payload=payload,
            expect_json=False,
            cwd=cwd,
            artifact_dir=artifact_dir,
            model=chosen_model,
            timeout_sec=timeout_sec,
        )

    def _post(
        self,
        *,
        stage: str,
        payload: dict[str, Any],
        expect_json: bool,
        cwd: Path,
        artifact_dir: Path,
        model: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        url = f"{self._base_url}/chat/completions"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:1000]
            raise RunnerError(f"[{stage}] HTTP {exc.code} from {url}:\n{err_body}") from exc
        except Exception as exc:
            raise RunnerError(f"[{stage}] request to {url} failed: {exc}") from exc
        duration = round(time.monotonic() - started, 2)

        try:
            raw_text = str(body["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise RunnerError(f"[{stage}] unexpected chat completion response shape: {body}") from exc

        reply_file = artifact_dir / f"{stage}.reply.txt"
        reply_file.write_text(raw_text, encoding="utf-8")
        data = _extract_json_object(raw_text, stage) if expect_json else {"text": raw_text}
        trace = StageTrace(
            stage=stage,
            runner=self.name,
            model=model,
            cwd=str(cwd),
            duration_sec=duration,
            commands_executed=(),
            raw_output_file=str(reply_file),
            raw_events_file=None,
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)


class MockRunner:
    """Deterministic in-memory runner for offline tests."""

    name = "mock"

    def __init__(self, responses: dict[str, dict[str, Any]]) -> None:
        self._responses = responses
        self.calls: list[dict[str, Any]] = []

    def run_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict[str, Any],
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        self.calls.append({"stage": stage, "prompt": prompt, "cwd": str(cwd), "allow_tools": allow_tools})
        if stage not in self._responses:
            raise RunnerError(f"[mock] no fixture configured for stage {stage!r}")
        data = self._responses[stage]
        raw_text = json.dumps(data, ensure_ascii=False, indent=2)
        reply_file = artifact_dir / f"{stage}.reply.txt"
        reply_file.write_text(raw_text, encoding="utf-8")
        trace = StageTrace(
            stage=stage,
            runner=self.name,
            model=model or "mock-model",
            cwd=str(cwd),
            duration_sec=0.01,
            commands_executed=(),
            raw_output_file=str(reply_file),
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)

    def run_text(
        self,
        *,
        stage: str,
        prompt: str,
        cwd: Path,
        allow_tools: bool,
        artifact_dir: Path,
        model: str | None,
        effort: str,
        timeout_sec: int,
    ) -> RunnerOutput:
        self.calls.append({"stage": stage, "prompt": prompt, "cwd": str(cwd), "allow_tools": allow_tools})
        text = str(self._responses.get(stage, {}).get("text", "mock baseline response"))
        reply_file = artifact_dir / f"{stage}.reply.txt"
        reply_file.write_text(text, encoding="utf-8")
        trace = StageTrace(
            stage=stage,
            runner=self.name,
            model=model or "mock-model",
            cwd=str(cwd),
            duration_sec=0.01,
            commands_executed=(),
            raw_output_file=str(reply_file),
        )
        return RunnerOutput(data={"text": text}, raw_text=text, trace=trace)


def create_runner(name: str) -> Runner:
    key = name.strip().lower()
    if key == "codex":
        return CodexRunner()
    if key == "claude":
        return ClaudeRunner()
    if key == "gemini":
        return GeminiRunner()
    if key == "openai":
        return OpenAIHttpRunner()
    raise RunnerError(f"Unsupported runner {name!r}; expected one of: codex, claude, gemini, openai.")


def detect_available_runners() -> dict[str, dict[str, Any]]:
    return {
        "codex": {"available": bool(shutil.which("codex")), "path": shutil.which("codex")},
        "claude": {"available": bool(shutil.which("claude")), "path": shutil.which("claude")},
        "gemini": {"available": bool(shutil.which("gemini")), "path": shutil.which("gemini")},
        "openai": {
            "available": bool(os.environ.get("REDCARD_API_KEY") or os.environ.get("OPENAI_API_KEY")),
            "base_url": os.environ.get("REDCARD_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1",
        },
    }
