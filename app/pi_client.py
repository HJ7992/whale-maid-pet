"""Subprocess JSONL RPC bridge for @earendil-works/pi-coding-agent (pi --mode rpc)."""

from __future__ import annotations

import collections
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from agent_models import ModelInfo, PermissionMode, SlashCommandItem

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _BASE_DIR = Path(sys._MEIPASS)
else:
    _BASE_DIR = Path(__file__).resolve().parent.parent

PERM_GATE_EXTENSION_PATH = _BASE_DIR / "assets" / "extensions" / "whale_permission_gate.ts"


def build_pi_cli_args(
    permission_mode: PermissionMode,
    extension_path: Path | None = None,
    provider: str = "",
    model_id: str = "",
    session_file: str = "",
    continue_recent: bool = False,
) -> list[str]:
    """Build Pi CLI flags for RPC mode according to selected permission tier, model, and session."""
    args: list[str] = ["--mode", "rpc"]
    if permission_mode == PermissionMode.CHAT_ONLY:
        args.append("--no-tools")
    elif permission_mode == PermissionMode.READ_ONLY:
        args.extend(["--tools", "read,grep,find,ls"])
    elif permission_mode == PermissionMode.ASK_CONFIRM:
        ext = extension_path or PERM_GATE_EXTENSION_PATH
        if ext.exists():
            args.extend(["-e", str(ext)])
    # FULL_AUTO uses Pi default full toolset without confirmation gate.

    if session_file and Path(session_file).is_file():
        args.extend(["--session", session_file])
    elif continue_recent:
        args.append("--continue")

    if model_id:
        if provider:
            args.extend(["--provider", provider, "--model", model_id])
        else:
            args.extend(["--model", model_id])
    return args


def build_pi_tui_args(
    permission_mode: PermissionMode,
    extension_path: Path | None = None,
    provider: str = "",
    model_id: str = "",
    session_file: str = "",
    terminal_theme: str = "warm",
) -> list[str]:
    """Build Pi CLI flags for interactive TUI mode inside the embedded ConPTY terminal."""
    args: list[str] = []
    if permission_mode == PermissionMode.CHAT_ONLY:
        args.append("--no-tools")
    elif permission_mode == PermissionMode.READ_ONLY:
        args.extend(["--tools", "read,grep,find,ls"])
    elif permission_mode == PermissionMode.ASK_CONFIRM:
        ext = extension_path or PERM_GATE_EXTENSION_PATH
        if ext.exists():
            args.extend(["-e", str(ext)])

    args.extend(["--use-theme", "dark" if terminal_theme == "dark" else "light"])

    if session_file and Path(session_file).is_file():
        args.extend(["--session", session_file])

    if model_id:
        if provider:
            args.extend(["--provider", provider, "--model", model_id])
        else:
            args.extend(["--model", model_id])
    return args


def resolve_pi_launch_command(cli_args: list[str]) -> list[str] | None:
    """Resolve a console-free launch command for `pi` on Windows/POSIX."""
    if os.name == "nt":
        candidates: list[Path] = []
        which_cmd = shutil.which("pi.cmd") or shutil.which("pi")
        if which_cmd:
            candidates.append(Path(which_cmd))
        npm_default = Path.home() / "AppData" / "Roaming" / "npm" / "pi.cmd"
        if npm_default.exists():
            candidates.append(npm_default)

        for cand in candidates:
            # Prefer running node + bundle/cli.js directly to avoid cmd.exe quoting quirks.
            cli_js = (
                cand.parent
                / "node_modules"
                / "@earendil-works"
                / "pi-coding-agent"
                / "dist"
                / "bundle"
                / "cli.js"
            )
            node_exe = cand.parent / "node.exe"
            if not node_exe.exists():
                found_node = shutil.which("node")
                node_exe = Path(found_node) if found_node else Path()
            if cli_js.exists() and node_exe and node_exe.exists():
                return [str(node_exe), str(cli_js), *cli_args]
            if cand.suffix.lower() in (".cmd", ".bat"):
                return ["cmd.exe", "/c", str(cand), *cli_args]
            if cand.suffix.lower() == ".exe":
                return [str(cand), *cli_args]
        return None

    pi_bin = shutil.which("pi")
    return [pi_bin, *cli_args] if pi_bin else None


