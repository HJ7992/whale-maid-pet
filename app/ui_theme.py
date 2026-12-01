"""Smoked dark frosted-glass (Windows 11 / macOS) theme palette and ultra-minimal QSS."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont

# Obsidian frosted-glass design tokens
GLASS_MAIN_RGBA = (15, 19, 30, 206)        # Right terminal surface (smoked dark glass)
GLASS_SIDEBAR_RGBA = (10, 13, 22, 224)     # Left sidebar surface (slightly deeper layer)
GLASS_POINTER_RGBA = (15, 19, 30, 214)     # Speech pointer matching main glass
GLASS_BORDER_RGBA = (255, 255, 255, 36)    # 1px frosted silver-white specular border
GLASS_HAIRLINE_RGBA = (255, 255, 255, 18)  # Subtle internal divider hairline

TEXT_PRIMARY = "#EEF2FA"
TEXT_SECONDARY = "#9AA7C0"
TEXT_MUTED = "#687692"

ACCENT_BLUE = "#60A5FA"
ACCENT_BLUE_GLOW = "rgba(96, 165, 250, 0.16)"
DANGER_RED = "#E81123"

# Legacy aliases preserved for compatibility with any helper imports
CREAM_BG = "#111622"
CREAM_CARD = "#161C2C"
CREAM_INPUT = "#1A2234"
WHALE_BLUE = ACCENT_BLUE
WHALE_BLUE_DARK = "#3B82F6"
WHALE_BLUE_SOFT = "rgba(96, 165, 250, 0.18)"
WHALE_INK = TEXT_PRIMARY
MUTED_INK = TEXT_SECONDARY
MAID_RED = DANGER_RED
MAID_RED_HOVER = "#C81E2E"
STAR_GOLD = "#FBBF24"
STAR_GOLD_SOFT = "rgba(251, 191, 36, 0.14)"
BORDER_SOFT = "rgba(255, 255, 255, 0.10)"
BORDER_COMIC = "rgba(255, 255, 255, 0.16)"

FONT_FAMILY = "Microsoft YaHei UI, Segoe UI Variable, Segoe UI, sans-serif"
MONO_FAMILY = "Cascadia Code, Cascadia Mono, Consolas, monospace"


def comic_font(size_pt: int = 10, bold: bool = False) -> QFont:
    font = QFont("Microsoft YaHei UI", size_pt)
    font.setBold(bold)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def qcolor(hex_str: str, alpha: int = 255) -> QColor:
    c = QColor(hex_str)
    c.setAlpha(alpha)
    return c


GLASS_WINDOW_QSS = f"""
QWidget {{
    font-family: {FONT_FAMILY};
    color: {TEXT_PRIMARY};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 5px;
    margin: 4px 1px 4px 1px;
}}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 0.14);
    border-radius: 2.5px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(96, 165, 250, 0.48);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
}}
QToolTip {{
    background-color: #161C2C;
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 7px;
    padding: 5px 9px;
    font-size: 11.5px;
}}
QMenu {{
    background-color: #151B2B;
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 10px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 14px;
    border-radius: 6px;
    font-size: 12px;
}}
QMenu::item:selected {{
    background-color: rgba(96, 165, 250, 0.18);
    color: #FFFFFF;
}}
QMenu::separator {{
    height: 1px;
    background: rgba(255, 255, 255, 0.08);
    margin: 4px 8px;
}}
QPushButton.GhostBtn {{
    background: transparent;
    color: {TEXT_SECONDARY};
    border: none;
    border-radius: 7px;
    padding: 4px 8px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton.GhostBtn:hover {{
    background: rgba(255, 255, 255, 0.08);
    color: {TEXT_PRIMARY};
}}
QPushButton#NewSessionBtn {{
    background: rgba(255, 255, 255, 0.07);
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 0.11);
    border-radius: 9px;
    padding: 7px 12px;
    font-size: 12.5px;
    font-weight: 600;
    text-align: left;
}}
QPushButton#NewSessionBtn:hover {{
    background: rgba(96, 165, 250, 0.16);
    border-color: rgba(96, 165, 250, 0.38);
    color: #FFFFFF;
}}
QLineEdit#SessionSearch {{
    background: rgba(255, 255, 255, 0.05);
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 12px;
}}
QLineEdit#SessionSearch:focus {{
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(96, 165, 250, 0.45);
}}
QPushButton.DockSettingBtn {{
    background: transparent;
    color: {TEXT_PRIMARY};
    border: none;
    border-radius: 7px;
    padding: 5px 8px;
    font-size: 12px;
    text-align: left;
}}
QPushButton.DockSettingBtn:hover {{
    background: rgba(255, 255, 255, 0.07);
}}
QComboBox#DockPermCombo {{
    background: rgba(255, 255, 255, 0.06);
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 0.09);
    border-radius: 7px;
    padding: 3px 18px 3px 9px;
    font-size: 11.5px;
    font-weight: 500;
    min-height: 22px;
}}
QComboBox#DockPermCombo:hover {{
    background: rgba(255, 255, 255, 0.10);
    border-color: rgba(96, 165, 250, 0.38);
}}
QComboBox#DockPermCombo::drop-down {{
    border: none;
    width: 16px;
}}
QComboBox#DockPermCombo QAbstractItemView {{
    background-color: #151B2B;
    color: {TEXT_PRIMARY};
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 8px;
    selection-background-color: rgba(96, 165, 250, 0.22);
    selection-color: #FFFFFF;
    outline: none;
    padding: 4px;
}}
"""

SHARED_WIDGET_QSS = GLASS_WINDOW_QSS
COMPOSER_QSS = ""
