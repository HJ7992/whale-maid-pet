"""Data models, permission definitions, attachment encoding, and config persistence."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
TEXT_INLINE_EXTENSIONS = {
    ".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".csv", ".xml", ".html", ".css", ".sql", ".sh",
    ".bat", ".ps1", ".java", ".go", ".rs", ".c", ".cpp", ".h", ".hpp", ".log",
}
MAX_INLINE_TEXT_BYTES = 12 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024


class PermissionMode(Enum):
    """Four-tier permission control mapped to Pi CLI flags / permission gate extension."""

    CHAT_ONLY = "chat_only"
    READ_ONLY = "read_only"
    ASK_CONFIRM = "ask_confirm"
    FULL_AUTO = "full_auto"

    @property
    def label(self) -> str:
        return {
            PermissionMode.CHAT_ONLY: "纯对话",
            PermissionMode.READ_ONLY: "只读",
            PermissionMode.ASK_CONFIRM: "需确认",
            PermissionMode.FULL_AUTO: "全自动",
        }[self]

    @property
    def description(self) -> str:
        return {
            PermissionMode.CHAT_ONLY: "禁用所有工具，仅文字/图片对话",
            PermissionMode.READ_ONLY: "仅允许读取与检索文件，不可修改或跑命令",
            PermissionMode.ASK_CONFIRM: "读写文件与执行命令前弹窗审批（推荐）",
            PermissionMode.FULL_AUTO: "允许所有工具自动执行，不弹窗",
        }[self]

    @classmethod
    def from_value(cls, value: str | None) -> "PermissionMode":
        for mode in cls:
            if mode.value == value:
                return mode
        return cls.ASK_CONFIRM


@dataclass
class AttachmentItem:
    path: str
    name: str
    is_image: bool
    mime_type: str
    size_bytes: int

    @classmethod
    def from_path(cls, file_path: str | Path) -> "AttachmentItem":
        p = Path(file_path).resolve()
        ext = p.suffix.lower()
        is_image = ext in IMAGE_EXTENSIONS
        mime, _ = mimetypes.guess_type(str(p))
        if not mime:
            mime = "image/png" if is_image else "application/octet-stream"
        size = p.stat().st_size if p.exists() else 0
        return cls(
            path=str(p),
            name=p.name,
            is_image=is_image,
            mime_type=mime,
            size_bytes=size,
        )


@dataclass
class ModelInfo:
    provider: str
    model_id: str
    name: str
    supports_images: bool = False
    supports_reasoning: bool = False

    @property
    def display_label(self) -> str:
        short = self.model_id or self.name
        return f"{short} ({self.provider})"

    @property
    def key(self) -> str:
        return f"{self.provider}/{self.model_id}"

    @classmethod
    def from_rpc(cls, raw: dict[str, Any]) -> "ModelInfo":
        inputs = raw.get("input") or []
        return cls(
            provider=str(raw.get("provider") or ""),
            model_id=str(raw.get("id") or ""),
            name=str(raw.get("name") or raw.get("id") or ""),
            supports_images="image" in inputs,
            supports_reasoning=bool(raw.get("reasoning", False)),
        )


@dataclass
class SlashCommandItem:
    name: str
    description: str
    source: str  # "local" | "skill" | "prompt" | "extension"

    @property
    def trigger(self) -> str:
        return self.name if self.name.startswith("/") else f"/{self.name}"


LOCAL_SLASH_COMMANDS: tuple[SlashCommandItem, ...] = (
    SlashCommandItem(name="new", description="开启全新的智能体会话（清空上下文）", source="local"),
    SlashCommandItem(name="compact", description="压缩当前长会话上下文以节省 Token", source="local"),
    SlashCommandItem(name="cwd", description="选择并切换智能体工作目录", source="local"),
    SlashCommandItem(name="open", description="展开右下角大肥鱼的思考框桌面版", source="local"),
    SlashCommandItem(name="clear", description="清空当前界面显示的对话历史", source="local"),
)


@dataclass
class ToolCallRecord:
    tool_call_id: str
    tool_name: str
    args: dict[str, Any] = field(default_factory=dict)
    output: str = ""
    is_error: bool = False
    duration_ms: int | None = None
    status: str = "running"  # "running" | "done" | "error"


@dataclass
class ChatMessage:
    role: str  # "user" | "assistant" | "system"
    text: str = ""
    thinking: str = ""
    attachments: list[AttachmentItem] = field(default_factory=list)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    is_streaming: bool = False
    error: str = ""


def _default_config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "WhaleMaidPet" / "config.json"
    return Path.home() / ".whale_maid_pet" / "config.json"


@dataclass
class AgentConfig:
    cwd: str = field(default_factory=lambda: str(Path.home()))
    permission_mode: str = PermissionMode.ASK_CONFIRM.value
    provider: str = ""
    model_id: str = ""
    pet_size: int = 240
    allow_walk: bool = True
    always_on_top: bool = True
    terminal_theme: str = "warm"

    @classmethod
    def load(cls, path: Path | None = None) -> "AgentConfig":
        cfg_path = path or _default_config_path()
        if not cfg_path.exists():
            return cls()
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        cwd = str(raw.get("cwd") or Path.home())
        if not Path(cwd).is_dir():
            cwd = str(Path.home())
        pet_size = int(raw.get("pet_size", 240))
        if pet_size not in (180, 240, 300):
            pet_size = 240
        term_theme = str(raw.get("terminal_theme") or "warm")
        if term_theme not in ("warm", "dark"):
            term_theme = "warm"
        return cls(
            cwd=cwd,
            permission_mode=PermissionMode.from_value(raw.get("permission_mode")).value,
            provider=str(raw.get("provider") or ""),
            model_id=str(raw.get("model_id") or ""),
            pet_size=pet_size,
            allow_walk=bool(raw.get("allow_walk", True)),
            always_on_top=bool(raw.get("always_on_top", True)),
            terminal_theme=term_theme,
        )

    def save(self, path: Path | None = None) -> None:
        cfg_path = path or _default_config_path()
        try:
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text(
                json.dumps(asdict(self), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass


def build_prompt_payload(
    text: str,
    attachments: list[AttachmentItem],
    permission_mode: PermissionMode,
    model_supports_images: bool,
) -> tuple[str, list[dict[str, str]], list[str]]:
    """Build Pi RPC prompt message, base64 image payloads, and user-facing warnings."""
    images: list[dict[str, str]] = []
    warnings: list[str] = []
    ref_lines: list[str] = []
    inline_blocks: list[str] = []

    for item in attachments:
        p = Path(item.path)
        if not p.exists():
            warnings.append(f"附件不存在，已跳过：{item.name}")
            continue

        if item.is_image:
            if model_supports_images:
                if item.size_bytes > MAX_IMAGE_BYTES:
                    warnings.append(f"图片 {item.name} 超过 10MB，改为路径引用")
                    ref_lines.append(f"- {item.path} (image)")
                else:
                    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
                    images.append({
                        "type": "image",
                        "data": b64,
                        "mimeType": item.mime_type,
                    })
            else:
                warnings.append(f"当前模型不支持图片输入，{item.name} 已作为路径附带")
                ref_lines.append(f"- {item.path} (image)")
            continue

        # Non-image file handling
        ext = p.suffix.lower()
        if permission_mode == PermissionMode.CHAT_ONLY and ext in TEXT_INLINE_EXTENSIONS:
            try:
                raw_bytes = p.read_bytes()
                snippet = raw_bytes[:MAX_INLINE_TEXT_BYTES].decode("utf-8", errors="replace")
                truncated = len(raw_bytes) > MAX_INLINE_TEXT_BYTES
                suffix = "\n... (内容过长已截断)" if truncated else ""
                inline_blocks.append(f"### 附带文件：{item.name}\n```\n{snippet}{suffix}\n```")
                continue
            except Exception:
                pass
        ref_lines.append(f"- {item.path}")

    parts: list[str] = []
    if ref_lines:
        parts.append("[附带文件，请结合内容处理]\n" + "\n".join(ref_lines))
    if inline_blocks:
        parts.append("\n\n".join(inline_blocks))
    cleaned_text = text.strip()
    if cleaned_text:
        parts.append(cleaned_text)
    elif images or ref_lines or inline_blocks:
        parts.append("请帮我查看并分析以上附带内容。")

    return "\n\n".join(parts), images, warnings
