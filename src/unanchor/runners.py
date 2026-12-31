"""Pluggable read-only runners with strict JSONL telemetry validation."""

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

# Known Codex JSONL top-level event types; any unknown type downgrades telemetry to not_observed.
_KNOWN_CODEX_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "thread.started",
        "turn.started",
        "turn.completed",
        "turn.failed",
        "error",
        "item.started",
        "item.updated",
        "item.completed",
    }
)

# Non-tool Codex JSONL item types (any other item.type is recorded as an external tool call).
_CODEX_NON_TOOL_ITEMS: frozenset[str] = frozenset(
    {
        "command_execution",
        "agent_message",
        "assistant_message",
        "reasoning",
        "plan",
        "error",
        "todo_list",
    }
)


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


def _describe_external_tool_item(item: dict[str, Any], item_type: str) -> str:
    detail_parts: list[str] = []
    for key in ("server", "tool", "name", "query"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            detail_parts.append(val.strip())
    if detail_parts:
        return f"{item_type}:{'/'.join(detail_parts)}"
    return item_type


class CodexRunner:
    """Runs OpenAI Codex CLI in ephemeral read-only mode with verified JSONL event-stream telemetry."""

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

        commands, tool_calls, last_msg, errors, resolved_model, stream_complete = self._parse_events(events_file)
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
            command_observation="observed" if stream_complete else "not_observed",
            tool_calls_observed=tuple(tool_calls),
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)

    @staticmethod
    def _parse_events(
        events_file: Path,
    ) -> tuple[list[str], list[str], str | None, list[str], str | None, bool]:
        """Parse Codex JSONL stream and verify lifecycle integrity.

        - Captures shell commands (`command_execution`) and non-shell external tool calls
          (`mcp_tool_call`, `web_search`, `file_change`, etc.) across `item.started`,
          `item.updated`, and `item.completed` so interrupted calls never vanish.
        - Marks `stream_complete=True` ONLY when `thread.started` occurred, every
          `turn.started` was cleanly closed by `turn.completed` (at least 1 completed turn,
          0 unclosed turns), and 0 lines or event payloads were malformed.
        """
        commands_order: list[str] = []
        commands_by_id: dict[str, int] = {}
        tools_order: list[str] = []
        tools_by_id: dict[str, int] = {}
        errors: list[str] = []
        last_msg: str | None = None
        resolved_model: str | None = None

        saw_thread_started = False
        active_turns = 0
        completed_turns = 0
        bad_events = 0

        if not events_file.is_file():
            return [], [], None, [], None, False

        def record_dedup(target: list[str], index: dict[str, int], item_id: Any, text: str) -> None:
            if isinstance(item_id, str) and item_id:
                if item_id in index:
                    target[index[item_id]] = text
                else:
                    index[item_id] = len(target)
                    target.append(text)
            else:
                target.append(text)

        for raw_line in events_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw_line.strip():
                continue
            try:
                ev = json.loads(raw_line)
            except json.JSONDecodeError:
                bad_events += 1
                continue
            if not isinstance(ev, dict):
                bad_events += 1
                continue

            ev_type = ev.get("type")
            if not isinstance(ev_type, str) or ev_type not in _KNOWN_CODEX_EVENT_TYPES:
                bad_events += 1
                # Still salvage any embedded command/tool evidence from missing, non-string, or unknown event types.
                raw_item = ev.get("item")
                if isinstance(raw_item, dict):
                    itype = raw_item.get("type")
                    if itype == "command_execution":
                        cmd_text = str(raw_item.get("command") or "<unknown-command>")
                        record_dedup(commands_order, commands_by_id, raw_item.get("id"), cmd_text)
                    elif isinstance(itype, str) and itype and itype not in _CODEX_NON_TOOL_ITEMS:
                        tool_desc = _describe_external_tool_item(raw_item, itype)
                        record_dedup(tools_order, tools_by_id, raw_item.get("id"), tool_desc)
                continue

            if ev_type == "thread.started":
                if saw_thread_started or active_turns > 0 or completed_turns > 0:
                    bad_events += 1
                else:
                    saw_thread_started = True
                    if isinstance(ev.get("model"), str):
                        resolved_model = ev["model"]
            elif ev_type == "turn.started":
                if not saw_thread_started or active_turns != 0:
                    bad_events += 1
                else:
                    active_turns = 1
            elif ev_type == "turn.completed":
                if active_turns != 1:
                    bad_events += 1
                else:
                    active_turns = 0
                    completed_turns += 1
            elif ev_type in ("error", "turn.failed"):
                if ev_type == "turn.failed" and active_turns == 1:
                    active_turns = 0
                msg = ev.get("message") or (ev.get("error") or {}).get("message") or str(ev)
                errors.append(str(msg))
            elif ev_type in ("item.started", "item.updated", "item.completed"):
                item = ev.get("item")
                if not isinstance(item, dict):
                    bad_events += 1
                    continue
                itype = item.get("type")
                if not isinstance(itype, str) or not itype:
                    bad_events += 1
                    continue

                if itype == "command_execution":
                    cmd_text = str(item.get("command") or "<unknown-command>")
                    record_dedup(commands_order, commands_by_id, item.get("id"), cmd_text)
                elif itype not in _CODEX_NON_TOOL_ITEMS:
                    tool_desc = _describe_external_tool_item(item, itype)
                    record_dedup(tools_order, tools_by_id, item.get("id"), tool_desc)
                elif (
                    ev_type == "item.completed"
                    and itype in ("agent_message", "assistant_message")
                    and isinstance(item.get("text"), str)
                ):
                    last_msg = item["text"]

        stream_complete = (
            saw_thread_started
            and completed_turns >= 1
            and active_turns == 0
            and bad_events == 0
        )
        return commands_order, tools_order, last_msg, errors, resolved_model, stream_complete


