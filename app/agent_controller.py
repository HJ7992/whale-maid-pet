"""Rigidly docked controller pairing 小鲸女仆 with the smoked dark frosted-glass Pi terminal."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect
from PySide6.QtWidgets import QFileDialog

from agent_models import AgentConfig, PermissionMode
from session_store import PiSessionEntry
from thought_bubble_window import ThoughtBubbleWindow, ThoughtTailOverlay

PET_DOCK_GAP_X = 16
PET_DOCK_OFFSET_Y = 8


def compute_locked_pet_pos(win_rect: QRect, pet_size: int) -> QPoint:
    """Compute 小鲸女仆's fixed relative position docked beside the terminal's bottom-right edge."""
    px = win_rect.left() + win_rect.width() + PET_DOCK_GAP_X
    py = win_rect.top() + win_rect.height() - pet_size + PET_DOCK_OFFSET_Y
    return QPoint(px, py)


def clamp_locked_pair_origin(
    win_pos: QPoint,
    win_size: tuple[int, int],
    pet_size: int,
    screen_geo: QRect,
) -> QPoint:
    """Clamp the combined (terminal + docked pet) bounding box inside `screen_geo` without breaking relative offset."""
    w, h = win_size
    total_w = w + PET_DOCK_GAP_X + pet_size
    min_x = screen_geo.left() + 8
    max_x = screen_geo.right() - total_w - 8
    if max_x < min_x:
        # Screen narrower than combined width: allow slight edge tuck on the right while keeping window usable
        max_x = max(min_x, screen_geo.right() - w - 8)
    min_y = screen_geo.top() + 8
    max_y = screen_geo.bottom() - h - 8
    if max_y < min_y:
        max_y = min_y
    return QPoint(
        max(min_x, min(win_pos.x(), max_x)),
        max(min_y, min(win_pos.y(), max_y)),
    )


class AgentController(QObject):
    """Coordinates 小鲸女仆 rigidly locked to the frosted-glass Pi terminal window."""

    def __init__(
        self,
        pet_window,
        config: AgentConfig | None = None,
        enable_terminal: bool = True,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._pet = pet_window
        self._config = config or AgentConfig.load()

        self._permission_mode = PermissionMode.from_value(self._config.permission_mode)
        self._cwd = self._config.cwd
        self._active_session_file = ""
        self._minimized = False
        self._syncing_pair = False

        self.thought_window = ThoughtBubbleWindow(enable_terminal=enable_terminal)
        self.thought_tail = ThoughtTailOverlay()

        self._wire_signals()
        self.thought_window.set_cwd(self._cwd)
        self.thought_window.set_permission_mode(self._permission_mode)

    @property
    def config(self) -> AgentConfig:
        return self._config

    @property
    def is_minimized(self) -> bool:
        return self._minimized

    def _wire_signals(self) -> None:
        self._pet.double_clicked.connect(self.open_or_restore_terminal)
        self._pet.locked_drag_delta.connect(self.move_locked_pair_by)
        self._pet.size_changed.connect(self._on_pet_size_changed)
        self._pet.open_desktop_requested.connect(self.open_or_restore_terminal)
        self._pet.change_cwd_requested.connect(self.prompt_pick_cwd)

        self.thought_window.minimized.connect(self._on_terminal_minimized)
        self.thought_window.closed.connect(self._on_terminal_closed)
        self.thought_window.maximized_changed.connect(self._on_maximized_changed)
        self.thought_window.new_session_requested.connect(self.start_new_terminal_session)
        self.thought_window.session_selected.connect(self.open_session_entry)
        self.thought_window.cwd_change_requested.connect(self.set_cwd)
        self.thought_window.permission_changed.connect(self.set_permission_mode)
        self.thought_window.drag_delta_requested.connect(self.move_locked_pair_by)
        self.thought_window.geometry_changed.connect(self._sync_locked_pair)

    def shutdown(self) -> None:
        self._config.pet_size = self._pet.pet_size
        self._config.allow_walk = self._pet.allow_walk
        self._config.always_on_top = self._pet.always_on_top
        self._config.save()
        self._pet.set_locked_pair_mode(False)
        self._pet.set_exclusion_rect(None)
        self.thought_tail.stop_tail()
        self.thought_window.stop_terminal()
        self.thought_window.hide()

    # ── Rigid pair layout & synchronized dragging ──────────────────

    def _default_window_rect(self) -> QRect:
        geo = self._pet.current_screen_geo()
        pet_size = self._pet.pet_size
        target_w = max(840, min(1060, geo.width() - pet_size - PET_DOCK_GAP_X - 48))
        target_h = max(520, min(680, geo.height() - 100))
        # Anchor pair gracefully toward bottom-right while keeping pet cleanly inside work-area
        raw_x = geo.right() - (target_w + PET_DOCK_GAP_X + pet_size) - 24
        raw_y = geo.bottom() - target_h - 22
        origin = clamp_locked_pair_origin(QPoint(raw_x, raw_y), (target_w, target_h), pet_size, geo)
        return QRect(origin.x(), origin.y(), target_w, target_h)

    def move_locked_pair_by(self, delta: QPoint) -> None:
        """Move both the frosted terminal window and docked 小鲸女仆 synchronously by `delta`."""
        if not self.thought_window.isVisible() or self.thought_window.is_maximized_custom:
            return
        geo = self._pet.current_screen_geo()
        cur = self.thought_window.geometry()
        clamped = clamp_locked_pair_origin(
            cur.topLeft() + delta,
            (cur.width(), cur.height()),
            self._pet.pet_size,
            geo,
        )
        if clamped != cur.topLeft():
            self._syncing_pair = True
            try:
                self.thought_window.move(clamped)
                self._place_pet_and_tail()
            finally:
                self._syncing_pair = False

    def _pet_head_point(self) -> QPoint:
        g = self._pet.geometry()
        return QPoint(g.left() + int(g.width() * 0.44), g.top() + int(g.height() * 0.24))

    def _place_pet_and_tail(self) -> None:
        win_geo = self.thought_window.geometry()
        pet_pos = compute_locked_pet_pos(win_geo, self._pet.pet_size)
        if self._pet.pos() != pet_pos:
            self._pet.move(pet_pos)
        if not self._pet.isVisible():
            self._pet.show()
        self._pet.raise_()
        if not self.thought_tail.isVisible():
            self.thought_tail.start_tail(self._pet_head_point(), win_geo)
        else:
            self.thought_tail.update_endpoints(self._pet_head_point(), win_geo)
            self.thought_tail.raise_()

    def _sync_locked_pair(self) -> None:
        if self._syncing_pair or not self.thought_window.isVisible():
            return
        if self.thought_window.is_maximized_custom:
            self.thought_tail.stop_tail()
            self._pet.hide()
            return
        self._syncing_pair = True
        try:
            # Ensure resizing the window keeps the whole pair inside screen bounds
            geo = self._pet.current_screen_geo()
            cur = self.thought_window.geometry()
            clamped = clamp_locked_pair_origin(
                cur.topLeft(),
                (cur.width(), cur.height()),
                self._pet.pet_size,
                geo,
            )
            if clamped != cur.topLeft():
                self.thought_window.move(clamped)
            self._place_pet_and_tail()
        finally:
            self._syncing_pair = False

    # ── Direct double-click open / restore / minimize / close ──────

    def open_or_restore_terminal(self) -> None:
        """Double-clicking the pet directly opens or restores the frosted-glass Pi terminal."""
        if self.thought_window.isVisible():
            self.thought_window.raise_()
            self.thought_window.activateWindow()
            if self.thought_window.terminal is not None:
                self.thought_window.terminal.focus_terminal()
            return

        # Restore a minimized live terminal without restarting Pi
        if self._minimized and self.thought_window.is_terminal_running:
            self._minimized = False
            self._pet.enter_thought_expanded()
            self._pet.set_locked_pair_mode(True)
            rect = self.thought_window._normal_geo or self._default_window_rect()
            self.thought_window.open_with_rect(rect)
            self._sync_locked_pair()
            return

        self._minimized = False
        self._pet.enter_thought_expanded()
        self._pet.set_locked_pair_mode(True)

        rect = self.thought_window._normal_geo or self._default_window_rect()
        self.thought_window.open_with_rect(rect)
        self._sync_locked_pair()
        self.thought_window.start_terminal_session(
            cwd=self._cwd,
            permission_mode=self._permission_mode,
            session_file=self._active_session_file,
            provider=self._config.provider,
            model_id=self._config.model_id,
        )

    def _on_terminal_minimized(self) -> None:
        self._minimized = True
        self.thought_tail.stop_tail()
        self._pet.set_locked_pair_mode(False)
        if not self._pet.isVisible():
            self._pet.show()
        self._pet.exit_agent_mode()

    def _on_terminal_closed(self) -> None:
        self._minimized = False
        self.thought_tail.stop_tail()
        self._pet.set_locked_pair_mode(False)
        if not self._pet.isVisible():
            self._pet.show()
        self._pet.exit_agent_mode()

    def _on_maximized_changed(self, is_max: bool) -> None:
        if is_max:
            self.thought_tail.stop_tail()
            self._pet.hide()
        else:
            self._pet.show()
            self._sync_locked_pair()

    # ── Session sidebar & configuration actions ────────────────────

    def open_session_entry(self, entry: PiSessionEntry) -> None:
        self._active_session_file = entry.path
        if entry.cwd and Path(entry.cwd).is_dir():
            resolved = str(Path(entry.cwd).resolve())
            self._cwd = resolved
            self._config.cwd = resolved
            self._config.save()
        self.thought_window.start_terminal_session(
            cwd=self._cwd,
            permission_mode=self._permission_mode,
            session_file=entry.path,
            provider=self._config.provider,
            model_id=self._config.model_id,
        )

    def start_new_terminal_session(self) -> None:
        self._active_session_file = ""
        if self.thought_window.isVisible():
            self.thought_window.start_terminal_session(
                cwd=self._cwd,
                permission_mode=self._permission_mode,
                session_file="",
                provider=self._config.provider,
                model_id=self._config.model_id,
            )

    def prompt_pick_cwd(self) -> None:
        folder = QFileDialog.getExistingDirectory(self._pet, "选择 Pi 终端工作目录", self._cwd)
        if folder:
            self.set_cwd(folder)

    def set_cwd(self, new_cwd: str) -> None:
        p = Path(new_cwd)
        if not p.is_dir():
            return
        resolved = str(p.resolve())
        if resolved == self._cwd:
            return
        self._cwd = resolved
        self._active_session_file = ""
        self._config.cwd = resolved
        self._config.save()
        self.thought_window.set_cwd(resolved)
        if self.thought_window.isVisible():
            self.thought_window.start_terminal_session(
                cwd=self._cwd,
                permission_mode=self._permission_mode,
                session_file="",
                provider=self._config.provider,
                model_id=self._config.model_id,
            )

    def set_permission_mode(self, mode: PermissionMode) -> None:
        if mode == self._permission_mode:
            return
        self._permission_mode = mode
        self._config.permission_mode = mode.value
        self._config.save()
        self.thought_window.set_permission_mode(mode)
        if self.thought_window.isVisible():
            self.thought_window.start_terminal_session(
                cwd=self._cwd,
                permission_mode=self._permission_mode,
                session_file=self._active_session_file,
                provider=self._config.provider,
                model_id=self._config.model_id,
            )

    def _on_pet_size_changed(self, new_size: int) -> None:
        self._config.pet_size = new_size
        self._config.save()
        self._sync_locked_pair()
