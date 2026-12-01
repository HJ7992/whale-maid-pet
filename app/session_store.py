"""Scanner and metadata parser for Pi CLI JSONL session files (~/.pi/agent/sessions)."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


def default_pi_sessions_roots() -> list[Path]:
    """Return all candidate Pi session directories (custom PI_CODING_AGENT_DIR + default ~/.pi/agent/sessions)."""
    roots: list[Path] = []
    seen: set[str] = set()
    candidates: list[Path] = []
    custom = os.environ.get("PI_CODING_AGENT_DIR")
    if custom:
        candidates.append(Path(custom) / "sessions")
    candidates.append(Path.home() / ".pi" / "agent" / "sessions")
    for p in candidates:
        key = _norm_cwd(str(p))
        if key not in seen and p.exists():
            seen.add(key)
            roots.append(p)
    return roots


def default_pi_sessions_root() -> Path:
    roots = default_pi_sessions_roots()
    return roots[0] if roots else (Path.home() / ".pi" / "agent" / "sessions")


@dataclass
class PiSessionEntry:
    path: str
    session_id: str
    cwd: str
    title: str
    updated_ts: float
    folder_name: str
    message_count: int = 0

    @property
    def relative_time(self) -> str:
        delta = max(0.0, time.time() - self.updated_ts)
        if delta < 60:
            return "刚刚"
        if delta < 3600:
            return f"{int(delta // 60)}分钟前"
        if delta < 86400:
            return f"{int(delta // 3600)}小时前"
        dt = datetime.fromtimestamp(self.updated_ts)
        now = datetime.now()
        if dt.year == now.year:
            return dt.strftime("%m-%d %H:%M")
        return dt.strftime("%Y-%m-%d")


def _extract_user_text(msg_obj: dict) -> str:
    content = msg_obj.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for blk in content:
            if isinstance(blk, dict) and blk.get("type") == "text":
                t = str(blk.get("text") or "").strip()
                if t:
                    parts.append(t)
        return " ".join(parts).strip()
    return ""


def parse_pi_session_file(path: Path) -> PiSessionEntry | None:
    """Parse lightweight display metadata from a single Pi session JSONL file."""
    if not path.is_file():
        return None
    session_id = path.stem
    cwd = ""
    session_name = ""
    first_user_prompt = ""
    user_count = 0

    try:
        mtime = path.stat().st_mtime
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for idx, raw_line in enumerate(fh):
                if idx > 120 and first_user_prompt and session_name:
                    break
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue
                rtype = rec.get("type")
                if rtype == "session":
                    session_id = str(rec.get("id") or session_id)
                    cwd = str(rec.get("cwd") or cwd)
                elif rtype == "session_info":
                    name = str(rec.get("name") or "").strip()
                    if name:
                        session_name = name
                elif rtype == "message":
                    msg = rec.get("message")
                    if isinstance(msg, dict) and msg.get("role") == "user":
                        user_count += 1
                        if not first_user_prompt:
                            txt = _extract_user_text(msg)
                            if txt:
                                # Clean newlines and attachment header noise for compact title
                                clean = " ".join(txt.splitlines()).strip()
                                first_user_prompt = clean
    except Exception:
        return None

    title = session_name or first_user_prompt or "未命名新会话"
    if len(title) > 42:
        title = title[:41] + "…"
    folder_name = Path(cwd).name if cwd else path.parent.name
    if not folder_name:
        folder_name = cwd or "默认目录"

    return PiSessionEntry(
        path=str(path),
        session_id=session_id,
        cwd=cwd,
        title=title,
        updated_ts=mtime,
        folder_name=folder_name,
        message_count=user_count,
    )


def _norm_cwd(p: str) -> str:
    if not p:
        return ""
    try:
        return os.path.normcase(os.path.normpath(p))
    except Exception:
        return p.lower()


def scan_pi_sessions(
    sessions_root: Path | None = None,
    cwd_filter: str = "",
    include_empty: bool = False,
    limit: int = 80,
) -> list[PiSessionEntry]:
    """Scan Pi session files across configured roots sorted by most-recently-modified first."""
    roots = [sessions_root] if sessions_root is not None else default_pi_sessions_roots()
    roots = [r for r in roots if r is not None and r.exists()]
    if not roots:
        return []

    raw_files: list[Path] = []
    seen_paths: set[str] = set()
    for root in roots:
        try:
            for p in root.rglob("*.jsonl"):
                k = _norm_cwd(str(p))
                if k not in seen_paths:
                    seen_paths.add(k)
                    raw_files.append(p)
        except Exception:
            continue

    try:
        candidates = sorted(
            raw_files,
            key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
            reverse=True,
        )
    except Exception:
        return []

    norm_filter = _norm_cwd(cwd_filter)
    entries: list[PiSessionEntry] = []
    for fpath in candidates:
        if len(entries) >= limit:
            break
        entry = parse_pi_session_file(fpath)
        if entry is None:
            continue
        if not include_empty and entry.message_count == 0 and entry.title == "未命名新会话":
            continue
        if norm_filter and _norm_cwd(entry.cwd) != norm_filter:
            continue
        entries.append(entry)
    return entries


def delete_pi_session(path: str) -> bool:
    try:
        p = Path(path)
        if p.is_file():
            p.unlink()
            return True
    except Exception:
        pass
    return False
