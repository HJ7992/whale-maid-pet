"""Lightweight standalone PySide6 desktop pet with Pi Agent integration: 小鲸女仆."""

from __future__ import annotations

import math
import random
import sys
import time
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BASE_DIR = Path(sys._MEIPASS)
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
SPRITES_DIR = BASE_DIR / "assets" / "sprites"

SLEEP_DURATION = 20.0
OTHER_DURATION = 5.0
WALK_FRAME_COUNT = 8
CLICK_DEBOUNCE_MS = 220

REQUIRED_SPRITES = (
    "idle_derpy",
    "idle_blink",
    "salute_goofy",
    "raised_dizzy",
    "study_blank",
    "walk_derpy",
    "touch_head",
    "sleep",
    "sleep_blanket",
    "eat",
    "hold_board",
)

ACTION_POSES = (
    "salute_goofy",
    "study_blank",
    "eat",
    "sleep_blanket",
    "touch_head",
)

CLICK_REACTIONS = ("salute_goofy", "touch_head", "eat")


class PetState(Enum):
    IDLE = auto()
    WALK_LEFT = auto()
    WALK_RIGHT = auto()
    ACTION = auto()
    DRAG = auto()
    THINKING = auto()
    HOLDING_BOARD = auto()
    THOUGHT_EXPANDED = auto()


_AGENT_LOCKED_STATES = {
    PetState.THINKING,
    PetState.HOLDING_BOARD,
    PetState.THOUGHT_EXPANDED,
}


def resolve_outside_exclusion(
    pos: QPoint,
    pet_size: int,
    exclusion: QRect | None,
    screen_geo: QRect,
    gap: int = 6,
) -> QPoint:
    """Keep the pet's visual body strictly outside `exclusion` (e.g. embedded terminal window)."""
    if exclusion is None or exclusion.isNull() or not exclusion.isValid():
        return pos

    # Visual sprite occupancy inside the square window (matches cutout bbox ~14%..86% x, 10%..95% y)
    pad_l = int(pet_size * 0.14)
    pad_r = int(pet_size * 0.14)
    pad_t = int(pet_size * 0.10)
    pad_b = int(pet_size * 0.05)

    def visual_rect_at(x: int, y: int) -> QRect:
        return QRect(
            x + pad_l,
            y + pad_t,
            max(1, pet_size - pad_l - pad_r),
            max(1, pet_size - pad_t - pad_b),
        )

    blocked = exclusion.adjusted(-gap, -gap, gap, gap)
    cur_vis = visual_rect_at(pos.x(), pos.y())
    if not cur_vis.intersects(blocked):
        return pos

    # 4 push-out candidates placing visual body strictly outside each edge of `blocked`
    cand_right = QPoint(blocked.right() + 1 - pad_l, pos.y())
    cand_left = QPoint(blocked.left() - (pet_size - pad_r), pos.y())
    cand_bottom = QPoint(pos.x(), blocked.bottom() + 1 - pad_t)
    cand_top = QPoint(pos.x(), blocked.top() - (pet_size - pad_b))

    min_x = screen_geo.left() - pad_l
    max_x = screen_geo.right() - (pet_size - pad_r)
    min_y = screen_geo.top() - pad_t
    max_y = screen_geo.bottom() - (pet_size - pad_b)

    def clamp_pt(pt: QPoint) -> QPoint:
        return QPoint(max(min_x, min(pt.x(), max_x)), max(min_y, min(pt.y(), max_y)))

    valid_non_overlapping: list[tuple[float, QPoint]] = []
    fallback_candidates: list[tuple[int, float, QPoint]] = []

    for raw in (cand_right, cand_left, cand_bottom, cand_top):
        clamped = clamp_pt(raw)
        vr = visual_rect_at(clamped.x(), clamped.y())
        dist = math.hypot(clamped.x() - pos.x(), clamped.y() - pos.y())
        if not vr.intersects(blocked):
            valid_non_overlapping.append((dist, clamped))
        else:
            inter = vr.intersected(blocked)
            overlap_area = max(0, inter.width()) * max(0, inter.height())
            fallback_candidates.append((overlap_area, dist, clamped))

    if valid_non_overlapping:
        valid_non_overlapping.sort(key=lambda item: item[0])
        return valid_non_overlapping[0][1]

    # If terminal covers almost the entire screen, choose the candidate with minimal overlap
    fallback_candidates.sort(key=lambda item: (item[0], item[1]))
    return fallback_candidates[0][2]