def parse_jsonl_chunk(buffer: bytearray, chunk: bytes) -> list[dict[str, Any]]:
    """Strictly split JSONL records on LF only (honoring Pi RPC framing spec)."""
    buffer.extend(chunk)
    records: list[dict[str, Any]] = []
    while True:
        nl = buffer.find(b"\n")
        if nl < 0:
            break
        raw_line = bytes(buffer[:nl])
        del buffer[: nl + 1]
        if raw_line.endswith(b"\r"):
            raw_line = raw_line[:-1]
        if not raw_line.strip():
            continue
        try:
            obj = json.loads(raw_line.decode("utf-8", errors="replace"))
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            continue
    return records


def extract_tool_result_text(result: Any) -> str:
    """Flatten a Pi ToolResult object into clean displayable text."""
    if result is None:
        return ""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            chunks: list[str] = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    chunks.append(str(block.get("text") or ""))
                elif isinstance(block, str):
                    chunks.append(block)
            if chunks:
                return "\n".join(chunks)
        if "text" in result:
            return str(result["text"])
        try:
            return json.dumps(result, ensure_ascii=False, indent=2)
        except Exception:
            return str(result)
    return str(result)


def extract_assistant_message_text(message: dict[str, Any]) -> tuple[str, str]:
    """Extract (visible_text, thinking_text) from an authoritative Pi assistant message."""
    content = message.get("content")
    if isinstance(content, str):
        return content, ""
    if not isinstance(content, list):
        return "", ""
    texts: list[str] = []
    thinkings: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "text":
            texts.append(str(block.get("text") or ""))
        elif btype == "thinking":
            thinkings.append(str(block.get("thinking") or block.get("text") or ""))
    return "".join(texts), "".join(thinkings)


