"""Smoked dark frosted-glass Pi terminal window (Win11 Acrylic + minimal sidebar + glass micro-pointer)."""

from __future__ import annotations

import ctypes
import math
import os
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizeGrip,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from agent_models import PermissionMode
from session_store import PiSessionEntry, delete_pi_session, scan_pi_sessions
from ui_theme import (
    ACCENT_BLUE,
    DANGER_RED,
    GLASS_BORDER_RGBA,
    GLASS_HAIRLINE_RGBA,
    GLASS_MAIN_RGBA,
    GLASS_POINTER_RGBA,
    GLASS_SIDEBAR_RGBA,
    GLASS_WINDOW_QSS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)


def apply_win11_frosted_glass(widget: QWidget, rounded: bool = True) -> None:
    """Enable native Windows 11 DWM rounded corners + Acrylic blur-behind safely."""
    if os.name != "nt":
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33; DWMWCP_ROUND = 2, DWMWCP_DONOTROUND = 1
        pref = ctypes.c_int(2 if rounded else 1)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))

        # Apply real Win11 Acrylic blur behind via SetWindowCompositionAttribute
        class ACCENT_POLICY(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int),
            ]

        class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
            _fields_ = [
                ("Attribute", ctypes.c_int),
                ("Data", ctypes.c_void_p),
                ("SizeOfData", ctypes.c_size_t),
            ]

        # ACCENT_ENABLE_ACRYLICBLURBEHIND = 4, ABGR low-alpha obsidian tint (real glass blur!)
        accent = ACCENT_POLICY(4, 2, 0x8A1A130E, 0)
        data = WINDOWCOMPOSITIONATTRIBDATA(19, ctypes.cast(ctypes.byref(accent), ctypes.c_void_p), ctypes.sizeof(accent))
        ctypes.windll.user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data))
    except Exception:
        pass


class WindowCaptionButton(QPushButton):
    """Refined Windows 11 style vector caption button (minimize, maximize/restore, close)."""

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind  # "min" | "max" | "close"
        self._maximized = False
        self._hovered = False
        self.setFixedSize(44, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        tips = {"min": "最小化（终端保持后台运行）", "max": "最大化 / 还原", "close": "关闭终端"}
        self.setToolTip(tips.get(kind, ""))

    def set_maximized_icon(self, maximized: bool) -> None:
        self._maximized = maximized
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())

        if self._hovered:
            bg = QColor(DANGER_RED) if self._kind == "close" else QColor(255, 255, 255, 22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 6.0, 6.0)

        fg = QColor("#FFFFFF") if (self._hovered and self._kind == "close") else QColor("#D8E0F0")
        pen = QPen(fg, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        cx, cy = w * 0.5, h * 0.5
        if self._kind == "min":
            painter.drawLine(QPointF(cx - 5.2, cy), QPointF(cx + 5.2, cy))
        elif self._kind == "max":
            if self._maximized:
                painter.drawRoundedRect(QRectF(cx - 5.0, cy - 3.0, 8.0, 8.0), 1.3, 1.3)
                path = QPainterPath()
                path.moveTo(cx - 2.8, cy - 3.0)
                path.lineTo(cx - 2.8, cy - 5.0)
                path.lineTo(cx + 5.0, cy - 5.0)
                path.lineTo(cx + 5.0, cy + 2.6)
                path.lineTo(cx + 2.8, cy + 2.6)
                painter.drawPath(path)
            else:
                painter.drawRoundedRect(QRectF(cx - 5.0, cy - 5.0, 10.0, 10.0), 1.5, 1.5)
        else:
            d = 4.6
            painter.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
            painter.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))