class WhalePetWindow(QWidget):
    """Frameless transparent desktop pet with instant drag, autonomous actions, and Pi Agent states."""

    double_clicked = Signal()
    geometry_changed = Signal()
    size_changed = Signal(int)
    locked_drag_delta = Signal(QPoint)
    open_desktop_requested = Signal()
    show_last_board_requested = Signal()
    change_cwd_requested = Signal()

    def __init__(
        self,
        initial_size: int = 240,
        enable_tray: bool = True,
        allow_walk: bool = True,
        always_on_top: bool = True,
    ) -> None:
        super().__init__()
        self._pet_size = initial_size
        self._allow_walk = allow_walk
        self._always_on_top = always_on_top

        self._sprites, self._walk_left_frames, self._walk_right_frames = self._load_sprites()
        self._state = PetState.IDLE
        self._pre_drag_state: PetState | None = None
        self._action_pose = "salute_goofy"

        now = time.monotonic()
        self._state_until = now + OTHER_DURATION
        self._sleep_locked_until = 0.0
        self._next_blink_at = now + random.uniform(1.8, 3.2)
        self._blink_until = 0.0
        self._last_tick = now
        self._phase = 0.0
        self._walk_x_accum = 0.0

        self._pressed = False
        self._dragging = False
        self._press_global = QPoint()
        self._last_drag_global = QPoint()
        self._press_win_pos = QPoint()
        self._exclusion_rect: QRect | None = None
        self._locked_pair_mode = False

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(CLICK_DEBOUNCE_MS)
        self._click_timer.timeout.connect(self._fire_single_click_reaction)

        self._glide_anim: QPropertyAnimation | None = None

        self._setup_window()
        self._setup_tray() if enable_tray else None
        self.reset_to_corner()

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    @property
    def pet_size(self) -> int:
        return self._pet_size

    @property
    def allow_walk(self) -> bool:
        return self._allow_walk

    @property
    def always_on_top(self) -> bool:
        return self._always_on_top

    @staticmethod
    def _load_sprites() -> tuple[dict[str, QPixmap], list[QPixmap], list[QPixmap]]:
        sprites: dict[str, QPixmap] = {}
        for name in REQUIRED_SPRITES:
            path = SPRITES_DIR / f"{name}.png"
            if not path.exists():
                raise FileNotFoundError(f"Missing sprite: {path}")
            pix = QPixmap(str(path))
            if pix.isNull():
                raise ValueError(f"Failed to load sprite: {path}")
            sprites[name] = pix

        walk_left_frames: list[QPixmap] = []
        walk_right_frames: list[QPixmap] = []
        for idx in range(WALK_FRAME_COUNT):
            fpath = SPRITES_DIR / f"walk_left_{idx}.png"
            if not fpath.exists():
                raise FileNotFoundError(f"Missing walk frame: {fpath}")
            lpix = QPixmap(str(fpath))
            if lpix.isNull():
                raise ValueError(f"Failed to load walk frame: {fpath}")
            walk_left_frames.append(lpix)
            walk_right_frames.append(QPixmap.fromImage(QImage(str(fpath)).mirrored(True, False)))

        return sprites, walk_left_frames, walk_right_frames

    def _setup_window(self) -> None:
        self.setWindowTitle("小鲸女仆")
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self._always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFixedSize(QSize(self._pet_size, self._pet_size))
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def _setup_tray(self) -> None:
        icon_path = SPRITES_DIR / "icon.png"
        icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon(self._sprites["salute_goofy"])
        self.setWindowIcon(icon)
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip("小鲸女仆桌宠 · Pi 智能体")
        self._tray.setContextMenu(self._build_menu())
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.reset_to_corner()
            self.double_clicked.emit()

    def _build_menu(self) -> QMenu:
        menu = QMenu(self)

        act_desktop = menu.addAction("⌨ 打开 / 恢复 Pi 终端 (双击)")
        act_desktop.triggered.connect(self.open_desktop_requested.emit)

        act_cwd = menu.addAction("📁 切换终端工作目录")
        act_cwd.triggered.connect(self.change_cwd_requested.emit)

        menu.addSeparator()

        act_do = menu.addAction("随机做个动作")
        act_do.triggered.connect(lambda: self.trigger_random_action())

        act_sleep = menu.addAction("去睡觉 (20秒)")
        act_sleep.triggered.connect(self.start_sleep)

        act_walk = menu.addAction("自由走动")
        act_walk.setCheckable(True)
        act_walk.setChecked(self._allow_walk)
        act_walk.toggled.connect(self.set_allow_walk)

        act_top = menu.addAction("始终置顶")
        act_top.setCheckable(True)
        act_top.setChecked(self._always_on_top)
        act_top.toggled.connect(self.set_always_on_top)

        size_menu = menu.addMenu("大小")
        size_group = QActionGroup(size_menu)
        size_group.setExclusive(True)
        for label, px in (("小 (180px)", 180), ("中 (240px)", 240), ("大 (300px)", 300)):
            act = QAction(label, size_menu, checkable=True)
            act.setChecked(self._pet_size == px)
            act.triggered.connect(lambda _checked=False, v=px: self.set_pet_size(v))
            size_group.addAction(act)
            size_menu.addAction(act)

        act_reset = menu.addAction("回到右下角")
        act_reset.triggered.connect(self.reset_to_corner)

        menu.addSeparator()
        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(QApplication.quit)
        return menu

    def current_screen_geo(self) -> QRect:
        screen = self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry()

    def _current_screen_geo(self) -> QRect:
        return self.current_screen_geo()

    def corner_rect(self) -> QRect:
        geo = self.current_screen_geo()
        x = geo.right() - self.width() - 36
        y = geo.bottom() - self.height() - 12
        return QRect(x, y, self.width(), self.height())

    def reset_to_corner(self) -> None:
        r = self.corner_rect()
        self.move(r.x(), r.y())

    def glide_to_corner(self, duration_ms: int = 260) -> None:
        """Smoothly animate 小鲸女仆 back to the bottom-right corner."""
        target = self.corner_rect().topLeft()
        if (self.pos() - target).manhattanLength() <= 4:
            self.move(target)
            return
        if self._glide_anim is not None:
            self._glide_anim.stop()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(duration_ms)
        anim.setStartValue(self.pos())
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._glide_anim = anim

    def _clamp_to_screen(self) -> None:
        geo = self.current_screen_geo()
        min_x = geo.left() - int(self.width() * 0.25)
        max_x = geo.right() - int(self.width() * 0.75)
        min_y = geo.top() - int(self.height() * 0.15)
        max_y = geo.bottom() - int(self.height() * 0.85)
        nx = max(min_x, min(self.x(), max_x))
        ny = max(min_y, min(self.y(), max_y))
        safe = resolve_outside_exclusion(QPoint(nx, ny), self._pet_size, self._exclusion_rect, geo)
        if safe.x() != self.x() or safe.y() != self.y():
            self.move(safe.x(), safe.y())

    def set_exclusion_rect(self, rect: QRect | None) -> None:
        """Set or clear a screen-space rectangle that the pet must never walk or be dragged into."""
        self._exclusion_rect = QRect(rect) if (rect is not None and rect.isValid()) else None
        if self._exclusion_rect is not None:
            safe = resolve_outside_exclusion(
                self.pos(), self._pet_size, self._exclusion_rect, self.current_screen_geo()
            )
            if safe != self.pos():
                self.move(safe)

    def set_allow_walk(self, enabled: bool) -> None:
        self._allow_walk = enabled
        if not enabled and self._state in (PetState.WALK_LEFT, PetState.WALK_RIGHT):
            self._enter_idle()

    def set_always_on_top(self, enabled: bool) -> None:
        self._always_on_top = enabled
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if was_visible:
            self.show()

    def set_pet_size(self, size: int) -> None:
        if size == self._pet_size:
            return
        old_cx = self.x() + self.width() // 2
        old_bottom = self.y() + self.height()
        self._pet_size = size
        self.setFixedSize(QSize(size, size))
        self.move(old_cx - size // 2, old_bottom - size)
        self._clamp_to_screen()
        self.size_changed.emit(size)
        self.update()

    # ── Agent state helpers ────────────────────────────────────────

    def enter_thinking(self) -> None:
        self._sleep_locked_until = 0.0
        self._state = PetState.THINKING
        self.update()

    def enter_holding_board(self) -> None:
        self._sleep_locked_until = 0.0
        self._state = PetState.HOLDING_BOARD
        self.update()

    def enter_thought_expanded(self) -> None:
        self._sleep_locked_until = 0.0
        self._state = PetState.THOUGHT_EXPANDED
        self.update()

    def set_locked_pair_mode(self, locked: bool) -> None:
        """When locked to the terminal window, dragging the pet moves the entire paired studio together."""
        self._locked_pair_mode = locked

    def exit_agent_mode(self) -> None:
        self._locked_pair_mode = False
        self._enter_idle()
        self.update()

    # ── Autonomous pet behaviors ───────────────────────────────────

    def _enter_idle(self) -> None:
        now = time.monotonic()
        self._state = PetState.IDLE
        self._state_until = now + OTHER_DURATION
        self._next_blink_at = now + random.uniform(1.6, 3.2)
        self._blink_until = 0.0

    def start_sleep(self) -> None:
        if self._state in _AGENT_LOCKED_STATES:
            return
        now = time.monotonic()
        self._state = PetState.ACTION
        self._action_pose = "sleep_blanket"
        self._state_until = now + SLEEP_DURATION
        self._sleep_locked_until = self._state_until
        self.update()

    def trigger_random_action(self, poses: tuple[str, ...] | None = None) -> None:
        if self._state in _AGENT_LOCKED_STATES:
            return
        pose = random.choice(ACTION_POSES if poses is None else poses)
        if pose == "sleep_blanket":
            self.start_sleep()
            return
        now = time.monotonic()
        self._state = PetState.ACTION
        self._action_pose = pose
        self._state_until = now + OTHER_DURATION
        self.update()

    def start_walk(self, direction: PetState | None = None) -> None:
        if self._state in _AGENT_LOCKED_STATES:
            return
        geo = self.current_screen_geo()
        if direction is None:
            near_left = self.x() <= geo.left() + 80
            near_right = self.x() + self.width() >= geo.right() - 80
            if near_left and not near_right:
                direction = PetState.WALK_RIGHT
            elif near_right and not near_left:
                direction = PetState.WALK_LEFT
            else:
                direction = random.choice((PetState.WALK_LEFT, PetState.WALK_RIGHT))
        self._state = direction
        self._walk_x_accum = float(self.x())
        self._state_until = time.monotonic() + OTHER_DURATION

    def _schedule_next_behavior(self) -> None:
        if self._state in _AGENT_LOCKED_STATES:
            return
        if self._state == PetState.IDLE:
            if self._allow_walk and random.random() < 0.45:
                self.start_walk()
            else:
                self.trigger_random_action()
        elif self._state in (PetState.WALK_LEFT, PetState.WALK_RIGHT, PetState.ACTION):
            self._enter_idle()

    def _on_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.001, now - self._last_tick))
        self._last_tick = now
        self._phase += dt

        if self._state == PetState.IDLE:
            if now >= self._next_blink_at:
                self._blink_until = now + random.uniform(0.18, 0.28)
                self._next_blink_at = now + random.uniform(2.2, 4.6)

        if self._state in (PetState.WALK_LEFT, PetState.WALK_RIGHT):
            speed = 62.0 * (self._pet_size / 240.0)
            geo = self.current_screen_geo()
            step = speed * dt * (-1.0 if self._state == PetState.WALK_LEFT else 1.0)
            self._walk_x_accum += step
            new_x = int(round(self._walk_x_accum))
            min_x = geo.left() + 12
            max_x = geo.right() - self.width() - 12
            if new_x <= min_x:
                new_x = min_x
                self._walk_x_accum = float(min_x)
                self._state = PetState.WALK_RIGHT
            elif new_x >= max_x:
                new_x = max_x
                self._walk_x_accum = float(max_x)
                self._state = PetState.WALK_LEFT
            if new_x != self.x():
                if self._exclusion_rect is not None:
                    safe = resolve_outside_exclusion(
                        QPoint(new_x, self.y()), self._pet_size, self._exclusion_rect, geo
                    )
                    if safe.x() != new_x or safe.y() != self.y():
                        # Hit exclusion boundary while walking: bounce back in opposite direction
                        self._walk_x_accum = float(self.x())
                        self._state = (
                            PetState.WALK_RIGHT
                            if self._state == PetState.WALK_LEFT
                            else PetState.WALK_LEFT
                        )
                    else:
                        self.move(new_x, self.y())
                else:
                    self.move(new_x, self.y())

        if self._state != PetState.DRAG and self._state not in _AGENT_LOCKED_STATES and now >= self._state_until:
            self._schedule_next_behavior()

        self.update()

    def _current_pixmap_and_motion(self) -> tuple[QPixmap, float, float, float, float, float]:
        """Return (pixmap, sx, sy, dy_frac, angle_deg, pivot_y_frac)."""
        t = self._phase
        now = time.monotonic()

        if self._state == PetState.DRAG:
            angle = 7.0 * math.sin(t * 7.2)
            return self._sprites["raised_dizzy"], 1.0, 1.0, 0.0, angle, 0.23

        if self._state == PetState.HOLDING_BOARD:
            # Gentle proud breathing keeping raised palms steady under the 3x signboard
            s = 0.5 - 0.5 * math.cos(t * 2.4)
            return self._sprites["hold_board"], 1.0 + 0.008 * s, 1.0 - 0.010 * s, 0.0, 0.0, 0.95

        if self._state in (PetState.THINKING, PetState.THOUGHT_EXPANDED):
            s = 0.5 - 0.5 * math.cos(t * 3.0)
            return self._sprites["study_blank"], 1.0 + 0.009 * s, 1.0 - 0.014 * s, 0.0, 1.3 * math.sin(t * 2.1), 0.95

        if self._state == PetState.WALK_LEFT:
            idx = int(self._phase * 10.0) % len(self._walk_left_frames)
            return self._walk_left_frames[idx], 1.0, 1.0, 0.0, 0.0, 0.95

        if self._state == PetState.WALK_RIGHT:
            idx = int(self._phase * 10.0) % len(self._walk_right_frames)
            return self._walk_right_frames[idx], 1.0, 1.0, 0.0, 0.0, 0.95

        if self._state == PetState.ACTION:
            pose = self._action_pose
            if pose == "salute_goofy":
                s = 0.5 - 0.5 * math.cos(t * 5.0)
                return self._sprites[pose], 1.0 + 0.015 * s, 1.0 - 0.024 * s, -0.012 * abs(math.sin(t * 5.0)), 0.0, 0.95
            if pose == "eat":
                s = 0.5 - 0.5 * math.cos(t * 8.0)
                return self._sprites[pose], 1.0 + 0.024 * s, 1.0 - 0.032 * s, -0.01 * s, 0.0, 0.95
            if pose in ("sleep", "sleep_blanket"):
                s = 0.5 - 0.5 * math.cos(t * 2.2)
                return self._sprites[pose], 1.0 + 0.014 * s, 1.0 - 0.020 * s, 0.0, 0.0, 0.95
            if pose == "touch_head":
                s = math.sin(t * 6.5)
                return self._sprites[pose], 1.01, 0.985, 0.0, 2.5 * s, 0.95
            s = 0.5 - 0.5 * math.cos(t * 3.0)
            return self._sprites[pose], 1.0 + 0.008 * s, 1.0 - 0.014 * s, 0.0, 1.2 * math.sin(t * 2.0), 0.95

        pix = self._sprites["idle_blink"] if now < self._blink_until else self._sprites["idle_derpy"]
        s = 0.5 - 0.5 * math.cos(t * 2.8)
        return pix, 1.0 + 0.011 * s, 1.0 - 0.020 * s, 0.0, 0.0, 0.95

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        pix, sx, sy, dy_frac, angle, pivot_y_frac = self._current_pixmap_and_motion()
        w = float(self.width())
        h = float(self.height())
        px = w * 0.5
        py = h * pivot_y_frac

        painter.translate(px, py + h * dy_frac)
        if abs(angle) > 1e-3:
            painter.rotate(angle)
        painter.scale(sx, sy)
        painter.translate(-px, -py)

        painter.drawPixmap(QRectF(0.0, 0.0, w, h), pix, QRectF(0.0, 0.0, pix.width(), pix.height()))

        if self._state == PetState.ACTION and self._action_pose == "sleep_blanket":
            self._draw_sleep_zzz(painter, w, h)

    def _draw_sleep_zzz(self, painter: QPainter, w: float, h: float) -> None:
        painter.resetTransform()
        font = QFont("Comic Sans MS", max(10, int(w * 0.072)), QFont.Weight.Black)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        for idx, ch in enumerate(("Z", "z", "z")):
            cycle = (self._phase * 0.55 + idx * 0.33) % 1.0
            alpha = int(255 * math.sin(cycle * math.pi))
            if alpha <= 5:
                continue
            zx = w * (0.64 + 0.14 * cycle + 0.03 * math.sin(cycle * math.tau))
            zy = h * (0.30 - 0.18 * cycle)
            scale = 0.78 + 0.35 * cycle
            f = QFont(font)
            f.setPointSizeF(max(8.0, w * 0.058 * scale))
            path = QPainterPath()
            path.addText(zx, zy, f, ch)
            painter.strokePath(path, QPen(QColor(255, 255, 255, alpha), max(2.2, w * 0.014)))
            painter.fillPath(path, QColor(78, 152, 240, alpha))

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.geometry_changed.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.geometry_changed.emit()

    def _fire_single_click_reaction(self) -> None:
        if self._state in _AGENT_LOCKED_STATES or self._state == PetState.DRAG:
            return
        if time.monotonic() >= self._sleep_locked_until:
            self.trigger_random_action(CLICK_REACTIONS)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._dragging = False
            self._press_global = event.globalPosition().toPoint()
            self._last_drag_global = self._press_global
            self._press_win_pos = self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._pressed and (event.buttons() & Qt.MouseButton.LeftButton):
            cur = event.globalPosition().toPoint()
            delta = cur - self._press_global
            if not self._dragging and delta.manhattanLength() >= 4:
                self._click_timer.stop()
                self._dragging = True
                if not self._locked_pair_mode:
                    if self._state != PetState.DRAG:
                        self._pre_drag_state = self._state
                    if self._state != PetState.HOLDING_BOARD:
                        self._state = PetState.DRAG
                    self.update()
            if self._dragging:
                if self._locked_pair_mode:
                    step = cur - self._last_drag_global
                    self._last_drag_global = cur
                    if not step.isNull():
                        self.locked_drag_delta.emit(step)
                else:
                    target = self._press_win_pos + delta
                    if self._exclusion_rect is not None:
                        target = resolve_outside_exclusion(
                            target, self._pet_size, self._exclusion_rect, self.current_screen_geo()
                        )
                    self.move(target)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._pressed:
            was_dragging = self._dragging
            self._pressed = False
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if was_dragging:
                if self._locked_pair_mode:
                    event.accept()
                    return
                self._clamp_to_screen()
                prev = self._pre_drag_state
                self._pre_drag_state = None
                if prev in _AGENT_LOCKED_STATES:
                    self._state = prev
                    self.update()
                elif time.monotonic() < self._sleep_locked_until:
                    self._state = PetState.ACTION
                    self._action_pose = "sleep_blanket"
                    self._state_until = self._sleep_locked_until
                else:
                    self._enter_idle()
            else:
                self._click_timer.start()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self._pressed = False
            self._dragging = False
            self._sleep_locked_until = 0.0
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        self._build_menu().exec(event.globalPos())
        event.accept()


def main() -> int:
    from agent_controller import AgentController
    from agent_models import AgentConfig

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    cfg = AgentConfig.load()
    pet = WhalePetWindow(
        initial_size=cfg.pet_size,
        enable_tray=True,
        allow_walk=cfg.allow_walk,
        always_on_top=cfg.always_on_top,
    )
    controller = AgentController(pet, config=cfg)
    app.aboutToQuit.connect(controller.shutdown)
    pet.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
