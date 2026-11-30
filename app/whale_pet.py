"""Lightweight standalone PySide6 desktop pet: 小鲸女仆."""

from __future__ import annotations

import math
import random
import sys
import time
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer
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


class WhalePetWindow(QWidget):
    """Frameless transparent desktop pet with instant drag and autonomous idle/walk actions."""

    def __init__(self, initial_size: int = 240, enable_tray: bool = True) -> None:
        super().__init__()
        self._pet_size = initial_size
        self._allow_walk = True
        self._always_on_top = True

        self._sprites, self._walk_left_frames, self._walk_right_frames = self._load_sprites()
        self._state = PetState.IDLE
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
        self._press_win_pos = QPoint()

        self._setup_window()
        self._setup_tray() if enable_tray else None
        self.reset_to_corner()

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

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
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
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
        self._tray.setToolTip("小鲸女仆桌宠")
        self._tray.setContextMenu(self._build_menu())
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.reset_to_corner()
            self.trigger_random_action()

    def _build_menu(self) -> QMenu:
        menu = QMenu(self)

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

    def _current_screen_geo(self):
        screen = self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry()

    def reset_to_corner(self) -> None:
        geo = self._current_screen_geo()
        x = geo.right() - self.width() - 36
        y = geo.bottom() - self.height() - 12
        self.move(x, y)

    def _clamp_to_screen(self) -> None:
        geo = self._current_screen_geo()
        min_x = geo.left() - int(self.width() * 0.25)
        max_x = geo.right() - int(self.width() * 0.75)
        min_y = geo.top() - int(self.height() * 0.15)
        max_y = geo.bottom() - int(self.height() * 0.85)
        nx = max(min_x, min(self.x(), max_x))
        ny = max(min_y, min(self.y(), max_y))
        if nx != self.x() or ny != self.y():
            self.move(nx, ny)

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
        self.update()

    def _enter_idle(self) -> None:
        now = time.monotonic()
        self._state = PetState.IDLE
        self._state_until = now + OTHER_DURATION
        self._next_blink_at = now + random.uniform(1.6, 3.2)
        self._blink_until = 0.0

    def start_sleep(self) -> None:
        now = time.monotonic()
        self._state = PetState.ACTION
        self._action_pose = "sleep_blanket"
        self._state_until = now + SLEEP_DURATION
        self._sleep_locked_until = self._state_until
        self.update()

    def trigger_random_action(self, poses: tuple[str, ...] | None = None) -> None:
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
        geo = self._current_screen_geo()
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
            geo = self._current_screen_geo()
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
                self.move(new_x, self.y())

        if self._state != PetState.DRAG and now >= self._state_until:
            self._schedule_next_behavior()

        self.update()

    def _current_pixmap_and_motion(self) -> tuple[QPixmap, float, float, float, float, float]:
        """Return (pixmap, sx, sy, dy_frac, angle_deg, pivot_y_frac)."""
        t = self._phase
        now = time.monotonic()

        if self._state == PetState.DRAG:
            angle = 7.0 * math.sin(t * 7.2)
            return self._sprites["raised_dizzy"], 1.0, 1.0, 0.0, angle, 0.23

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
            # study_blank
            s = 0.5 - 0.5 * math.cos(t * 3.0)
            return self._sprites[pose], 1.0 + 0.008 * s, 1.0 - 0.014 * s, 0.0, 1.2 * math.sin(t * 2.0), 0.95

        # IDLE (clear blank stare + goofy periodic blink)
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

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._dragging = False
            self._press_global = event.globalPosition().toPoint()
            self._press_win_pos = self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._pressed and (event.buttons() & Qt.MouseButton.LeftButton):
            delta = event.globalPosition().toPoint() - self._press_global
            if not self._dragging and delta.manhattanLength() >= 4:
                self._dragging = True
                self._state = PetState.DRAG
                self.update()
            if self._dragging:
                self.move(self._press_win_pos + delta)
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
                self._clamp_to_screen()
                if time.monotonic() < self._sleep_locked_until:
                    self._state = PetState.ACTION
                    self._action_pose = "sleep_blanket"
                    self._state_until = self._sleep_locked_until
                else:
                    self._enter_idle()
            else:
                if time.monotonic() >= self._sleep_locked_until:
                    self.trigger_random_action(CLICK_REACTIONS)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        self._build_menu().exec(event.globalPos())
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    pet = WhalePetWindow()
    pet.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
