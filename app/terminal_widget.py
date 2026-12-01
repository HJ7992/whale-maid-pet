"""Transparent frameless ConPTY terminal widget powered by QWebEngineView + offline xterm.js + pywinpty."""

from __future__ import annotations

import base64
import os
import sys
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from agent_models import PermissionMode
from pi_client import build_pi_tui_args, resolve_pi_launch_command

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    _BASE_DIR = Path(sys._MEIPASS)
else:
    _BASE_DIR = Path(__file__).resolve().parent.parent

TERMINAL_HTML_PATH = _BASE_DIR / "assets" / "terminal" / "index.html"


def quote_dropped_paths(paths: list[str]) -> str:
    """Format dropped local file paths cleanly for Pi terminal input."""
    formatted: list[str] = []
    for raw in paths:
        if any(ch.isspace() for ch in raw):
            formatted.append(f'"{raw}"')
        else:
            formatted.append(raw)
    return " ".join(formatted)


class TerminalBridge(QObject):
    """QWebChannel bridge passing base64 PTY chunks and keyboard/resize events between Python and xterm.js."""

    outputChunk = Signal(str)
    clearRequested = Signal()

    frontendReady = Signal(int, int)
    inputReceived = Signal(str)
    resized = Signal(int, int)

    @Slot(int, int)
    def frontend_ready(self, cols: int, rows: int) -> None:
        self.frontendReady.emit(max(40, cols), max(12, rows))

    @Slot(str)
    def send_input(self, data: str) -> None:
        if data:
            self.inputReceived.emit(data)

    @Slot(int, int)
    def resize(self, cols: int, rows: int) -> None:
        self.resized.emit(max(40, cols), max(12, rows))

    @Slot(str)
    def copy_to_clipboard(self, text: str) -> None:
        if text:
            QApplication.clipboard().setText(text)

    @Slot()
    def request_paste(self) -> None:
        text = QApplication.clipboard().text()
        if text:
            self.inputReceived.emit(text)