class PiRpcClient(QObject):
    """Long-lived Pi RPC subprocess client with Qt signals for UI integration."""

    _record_arrived = Signal(dict)
    _process_closed = Signal(int, str)

    ready = Signal()
    unavailable = Signal(str)
    models_loaded = Signal(list)        # list[ModelInfo]
    commands_loaded = Signal(list)      # list[SlashCommandItem]
    state_updated = Signal(dict)
    active_model_changed = Signal(object)  # ModelInfo | None

    agent_started = Signal()
    text_delta = Signal(str)
    thinking_delta = Signal(str)
    tool_started = Signal(str, str, dict)          # tool_call_id, tool_name, args
    tool_updated = Signal(str, str, str)           # tool_call_id, tool_name, partial_text
    tool_finished = Signal(str, str, str, bool, object)  # id, name, text, is_error, duration_ms
    assistant_message_completed = Signal(str, str, str)  # text, thinking, error_msg
    agent_settled = Signal(bool)                   # aborted
    retry_notice = Signal(str)
    extension_ui_requested = Signal(dict)
    error_occurred = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._proc: subprocess.Popen[bytes] | None = None
        self._write_lock = threading.Lock()
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=25)
        self._req_counter = 0
        self._pending_callbacks: dict[str, Callable[[dict[str, Any]], None]] = {}
        self._stopping = False
        self._generation = 0

        self._cwd = str(Path.home())
        self._permission_mode = PermissionMode.ASK_CONFIRM
        self._provider = ""
        self._model_id = ""
        self._session_file = ""
        self._is_streaming = False

        self._record_arrived.connect(self._handle_record)
        self._process_closed.connect(self._handle_process_closed)

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def is_streaming(self) -> bool:
        return self._is_streaming

    @property
    def cwd(self) -> str:
        return self._cwd

    @property
    def permission_mode(self) -> PermissionMode:
        return self._permission_mode

    @property
    def session_file(self) -> str:
        return self._session_file

    def start(
        self,
        cwd: str,
        permission_mode: PermissionMode,
        provider: str = "",
        model_id: str = "",
        session_file: str = "",
        continue_recent: bool = False,
    ) -> bool:
        """Start (or restart) the Pi RPC subprocess in the target working directory."""
        self.stop()
        self._cwd = cwd if Path(cwd).is_dir() else str(Path.home())
        self._permission_mode = permission_mode
        self._provider = provider
        self._model_id = model_id
        self._session_file = session_file if (session_file and Path(session_file).is_file()) else ""
        self._stderr_tail.clear()
        self._pending_callbacks.clear()
        self._is_streaming = False

        cli_args = build_pi_cli_args(
            permission_mode=self._permission_mode,
            provider=self._provider,
            model_id=self._model_id,
            session_file=self._session_file,
            continue_recent=continue_recent,
        )
        cmd = resolve_pi_launch_command(cli_args)
        if not cmd:
            self.unavailable.emit("未检测到本机 pi CLI，请先安装 @earendil-works/pi-coding-agent 并配置模型。")
            return False

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self._stopping = False
        self._generation += 1
        gen = self._generation

        try:
            self._proc = subprocess.Popen(
                cmd,
                cwd=self._cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creationflags,
            )
        except Exception as exc:
            self._proc = None
            self.unavailable.emit(f"启动 pi RPC 失败：{exc}")
            return False

        proc = self._proc
        threading.Thread(
            target=self._stdout_reader_loop,
            args=(proc, gen),
            name=f"pi-rpc-stdout-{gen}",
            daemon=True,
        ).start()
        threading.Thread(
            target=self._stderr_reader_loop,
            args=(proc,),
            name=f"pi-rpc-stderr-{gen}",
            daemon=True,
        ).start()

        # Bootstrap initial state, model list, and discoverable slash commands.
        self.refresh_metadata()
        self.ready.emit()
        return True

    def stop(self) -> None:
        """Orderly shutdown of the Pi RPC subprocess."""
        proc = self._proc
        self._proc = None
        self._stopping = True
        self._is_streaming = False
        self._pending_callbacks.clear()
        if proc is None:
            return
        try:
            with self._write_lock:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        except Exception:
            pass

    def _stdout_reader_loop(self, proc: subprocess.Popen[bytes], gen: int) -> None:
        buf = bytearray()
        stdout = proc.stdout
        if stdout is None:
            return
        try:
            while True:
                chunk = stdout.read1(8192) if hasattr(stdout, "read1") else stdout.read(4096)
                if not chunk:
                    break
                for rec in parse_jsonl_chunk(buf, chunk):
                    if gen == self._generation:
                        self._record_arrived.emit(rec)
        except Exception:
            pass
        code = proc.wait()
        if gen == self._generation and not self._stopping:
            tail = "\n".join(self._stderr_tail).strip()
            self._process_closed.emit(code, tail)

    def _stderr_reader_loop(self, proc: subprocess.Popen[bytes]) -> None:
        stderr = proc.stderr
        if stderr is None:
            return
        try:
            for raw in stderr:
                line = raw.decode("utf-8", errors="replace").rstrip()
                if line:
                    self._stderr_tail.append(line)
        except Exception:
            pass

    def send_command(
        self,
        payload: dict[str, Any],
        callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> str | None:
        """Write a single JSONL command record to Pi stdin."""
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            self.error_occurred.emit("pi 智能体进程未运行，请稍候重试。")
            return None

        self._req_counter += 1
        req_id = f"req-{self._req_counter}"
        record = dict(payload)
        record["id"] = req_id
        if callback is not None:
            self._pending_callbacks[req_id] = callback

        line = json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n"
        try:
            with self._write_lock:
                proc.stdin.write(line)
                proc.stdin.flush()
            return req_id
        except Exception as exc:
            self._pending_callbacks.pop(req_id, None)
            self.error_occurred.emit(f"发送指令给 pi 失败：{exc}")
            return None

    def send_extension_ui_response(self, request_id: str, payload: dict[str, Any]) -> None:
        """Reply to a blocking extension_ui_request dialog."""
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return
        record = {"type": "extension_ui_response", "id": request_id, **payload}
        line = json.dumps(record, ensure_ascii=False).encode("utf-8") + b"\n"
        try:
            with self._write_lock:
                proc.stdin.write(line)
                proc.stdin.flush()
        except Exception:
            pass

    def refresh_metadata(self) -> None:
        self.send_command({"type": "get_state"}, self._on_get_state_response)
        self.send_command({"type": "get_available_models"}, self._on_models_response)
        self.send_command({"type": "get_commands"}, self._on_commands_response)

    def send_prompt(
        self,
        message: str,
        images: list[dict[str, str]] | None = None,
        streaming_behavior: str | None = None,
        on_response: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        payload: dict[str, Any] = {"type": "prompt", "message": message}
        if images:
            payload["images"] = images
        if streaming_behavior:
            payload["streamingBehavior"] = streaming_behavior
        self.send_command(payload, on_response)

    def set_model(self, provider: str, model_id: str) -> None:
        self._provider = provider
        self._model_id = model_id
        self.send_command(
            {"type": "set_model", "provider": provider, "modelId": model_id},
            self._on_set_model_response,
        )

    def new_session(self, on_response: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.send_command({"type": "new_session"}, on_response)

    def compact(self, on_response: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.send_command({"type": "compact"}, on_response)

    def abort(self) -> None:
        """Clear queued messages first, then abort the active run (per Pi RPC spec)."""
        self.send_command({"type": "clear_queue"})
        self.send_command({"type": "abort"})

    def _on_get_state_response(self, resp: dict[str, Any]) -> None:
        if not resp.get("success"):
            return
        data = resp.get("data") or {}
        self._is_streaming = bool(data.get("isStreaming", False))
        sfile = data.get("sessionFile")
        if isinstance(sfile, str) and sfile:
            self._session_file = sfile
        model_raw = data.get("model")
        if isinstance(model_raw, dict):
            model = ModelInfo.from_rpc(model_raw)
            self._provider = model.provider
            self._model_id = model.model_id
            self.active_model_changed.emit(model)
        self.state_updated.emit(data)

    def _on_set_model_response(self, resp: dict[str, Any]) -> None:
        if not resp.get("success"):
            self.error_occurred.emit(f"切换模型失败：{resp.get('error', '未知错误')}")
            return
        data = resp.get("data")
        if isinstance(data, dict):
            model = ModelInfo.from_rpc(data)
            self._provider = model.provider
            self._model_id = model.model_id
            self.active_model_changed.emit(model)

    def _on_models_response(self, resp: dict[str, Any]) -> None:
        if not resp.get("success"):
            return
        raw_models = (resp.get("data") or {}).get("models") or []
        models = [ModelInfo.from_rpc(m) for m in raw_models if isinstance(m, dict)]
        self.models_loaded.emit(models)

    def _on_commands_response(self, resp: dict[str, Any]) -> None:
        if not resp.get("success"):
            return
        raw_cmds = (resp.get("data") or {}).get("commands") or []
        cmds = [
            SlashCommandItem(
                name=str(c.get("name") or ""),
                description=str(c.get("description") or ""),
                source=str(c.get("source") or "extension"),
            )
            for c in raw_cmds
            if isinstance(c, dict) and c.get("name")
        ]
        self.commands_loaded.emit(cmds)

    def _handle_process_closed(self, code: int, stderr_tail: str) -> None:
        self._is_streaming = False
        detail = f"（{stderr_tail.splitlines()[-1]}）" if stderr_tail else ""
        self.error_occurred.emit(f"pi 进程意外退出（exit={code}）{detail}，下次提问时将自动重连。")

    def _handle_record(self, rec: dict[str, Any]) -> None:
        rtype = rec.get("type")

        if rtype == "response":
            req_id = rec.get("id")
            cb = self._pending_callbacks.pop(req_id, None) if isinstance(req_id, str) else None
            if cb is not None:
                cb(rec)
            elif not rec.get("success"):
                self.error_occurred.emit(str(rec.get("error") or "pi 命令执行失败"))
            return

        if rtype == "extension_ui_request":
            self.extension_ui_requested.emit(rec)
            return

        if rtype == "agent_start":
            self._is_streaming = True
            self.agent_started.emit()
            return

        if rtype == "message_update":
            ev = rec.get("assistantMessageEvent") or {}
            ev_type = ev.get("type")
            if ev_type == "text_delta":
                delta = str(ev.get("delta") or "")
                if delta:
                    self.text_delta.emit(delta)
            elif ev_type == "thinking_delta":
                delta = str(ev.get("delta") or "")
                if delta:
                    self.thinking_delta.emit(delta)
            return

        if rtype == "tool_execution_start":
            self.tool_started.emit(
                str(rec.get("toolCallId") or ""),
                str(rec.get("toolName") or "tool"),
                rec.get("args") if isinstance(rec.get("args"), dict) else {},
            )
            return

        if rtype == "tool_execution_update":
            self.tool_updated.emit(
                str(rec.get("toolCallId") or ""),
                str(rec.get("toolName") or "tool"),
                extract_tool_result_text(rec.get("partialResult")),
            )
            return

        if rtype == "tool_execution_end":
            self.tool_finished.emit(
                str(rec.get("toolCallId") or ""),
                str(rec.get("toolName") or "tool"),
                extract_tool_result_text(rec.get("result")),
                bool(rec.get("isError", False)),
                rec.get("durationMs"),
            )
            return

        if rtype == "message_end":
            msg = rec.get("message") or {}
            if msg.get("role") == "assistant":
                vis, think = extract_assistant_message_text(msg)
                err = str(msg.get("errorMessage") or "")
                self.assistant_message_completed.emit(vis, think, err)
            return

        if rtype == "auto_retry_start":
            attempt = rec.get("attempt", 1)
            max_att = rec.get("maxAttempts", 3)
            self.retry_notice.emit(f"模型繁忙，正在第 {attempt}/{max_att} 次重试…")
            return

        if rtype == "extension_error":
            self.error_occurred.emit(f"扩展异常：{rec.get('error', '')}")
            return

        if rtype == "agent_settled":
            self._is_streaming = False
            self.agent_settled.emit(bool(rec.get("aborted", False)))
            return
