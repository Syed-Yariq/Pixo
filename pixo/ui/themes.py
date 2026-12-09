"""Visual themes and stylesheet builders for Pixo."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class NotchTheme:
    id: str
    name: str
    bg_rgba: tuple[int, int, int, int]
    bg_secondary_rgba: tuple[int, int, int, int]
    card_bg: str
    card_hover: str
    border_rgba: tuple[int, int, int, int]
    text_primary: str
    text_secondary: str
    accent: str
    accent_soft: str
    danger: str
    success: str
    warning: str
    is_light: bool = False


THEMES: Dict[str, NotchTheme] = {
    "black": NotchTheme(
        id="black",
        name="Pure Black",
        bg_rgba=(0, 0, 0, 250),
        bg_secondary_rgba=(5, 5, 7, 250),
        card_bg="rgba(255, 255, 255, 0.055)",
        card_hover="rgba(255, 255, 255, 0.105)",
        border_rgba=(255, 255, 255, 22),
        text_primary="#F8FAFC",
        text_secondary="#94A3B8",
        accent="#818CF8",
        accent_soft="rgba(129, 140, 248, 0.22)",
        danger="#FB7185",
        success="#34D399",
        warning="#FBBF24",
    ),
    "obsidian": NotchTheme(
        id="obsidian",
        name="Obsidian",
        bg_rgba=(10, 11, 15, 245),
        bg_secondary_rgba=(20, 22, 30, 245),
        card_bg="rgba(255, 255, 255, 0.06)",
        card_hover="rgba(255, 255, 255, 0.11)",
        border_rgba=(255, 255, 255, 32),
        text_primary="#F8FAFC",
        text_secondary="#94A3B8",
        accent="#818CF8",
        accent_soft="rgba(129, 140, 248, 0.22)",
        danger="#FB7185",
        success="#34D399",
        warning="#FBBF24",
    ),
    "liquid_glass": NotchTheme(
        id="liquid_glass",
        name="Liquid Glass",
        bg_rgba=(16, 22, 34, 214),
        bg_secondary_rgba=(28, 40, 62, 214),
        card_bg="rgba(255, 255, 255, 0.09)",
        card_hover="rgba(255, 255, 255, 0.16)",
        border_rgba=(165, 216, 255, 72),
        text_primary="#F0F9FF",
        text_secondary="#BAE6FD",
        accent="#38BDF8",
        accent_soft="rgba(56, 189, 248, 0.24)",
        danger="#FB7185",
        success="#2DD4BF",
        warning="#FCD34D",
    ),
    "clear_dark_glass": NotchTheme(
        id="clear_dark_glass",
        name="Clear Dark Glass",
        bg_rgba=(14, 15, 20, 134),
        bg_secondary_rgba=(8, 9, 13, 148),
        card_bg="rgba(255, 255, 255, 0.065)",
        card_hover="rgba(255, 255, 255, 0.125)",
        border_rgba=(255, 255, 255, 58),
        text_primary="#F8FAFC",
        text_secondary="#CBD5E1",
        accent="#E2E8F0",
        accent_soft="rgba(255, 255, 255, 0.16)",
        danger="#FB7185",
        success="#34D399",
        warning="#FBBF24",
    ),
    "acrylic_frost": NotchTheme(
        id="acrylic_frost",
        name="Acrylic Frost",
        bg_rgba=(245, 247, 252, 232),
        bg_secondary_rgba=(232, 237, 246, 235),
        card_bg="rgba(15, 23, 42, 0.06)",
        card_hover="rgba(15, 23, 42, 0.11)",
        border_rgba=(15, 23, 42, 35),
        text_primary="#0F172A",
        text_secondary="#475569",
        accent="#4F46E5",
        accent_soft="rgba(79, 70, 229, 0.16)",
        danger="#E11D48",
        success="#059669",
        warning="#D97706",
        is_light=True,
    ),
    "pastel_aurora": NotchTheme(
        id="pastel_aurora",
        name="Pastel Aurora",
        bg_rgba=(26, 20, 38, 238),
        bg_secondary_rgba=(40, 28, 56, 238),
        card_bg="rgba(244, 180, 255, 0.09)",
        card_hover="rgba(244, 180, 255, 0.17)",
        border_rgba=(245, 194, 231, 65),
        text_primary="#FDF4FF",
        text_secondary="#E9D5FF",
        accent="#F472B6",
        accent_soft="rgba(244, 114, 182, 0.24)",
        danger="#FDA4AF",
        success="#6EE7B7",
        warning="#FDE68A",
    ),
}


def get_theme(theme_id: str) -> NotchTheme:
    return THEMES.get(theme_id, THEMES["black"])


def build_stylesheet(t: NotchTheme) -> str:
    scroll_thumb = "rgba(15,23,42,0.22)" if t.is_light else "rgba(255,255,255,0.18)"
    input_bg = "rgba(15,23,42,0.05)" if t.is_light else "rgba(255,255,255,0.06)"
    accent_fg = "#0B0E14" if t.id == "clear_dark_glass" else "#FFFFFF"
    return f"""
    QWidget {{
        color: {t.text_primary};
        font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
        font-size: 12px;
        font-weight: 700;
        background: transparent;
    }}
    QLabel {{
        font-weight: 700;
    }}
    QLabel#muted {{
        color: {t.text_secondary};
        font-weight: 700;
    }}
    QLabel#title {{
        font-size: 13px;
        font-weight: 700;
        color: {t.text_primary};
    }}
    QPushButton {{
        background: {t.card_bg};
        color: {t.text_primary};
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 10px;
        padding: 5px 10px;
        font-weight: 700;
    }}
    QPushButton:hover {{
        background: {t.card_hover};
    }}
    QPushButton#accent {{
        background: {t.accent};
        color: {accent_fg};
        border: none;
    }}
    QPushButton#accent:hover {{
        opacity: 0.92;
    }}
    QPushButton#tabBtn {{
        background: transparent;
        border: none;
        border-radius: 8px;
        padding: 4px 9px;
        color: {t.text_secondary};
        font-size: 11px;
        font-weight: 700;
    }}
    QPushButton#tabBtn:hover {{
        background: {t.card_bg};
        color: {t.text_primary};
    }}
    QPushButton#tabBtn[active="true"] {{
        background: {t.accent_soft};
        color: {t.text_primary};
    }}
    QPushButton#tabIcon {{
        background: transparent;
        border: none;
        border-radius: 8px;
        padding: 3px;
    }}
    QPushButton#tabIcon:hover {{
        background: {t.card_bg};
    }}
    QPushButton#tileBtn {{
        background: {t.card_bg};
        border: 1px solid rgba(255, 255, 255, 0.06);
        border-radius: 15px;
        padding: 8px 10px;
        text-align: left;
        font-weight: 700;
    }}
    QPushButton#tileBtn:hover {{
        background: {t.card_hover};
    }}
    QPushButton#tileBtn[active="true"] {{
        background: {t.accent_soft};
        border: 1px solid {t.accent};
    }}
    QFrame#card {{
        background: {t.card_bg};
        border-radius: 16px;
        border: 1px solid rgba(255, 255, 255, 0.07);
    }}
    QLineEdit, QTextEdit, QComboBox, QSpinBox {{
        background: {input_bg};
        color: {t.text_primary};
        border: 1px solid rgba(148, 163, 184, 0.25);
        border-radius: 9px;
        padding: 4px 8px;
        font-weight: 700;
    }}
    QComboBox QAbstractItemView {{
        background: #181B24;
        color: #F8FAFC;
        selection-background-color: {t.accent};
    }}
    QSlider::groove:horizontal {{
        height: 5px;
        background: {t.card_bg};
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        background: {t.accent};
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        width: 12px;
        height: 12px;
        margin: -4px 0;
        border-radius: 6px;
        background: {t.text_primary};
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QScrollBar:vertical {{
        width: 5px;
        background: transparent;
    }}
    QScrollBar::handle:vertical {{
        background: {scroll_thumb};
        border-radius: 2px;
        min-height: 20px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    """