class ClaudeRunner:
    """Runs Anthropic Claude Code CLI in plan mode.

    On fresh-context stages, passes `--tools ""` to disable built-in tools, and honestly
    reports `builtin_tools_disabled` (partial telemetry) because `--tools` does not govern
    external MCP tools and structured command telemetry is not parsed.
    """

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
            command_observation="builtin_tools_disabled" if not allow_tools else "not_observed",
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)


class GeminiRunner:
    """Runs Gemini CLI in read-only plan mode (reports command telemetry honestly as not_observed)."""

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
            command_observation="not_observed",
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)


class OpenAIHttpRunner:
    """Zero-tool HTTP chat/completions runner requiring strict `json_schema` support (Stages 2 & 3 only)."""

    name = "openai"

    def __init__(self, *, api_key: str | None = None, base_url: str | None = None) -> None:
        self._api_key = api_key or os.environ.get("UNANCHOR_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not self._api_key:
            raise RunnerError("Missing OPENAI_API_KEY (or UNANCHOR_API_KEY) for `openai` runner.")
        self._base_url = (
            base_url
            or os.environ.get("UNANCHOR_BASE_URL")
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
                "fresh-context blind stages (`--blind-runner openai`). Use `codex`, `claude`, or `gemini` for `--repo-runner`."
            )
        chosen_model = model or os.environ.get("UNANCHOR_BLIND_MODEL") or "gpt-4.1"
        payload = {
            "model": chosen_model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": f"unanchor_{stage}",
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
        chosen_model = model or os.environ.get("UNANCHOR_BLIND_MODEL") or "gpt-4.1"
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
            command_observation="disabled_by_cli",
        )
        return RunnerOutput(data=data, raw_text=raw_text, trace=trace)


class MockRunner:
    """Deterministic in-memory runner for offline tests."""

    name = "mock"

    def __init__(self, responses: dict[str, dict[str, Any]], *, command_observation: str = "observed") -> None:
        self._responses = responses
        self._command_observation = command_observation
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
            command_observation=self._command_observation,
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
            command_observation=self._command_observation,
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
        "codex": {
            "available": bool(shutil.which("codex")),
            "path": shutil.which("codex"),
            "repo_stages": True,
            "blind_stages": True,
            "command_telemetry": "observed when JSONL lifecycle is complete (thread.started + balanced turn.started/turn.completed, 0 malformed events); captures shell & external tool calls",
        },
        "claude": {
            "available": bool(shutil.which("claude")),
            "path": shutil.which("claude"),
            "repo_stages": True,
            "blind_stages": True,
            "command_telemetry": "builtin_tools_disabled on blind stages (`--tools \"\"`, MCP/shell telemetry not_observed); not_observed on repo stages",
        },
        "gemini": {
            "available": bool(shutil.which("gemini")),
            "path": shutil.which("gemini"),
            "repo_stages": True,
            "blind_stages": True,
            "command_telemetry": "not_observed (CWD isolation only)",
        },
        "openai": {
            "available": bool(os.environ.get("UNANCHOR_API_KEY") or os.environ.get("OPENAI_API_KEY")),
            "base_url": os.environ.get("UNANCHOR_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1",
            "repo_stages": False,
            "blind_stages": True,
            "command_telemetry": "disabled_by_cli (pure HTTP chat/completions, zero tools; requires strict json_schema support)",
        },
    }