class _GlassSessionItemDelegate(QStyledItemDelegate):
    """Minimalist two-line session card with left ice-blue indicator bar and zero emoji noise."""

    def sizeHint(self, _option, _index) -> QSize:
        return QSize(196, 52)

    def paint(self, painter: QPainter, option, index) -> None:
        entry = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, PiSessionEntry):
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(option.rect).adjusted(4.0, 2.0, -4.0, -2.0)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if selected:
            painter.setBrush(QColor(96, 165, 250, 34))
            painter.setPen(QPen(QColor(96, 165, 250, 68), 1.0))
            painter.drawRoundedRect(rect, 8.0, 8.0)
            # Crisp 2.5px luminous vertical accent indicator on the left
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ACCENT_BLUE))
            painter.drawRoundedRect(QRectF(rect.left() + 2.0, rect.top() + 9.0, 2.6, rect.height() - 18.0), 1.3, 1.3)
        elif hovered:
            painter.setBrush(QColor(255, 255, 255, 14))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 8.0, 8.0)

        avail_w = max(40, int(rect.width() - 22))
        x_text = rect.left() + 12.0

        title_font = option.font
        title_font.setPointSizeF(9.3)
        title_font.setBold(selected)
        painter.setFont(title_font)
        painter.setPen(QColor("#FFFFFF" if selected else TEXT_PRIMARY))
        elided_title = QFontMetrics(title_font).elidedText(entry.title, Qt.TextElideMode.ElideRight, avail_w)
        painter.drawText(
            QRectF(x_text, rect.top() + 6.0, avail_w, 19.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided_title,
        )

        sub_font = option.font
        sub_font.setPointSizeF(8.0)
        sub_font.setBold(False)
        painter.setFont(sub_font)
        painter.setPen(QColor("#A3B4D0" if selected else TEXT_MUTED))
        sub_text = QFontMetrics(sub_font).elidedText(
            f"{entry.folder_name}  ·  {entry.relative_time}",
            Qt.TextElideMode.ElideRight,
            avail_w,
        )
        painter.drawText(
            QRectF(x_text, rect.top() + 26.0, avail_w, 16.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            sub_text,
        )
        painter.restore()


class SessionSidebarWidget(QWidget):
    """Borderless layered frosted sidebar: new session, search, session list, and docked bottom settings."""

    session_selected = Signal(object)  # PiSessionEntry
    new_session_requested = Signal()
    cwd_change_requested = Signal(str)
    permission_changed = Signal(object)  # PermissionMode

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cwd = str(Path.home())
        self._scope_all = True
        self._active_session_path = ""
        self._entries: list[PiSessionEntry] = []
        self._syncing = False

        self.setMinimumWidth(205)
        self.setMaximumWidth(300)
        self.setStyleSheet("background: transparent;")
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # Top action: New Session + subtle refresh
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(5)

        self._btn_new = QPushButton("＋  新建会话", self)
        self._btn_new.setObjectName("NewSessionBtn")
        self._btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_new.clicked.connect(self.new_session_requested.emit)
        top.addWidget(self._btn_new, 1)

        self._btn_refresh = QPushButton("↻", self)
        self._btn_refresh.setFixedSize(30, 30)
        self._btn_refresh.setToolTip("刷新会话列表")
        self._btn_refresh.setProperty("class", "GhostBtn")
        self._btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh.clicked.connect(self.refresh_sessions)
        top.addWidget(self._btn_refresh)
        lay.addLayout(top)

        # Minimal borderless search input
        self._search = QLineEdit(self)
        self._search.setObjectName("SessionSearch")
        self._search.setPlaceholderText("搜索历史会话…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._render_list)
        lay.addWidget(self._search)

        # Quiet segmented scope tabs
        scope_row = QHBoxLayout()
        scope_row.setContentsMargins(2, 0, 2, 0)
        scope_row.setSpacing(4)

        self._btn_all = QPushButton("全部", self)
        self._btn_cwd = QPushButton("当前目录", self)
        for btn in (self._btn_all, self._btn_cwd):
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            scope_row.addWidget(btn)
        scope_row.addStretch(1)

        self._count_lbl = QLabel("0", self)
        self._count_lbl.setStyleSheet(f"font-size: 10.5px; color: {TEXT_MUTED};")
        scope_row.addWidget(self._count_lbl)

        self._btn_all.clicked.connect(lambda: self._set_scope(True))
        self._btn_cwd.clicked.connect(lambda: self._set_scope(False))
        self._refresh_scope_tabs()
        lay.addLayout(scope_row)

        # Session list
        self._list = QListWidget(self)
        self._list.setStyleSheet("QListWidget { background: transparent; border: none; outline: none; }")
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setMouseTracking(True)
        self._list.setItemDelegate(_GlassSessionItemDelegate(self._list))
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._on_context_menu)
        self._list.itemClicked.connect(self._on_item_clicked)
        lay.addWidget(self._list, 1)

        # Hairline divider above docked footer settings
        sep = QFrame(self)
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: rgba(255, 255, 255, 0.08);")
        lay.addWidget(sep)

        # Docked footer: Workspace directory + Permission tier (Claude / Arc style)
        foot = QVBoxLayout()
        foot.setContentsMargins(2, 4, 2, 0)
        foot.setSpacing(6)

        cwd_row = QHBoxLayout()
        cwd_row.setContentsMargins(0, 0, 0, 0)
        cwd_row.setSpacing(6)
        lbl_cwd = QLabel("目录", self)
        lbl_cwd.setFixedWidth(30)
        lbl_cwd.setStyleSheet(f"font-size: 11px; color: {TEXT_MUTED};")
        cwd_row.addWidget(lbl_cwd)

        self._btn_dir = QPushButton("选择目录", self)
        self._btn_dir.setProperty("class", "DockSettingBtn")
        self._btn_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_dir.clicked.connect(self._pick_cwd)
        cwd_row.addWidget(self._btn_dir, 1)
        foot.addLayout(cwd_row)

        perm_row = QHBoxLayout()
        perm_row.setContentsMargins(0, 0, 0, 0)
        perm_row.setSpacing(6)
        lbl_perm = QLabel("权限", self)
        lbl_perm.setFixedWidth(30)
        lbl_perm.setStyleSheet(f"font-size: 11px; color: {TEXT_MUTED};")
        perm_row.addWidget(lbl_perm)

        self._combo_perm = QComboBox(self)
        self._combo_perm.setObjectName("DockPermCombo")
        for mode in PermissionMode:
            self._combo_perm.addItem(mode.label, mode.value)
            idx = self._combo_perm.count() - 1
            self._combo_perm.setItemData(idx, mode.description, Qt.ItemDataRole.ToolTipRole)
        self._combo_perm.currentIndexChanged.connect(self._on_perm_changed)
        perm_row.addWidget(self._combo_perm, 1)
        foot.addLayout(perm_row)

        lay.addLayout(foot)

    def _refresh_scope_tabs(self) -> None:
        for btn, active in ((self._btn_all, self._scope_all), (self._btn_cwd, not self._scope_all)):
            btn.setChecked(active)
            if active:
                btn.setStyleSheet(
                    "QPushButton { background: rgba(255, 255, 255, 0.09); color: #EEF2FA; "
                    "border: none; border-radius: 6px; padding: 3px 9px; font-size: 11px; font-weight: 600; }"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: transparent; color: {TEXT_MUTED}; "
                    f"border: none; border-radius: 6px; padding: 3px 9px; font-size: 11px; }}"
                    f"QPushButton:hover {{ color: {TEXT_SECONDARY}; background: rgba(255, 255, 255, 0.04); }}"
                )

    def _set_scope(self, show_all: bool) -> None:
        self._scope_all = show_all
        self._refresh_scope_tabs()
        self.refresh_sessions()

    def set_cwd(self, cwd: str) -> None:
        self._cwd = cwd
        p = Path(cwd)
        short = p.name or str(p)
        if len(short) > 16:
            short = short[:15] + "…"
        self._btn_dir.setText(short)
        self._btn_dir.setToolTip(f"当前工作目录：{cwd}\n点击切换目录并重启终端")
        if not self._scope_all:
            self.refresh_sessions()

    def set_permission_mode(self, mode: PermissionMode) -> None:
        self._syncing = True
        try:
            for idx in range(self._combo_perm.count()):
                if self._combo_perm.itemData(idx) == mode.value:
                    self._combo_perm.setCurrentIndex(idx)
                    self._combo_perm.setToolTip(f"权限模式：{mode.label}\n{mode.description}")
                    return
        finally:
            self._syncing = False

    def set_active_session(self, session_path: str) -> None:
        self._active_session_path = session_path
        self._highlight_active()

    def refresh_sessions(self) -> None:
        cwd_filter = "" if self._scope_all else self._cwd
        self._entries = scan_pi_sessions(cwd_filter=cwd_filter, limit=80)
        self._render_list()

    def _render_list(self) -> None:
        query = self._search.text().strip().lower()
        self._list.clear()
        shown = 0
        for entry in self._entries:
            if query and query not in entry.title.lower() and query not in entry.folder_name.lower():
                continue
            item = QListWidgetItem(entry.title)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(f"{entry.title}\n目录：{entry.cwd or '未知'}\n时间：{entry.relative_time}")
            item.setSizeHint(QSize(196, 52))
            self._list.addItem(item)
            shown += 1
        self._count_lbl.setText(f"{shown}")
        self._highlight_active()

    def _highlight_active(self) -> None:
        if not self._active_session_path:
            self._list.clearSelection()
            return
        for row in range(self._list.count()):
            item = self._list.item(row)
            entry = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(entry, PiSessionEntry) and entry.path == self._active_session_path:
                self._list.setCurrentRow(row)
                return

    def _pick_cwd(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择 Pi 终端工作目录", self._cwd)
        if folder:
            self.cwd_change_requested.emit(folder)

    def _on_perm_changed(self, idx: int) -> None:
        if self._syncing or idx < 0:
            return
        val = self._combo_perm.itemData(idx)
        mode = PermissionMode.from_value(str(val))
        self._combo_perm.setToolTip(f"权限模式：{mode.label}\n{mode.description}")
        self.permission_changed.emit(mode)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(entry, PiSessionEntry):
            self._active_session_path = entry.path
            self.session_selected.emit(entry)

    def _on_context_menu(self, pos: QPoint) -> None:
        item = self._list.itemAt(pos)
        if item is None:
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(entry, PiSessionEntry):
            return
        menu = QMenu(self)
        act_open = menu.addAction("打开此会话")
        act_open.triggered.connect(lambda: self.session_selected.emit(entry))
        if entry.cwd and Path(entry.cwd).is_dir():
            act_dir = menu.addAction("在资源管理器中打开目录")
            act_dir.triggered.connect(lambda: os.startfile(entry.cwd) if os.name == "nt" else None)
        menu.addSeparator()
        act_del = menu.addAction("删除此会话记录")
        act_del.triggered.connect(lambda: self._delete_entry(entry))
        menu.exec(self._list.mapToGlobal(pos))

    def _delete_entry(self, entry: PiSessionEntry) -> None:
        if delete_pi_session(entry.path):
            if self._active_session_path == entry.path:
                self._active_session_path = ""
            self.refresh_sessions()


class ThoughtTailOverlay(QWidget):
    """Subtle smoked dark-glass speech micro-pointer with 1px frosted hairline pointing to the locked pet."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._head_global = QPoint(0, 0)
        self._win_rect = QRect(0, 0, 100, 100)

    def start_tail(self, head_global: QPoint, win_rect: QRect) -> None:
        self.update_endpoints(head_global, win_rect)
        self.show()
        self.raise_()

    def stop_tail(self) -> None:
        self.hide()

    def _compute_geometry(self) -> tuple[QPointF, QPointF, QPointF, QPointF, QPointF]:
        wr = self._win_rect
        right_edge = float(wr.left() + wr.width() - 1.0)
        top_edge = float(wr.top() + 1.0)
        bot_edge = float(wr.top() + wr.height() - 1.0)

        hx = float(self._head_global.x())
        hy = float(self._head_global.y())

        # Refined compact pointer emerging cleanly from the lower-right edge toward the locked pet
        y_mid = max(top_edge + 54.0, min(bot_edge - 52.0, hy - 14.0))
        root_a = QPointF(right_edge, y_mid - 11.0)
        root_b = QPointF(right_edge, y_mid + 11.0)
        cover_a = QPointF(right_edge - 2.5, y_mid - 10.0)
        cover_b = QPointF(right_edge - 2.5, y_mid + 10.0)

        # Keep pointer sleek and understated (~38-54px length)
        dx = max(28.0, min(58.0, (hx - 22.0) - right_edge))
        dy = max(-14.0, min(26.0, (hy + 2.0) - y_mid))
        tip = QPointF(right_edge + dx, y_mid + dy)
        return root_a, root_b, cover_a, cover_b, tip

    def update_endpoints(self, head_global: QPoint, win_rect: QRect) -> None:
        self._head_global = head_global
        self._win_rect = QRect(win_rect)
        ra, rb, ca, cb, tp = self._compute_geometry()
        xs = [ra.x(), rb.x(), ca.x(), cb.x(), tp.x()]
        ys = [ra.y(), rb.y(), ca.y(), cb.y(), tp.y()]
        pad = 14
        left = int(math.floor(min(xs))) - pad
        top = int(math.floor(min(ys))) - pad
        right = int(math.ceil(max(xs))) + pad
        bottom = int(math.ceil(max(ys))) + pad
        self.setGeometry(QRect(left, top, max(32, right - left), max(32, bottom - top)))
        self.update()

    def paintEvent(self, _event) -> None:
        if self._win_rect.contains(self._head_global):
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        root_a, root_b, cover_a, cover_b, tip = self._compute_geometry()
        ox, oy = float(self.x()), float(self.y())
        ra = QPointF(root_a.x() - ox, root_a.y() - oy)
        rb = QPointF(root_b.x() - ox, root_b.y() - oy)
        ca = QPointF(cover_a.x() - ox, cover_a.y() - oy)
        cb = QPointF(cover_b.x() - ox, cover_b.y() - oy)
        tp = QPointF(tip.x() - ox, tip.y() - oy)

        ctrl_a = QPointF(ra.x() + (tp.x() - ra.x()) * 0.50, ra.y() + (tp.y() - ra.y()) * 0.22)
        ctrl_b = QPointF(rb.x() + (tp.x() - rb.x()) * 0.36, rb.y() + (tp.y() - rb.y()) * 0.68)

        # Smoked frosted dark glass fill
        fill_path = QPainterPath()
        fill_path.moveTo(ca)
        fill_path.lineTo(ra)
        fill_path.quadTo(ctrl_a, tp)
        fill_path.quadTo(ctrl_b, rb)
        fill_path.lineTo(cb)
        fill_path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(*GLASS_POINTER_RGBA))
        painter.drawPath(fill_path)

        # Ultra-fine 1px frosted silver-white specular edge
        stroke_path = QPainterPath()
        stroke_path.moveTo(ra)
        stroke_path.quadTo(ctrl_a, tp)
        stroke_path.quadTo(ctrl_b, rb)
        pen = QPen(QColor(255, 255, 255, 58), 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(stroke_path)


class ThoughtBubbleWindow(QWidget):
    """Minimal smoked dark frosted-glass Pi terminal with docked sidebar and rigid pet pairing."""

    minimized = Signal()
    closed = Signal()
    maximized_changed = Signal(bool)
    new_session_requested = Signal()
    session_selected = Signal(object)    # PiSessionEntry
    cwd_change_requested = Signal(str)
    permission_changed = Signal(object)  # PermissionMode
    drag_delta_requested = Signal(QPoint)
    geometry_changed = Signal()

    def __init__(
        self,
        enable_terminal: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Whale · Pi")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(GLASS_WINDOW_QSS)
        self.setMinimumSize(780, 490)

        self._drag_last_global: QPoint | None = None
        self._cwd = str(Path.home())
        self._enable_terminal = enable_terminal
        self._is_maximized = False
        self._normal_geo: QRect | None = None
        self._acrylic_applied = False
        self.terminal = None

        self._build_ui()

        self._sidebar_timer = QTimer(self)
        self._sidebar_timer.setInterval(6000)
        self._sidebar_timer.timeout.connect(self._auto_refresh_sidebar)

    @property
    def is_maximized_custom(self) -> bool:
        return self._is_maximized

    @property
    def is_terminal_running(self) -> bool:
        return self.terminal is not None and self.terminal.is_running

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)

        # Ultra-minimal 38px title bar (Claude / Arc chrome)
        self._title_bar = QWidget(self)
        self._title_bar.setFixedHeight(38)
        self._title_bar.setStyleSheet("background: transparent;")
        hdr = QHBoxLayout(self._title_bar)
        hdr.setContentsMargins(10, 4, 6, 4)
        hdr.setSpacing(6)

        self._btn_sidebar = QPushButton("☰", self._title_bar)
        self._btn_sidebar.setFixedSize(28, 28)
        self._btn_sidebar.setToolTip("展开 / 收起侧边栏")
        self._btn_sidebar.setProperty("class", "GhostBtn")
        self._btn_sidebar.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sidebar.clicked.connect(self._toggle_sidebar)
        hdr.addWidget(self._btn_sidebar)

        self._brand_lbl = QLabel("Whale · Pi", self._title_bar)
        self._brand_lbl.setStyleSheet(f"font-size: 12.5px; font-weight: 600; color: {TEXT_PRIMARY}; letter-spacing: 0.4px;")
        hdr.addWidget(self._brand_lbl)

        self._dot_lbl = QLabel("·", self._title_bar)
        self._dot_lbl.setStyleSheet(f"font-size: 12px; color: {TEXT_MUTED};")
        hdr.addWidget(self._dot_lbl)

        self._crumb_lbl = QLabel("", self._title_bar)
        self._crumb_lbl.setStyleSheet(f"font-size: 12px; color: {TEXT_SECONDARY};")
        hdr.addWidget(self._crumb_lbl)

        hdr.addStretch(1)

        cap_row = QHBoxLayout()
        cap_row.setContentsMargins(0, 0, 0, 0)
        cap_row.setSpacing(2)

        self._btn_min = WindowCaptionButton("min", self._title_bar)
        self._btn_min.clicked.connect(self.minimize_window)
        cap_row.addWidget(self._btn_min)

        self._btn_max = WindowCaptionButton("max", self._title_bar)
        self._btn_max.clicked.connect(self.toggle_maximize)
        cap_row.addWidget(self._btn_max)

        self._btn_close = WindowCaptionButton("close", self._title_bar)
        self._btn_close.clicked.connect(self.close_window)
        cap_row.addWidget(self._btn_close)
        hdr.addLayout(cap_row)

        root.addWidget(self._title_bar)

        # Hairline divider under title bar
        top_sep = QFrame(self)
        top_sep.setFixedHeight(1)
        top_sep.setStyleSheet("background: rgba(255, 255, 255, 0.07);")
        root.addWidget(top_sep)

        # Main horizontal split: Left Session Sidebar | Right Pure Frosted Pi Terminal
        self._splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self._splitter.setHandleWidth(1)
        self._splitter.setStyleSheet("QSplitter::handle { background: rgba(255, 255, 255, 0.07); }")

        self.sidebar = SessionSidebarWidget(self._splitter)
        self.sidebar.session_selected.connect(self.session_selected.emit)
        self.sidebar.new_session_requested.connect(self.new_session_requested.emit)
        self.sidebar.cwd_change_requested.connect(self.cwd_change_requested.emit)
        self.sidebar.permission_changed.connect(self.permission_changed.emit)
        self._splitter.addWidget(self.sidebar)

        # Right pure terminal host + tiny bottom-right resize grip overlay
        self._right_host = QWidget(self._splitter)
        self._right_host.setStyleSheet("background: transparent;")
        rlay = QVBoxLayout(self._right_host)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(0)

        if self._enable_terminal:
            from terminal_widget import EmbeddedTerminalWidget

            self.terminal = EmbeddedTerminalWidget(parent=self._right_host)
            rlay.addWidget(self.terminal, 1)
        else:
            placeholder = QLabel("Pi Frosted Glass Terminal (offscreen)", self._right_host)
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 13px; background: transparent;")
            rlay.addWidget(placeholder, 1)

        grip_bar = QHBoxLayout()
        grip_bar.setContentsMargins(0, 0, 2, 2)
        grip_bar.addStretch(1)
        self._grip = QSizeGrip(self._right_host)
        self._grip.setFixedSize(14, 14)
        self._grip.setStyleSheet("background: transparent;")
        grip_bar.addWidget(self._grip)
        rlay.addLayout(grip_bar)

        self._splitter.addWidget(self._right_host)
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([232, 748])
        self._splitter.splitterMoved.connect(lambda *_: self.update())
        root.addWidget(self._splitter, 1)

    def _toggle_sidebar(self) -> None:
        self.sidebar.setVisible(not self.sidebar.isVisible())
        self.update()

    def _auto_refresh_sidebar(self) -> None:
        if self.isVisible() and self.sidebar.isVisible():
            self.sidebar.refresh_sessions()

    def set_cwd(self, cwd: str) -> None:
        self._cwd = cwd
        p = Path(cwd)
        short = p.name or str(p)
        self._crumb_lbl.setText(short)
        self._crumb_lbl.setToolTip(cwd)
        self.sidebar.set_cwd(cwd)

    def set_permission_mode(self, mode: PermissionMode) -> None:
        self.sidebar.set_permission_mode(mode)

    def start_terminal_session(
        self,
        cwd: str,
        permission_mode: PermissionMode,
        session_file: str = "",
        provider: str = "",
        model_id: str = "",
    ) -> None:
        self.set_cwd(cwd)
        self.set_permission_mode(permission_mode)
        self.sidebar.set_active_session(session_file)
        self.sidebar.refresh_sessions()
        if self.terminal is not None:
            self.terminal.start_pi(
                cwd=cwd,
                permission_mode=permission_mode,
                session_file=session_file,
                provider=provider,
                model_id=model_id,
            )

    def stop_terminal(self) -> None:
        self._sidebar_timer.stop()
        if self.terminal is not None:
            self.terminal.stop()

    def open_with_rect(self, target_rect: QRect) -> None:
        if not self._is_maximized:
            self._normal_geo = QRect(target_rect)
            self.setGeometry(self._normal_geo)
        self.sidebar.refresh_sessions()
        self._sidebar_timer.start()
        self.show()
        if not self._acrylic_applied:
            apply_win11_frosted_glass(self, rounded=not self._is_maximized)
            self._acrylic_applied = True
        self.raise_()
        self.activateWindow()
        if self.terminal is not None:
            self.terminal.focus_terminal()
        self.geometry_changed.emit()

    def minimize_window(self) -> None:
        self._sidebar_timer.stop()
        self.hide()
        self.minimized.emit()

    def toggle_maximize(self) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        if not self._is_maximized:
            self._normal_geo = self.geometry()
            self._is_maximized = True
            self._grip.setVisible(False)
            self.setGeometry(geo)
            apply_win11_frosted_glass(self, rounded=False)
        else:
            self._is_maximized = False
            self._grip.setVisible(True)
            if self._normal_geo is not None:
                self.setGeometry(self._normal_geo)
            apply_win11_frosted_glass(self, rounded=True)
        self._btn_max.set_maximized_icon(self._is_maximized)
        self.update()
        self.maximized_changed.emit(self._is_maximized)
        self.geometry_changed.emit()
        if self.terminal is not None:
            self.terminal.focus_terminal()

    def close_window(self) -> None:
        self.stop_terminal()
        if self._is_maximized:
            self._is_maximized = False
            self._grip.setVisible(True)
            self._btn_max.set_maximized_icon(False)
        self.hide()
        self.closed.emit()

    def collapse_window(self) -> None:
        self.close_window()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        radius = 0.0 if self._is_maximized else 10.0

        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.0, 0.0, w, h), radius, radius)
        painter.setClipPath(clip)

        # Base smoked frosted glass surface (right terminal layer)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(*GLASS_MAIN_RGBA))
        painter.drawRect(QRectF(0.0, 0.0, w, h))

        # Slightly deeper frosted layer for the left sidebar (separation by tone, not boxes!)
        if self.sidebar.isVisible():
            sb_w = float(self.sidebar.width())
            painter.setBrush(QColor(*GLASS_SIDEBAR_RGBA))
            painter.drawRect(QRectF(0.0, 38.0, sb_w + 1.0, h - 38.0))

        # Subtle top glass sheen gradient across title bar
        sheen = QLinearGradient(0.0, 0.0, 0.0, 42.0)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 14))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(sheen)
        painter.drawRect(QRectF(0.0, 0.0, w, 42.0))

        # Crisp 1px frosted silver-white specular perimeter hairline
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(*GLASS_BORDER_RGBA), 1.0))
        if radius > 0:
            painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), radius, radius)
        else:
            painter.drawRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.ActivationChange and self.isActiveWindow():
            self.geometry_changed.emit()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        if not self._is_maximized:
            self._normal_geo = self.geometry()
        self.geometry_changed.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._is_maximized:
            self._normal_geo = self.geometry()
        self.geometry_changed.emit()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 38:
            self.toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if (
            not self._is_maximized
            and event.button() == Qt.MouseButton.LeftButton
            and event.position().y() <= 38
        ):
            self._drag_last_global = event.globalPosition().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_last_global is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            cur = event.globalPosition().toPoint()
            delta = cur - self._drag_last_global
            self._drag_last_global = cur
            if not delta.isNull():
                self.drag_delta_requested.emit(delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_last_global is not None:
            self._drag_last_global = None
            event.accept()
            return
        super().mouseReleaseEvent(event)