class _DropAwareWebView(QWebEngineView):
    """Transparent QWebEngineView accepting local file drops and forwarding paths to the PTY."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.files_dropped.emit(paths)
                event.acceptProposedAction()
                return
        super().dropEvent(event)


class EmbeddedTerminalWidget(QWidget):
    """Borderless translucent Pi TUI terminal hosted directly inside the frosted-glass window."""

    process_exited = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._frontend_ready = False
        self._cols = 100
        self._rows = 28
        self._pty: Any = None
        self._generation = 0
        self._stopping = False
        self._pending_launch: dict[str, Any] | None = None
        self._write_lock = threading.Lock()

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._bridge = TerminalBridge(self)
        self._bridge.frontendReady.connect(self._on_frontend_ready)
        self._bridge.inputReceived.connect(self._write_pty)
        self._bridge.resized.connect(self._on_terminal_resized)

        self._channel = QWebChannel(self)
        self._channel.registerObject("terminalBridge", self._bridge)

        self._view = _DropAwareWebView(self)
        self._view.files_dropped.connect(self._on_files_dropped)
        settings = self._view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        self._view.page().setWebChannel(self._channel)
        self._view.page().setBackgroundColor(QColor(0, 0, 0, 0))
        self._view.setUrl(QUrl.fromLocalFile(str(TERMINAL_HTML_PATH)))
        lay.addWidget(self._view)

    @property
    def is_running(self) -> bool:
        try:
            return self._pty is not None and bool(self._pty.isalive())
        except Exception:
            return False

    def focus_terminal(self) -> None:
        self._view.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        if self._frontend_ready:
            self._view.page().runJavaScript("window.whaleTerminal && window.whaleTerminal.focus();")

    def start_pi(
        self,
        cwd: str,
        permission_mode: PermissionMode,
        session_file: str = "",
        provider: str = "",
        model_id: str = "",
    ) -> None:
        spec = {
            "cwd": cwd if Path(cwd).is_dir() else str(Path.home()),
            "permission_mode": permission_mode,
            "session_file": session_file,
            "provider": provider,
            "model_id": model_id,
        }
        if not self._frontend_ready:
            self._pending_launch = spec
            return
        self._spawn_now(spec)

    def _on_frontend_ready(self, cols: int, rows: int) -> None:
        self._frontend_ready = True
        self._cols = cols
        self._rows = rows
        if self._pending_launch is not None:
            spec = self._pending_launch
            self._pending_launch = None
            self._spawn_now(spec)

    def _emit_local_message(self, text: str) -> None:
        b64 = base64.b64encode(text.encode("utf-8", errors="replace")).decode("ascii")
        self._bridge.outputChunk.emit(b64)

    def _spawn_now(self, spec: dict[str, Any]) -> None:
        self.stop()
        self._bridge.clearRequested.emit()

        try:
            from winpty import PtyProcess
        except Exception as exc:
            self._emit_local_message(f"\r\n[错误] 未安装 pywinpty，无法启动内嵌终端：{exc}\r\n")
            return

        cli_args = build_pi_tui_args(
            permission_mode=spec["permission_mode"],
            provider=spec["provider"],
            model_id=spec["model_id"],
            session_file=spec["session_file"],
            terminal_theme="dark",
        )
        argv = resolve_pi_launch_command(cli_args)
        if not argv:
            self._emit_local_message(
                "\r\n[提示] 未检测到本机 pi CLI，请先安装 @earendil-works/pi-coding-agent 并配置模型。\r\n"
            )
            return

        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env["COLORTERM"] = "truecolor"
        env["FORCE_COLOR"] = "3"

        self._stopping = False
        self._generation += 1
        gen = self._generation

        try:
            pty = PtyProcess.spawn(
                argv,
                cwd=spec["cwd"],
                env=env,
                dimensions=(self._rows, self._cols),
            )
        except Exception as exc:
            self._emit_local_message(f"\r\n[错误] 启动 pi 终端失败：{exc}\r\n")
            return

        self._pty = pty
        threading.Thread(
            target=self._reader_loop,
            args=(pty, gen),
            name=f"whale-conpty-reader-{gen}",
            daemon=True,
        ).start()
        self.focus_terminal()

    def _reader_loop(self, pty: Any, gen: int) -> None:
        try:
            while not self._stopping and gen == self._generation:
                try:
                    data = pty.read(4096)
                except EOFError:
                    break
                except Exception:
                    if not pty.isalive():
                        break
                    continue
                if not data:
                    if not pty.isalive():
                        break
                    continue
                raw_bytes = data.encode("utf-8", errors="replace") if isinstance(data, str) else bytes(data)
                b64 = base64.b64encode(raw_bytes).decode("ascii")
                if gen == self._generation:
                    self._bridge.outputChunk.emit(b64)
        finally:
            if gen == self._generation and not self._stopping:
                code = getattr(pty, "exitstatus", None)
                self._emit_local_message("\r\n\x1b[90m[pi 终端已退出 — 点击左侧“新建会话”可重新启动]\x1b[0m\r\n")
                self.process_exited.emit(int(code) if isinstance(code, int) else 0)

    def _write_pty(self, data: str) -> None:
        pty = self._pty
        if pty is None:
            return
        try:
            with self._write_lock:
                if pty.isalive():
                    pty.write(data)
        except Exception:
            pass

    def _on_terminal_resized(self, cols: int, rows: int) -> None:
        self._cols = cols
        self._rows = rows
        pty = self._pty
        if pty is not None:
            try:
                if pty.isalive():
                    pty.setwinsize(rows, cols)
            except Exception:
                pass

    def _on_files_dropped(self, paths: list[str]) -> None:
        text = quote_dropped_paths(paths)
        if text:
            self._write_pty(text + " ")
            self.focus_terminal()

    def stop(self) -> None:
        self._pending_launch = None
        pty = self._pty
        self._pty = None
        self._stopping = True
        if pty is None:
            return
        try:
            if pty.isalive():
                pty.terminate(force=True)
        except Exception:
            pass
        try:
            pty.close()
        except Exception:
            pass
