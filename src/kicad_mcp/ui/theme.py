from __future__ import annotations

import ctypes
from dataclasses import dataclass
import sys


@dataclass(frozen=True)
class ThemePalette:
    name: str
    window_bg: str
    surface_bg: str
    card_bg: str
    border: str
    text_primary: str
    text_muted: str
    accent: str
    success: str
    warning: str
    danger: str
    user_bubble: str


THEMES: dict[str, ThemePalette] = {
    "Obsidian EDA": ThemePalette(
        name="Obsidian EDA",
        window_bg="rgba(15, 20, 28, 238)",
        surface_bg="#121824",
        card_bg="#161D29",
        border="rgba(255, 255, 255, 22)",
        text_primary="#F1F5F9",
        text_muted="#94A3B8",
        accent="#00E5FF",
        success="#10B981",
        warning="#F59E0B",
        danger="#EF4444",
        user_bubble="rgba(0, 229, 255, 26)",
    ),
    "KiCad Slate": ThemePalette(
        name="KiCad Slate",
        window_bg="rgba(24, 30, 41, 242)",
        surface_bg="#1E2634",
        card_bg="#253042",
        border="rgba(255, 255, 255, 28)",
        text_primary="#F8FAFC",
        text_muted="#CBD5E1",
        accent="#38BDF8",
        success="#22C55E",
        warning="#F59E0B",
        danger="#F87171",
        user_bubble="rgba(56, 189, 248, 30)",
    ),
    "Light Frost": ThemePalette(
        name="Light Frost",
        window_bg="rgba(248, 250, 252, 242)",
        surface_bg="#FFFFFF",
        card_bg="#F1F5F9",
        border="rgba(15, 23, 42, 24)",
        text_primary="#0F172A",
        text_muted="#475569",
        accent="#0284C7",
        success="#059669",
        warning="#D97706",
        danger="#DC2626",
        user_bubble="rgba(2, 132, 199, 22)",
    ),
}


def build_qss(theme_name: str = "Obsidian EDA") -> str:
    p = THEMES.get(theme_name, THEMES["Obsidian EDA"])
    return f"""
    QWidget#DrawerRoot {{
        background-color: {p.window_bg};
        border: 1px solid {p.border};
        border-radius: 20px;
        color: {p.text_primary};
        font-family: "Segoe UI Variable", "Segoe UI", "Inter", sans-serif;
    }}
    QFrame#HeaderBar {{
        background-color: {p.surface_bg};
        border-top-left-radius: 19px;
        border-top-right-radius: 19px;
        border-bottom: 1px solid {p.border};
    }}
    QFrame#ContextBar, QFrame#ComposerCard, QFrame#SettingsCard {{
        background-color: {p.card_bg};
        border: 1px solid {p.border};
        border-radius: 12px;
    }}
    QLabel {{
        color: {p.text_primary};
        background: transparent;
    }}
    QLabel#MutedLabel {{
        color: {p.text_muted};
        font-size: 11px;
    }}
    QPushButton {{
        background-color: {p.card_bg};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 5px 10px;
        font-size: 11px;
    }}
    QPushButton:hover {{
        border-color: {p.accent};
        color: {p.accent};
    }}
    QPushButton#PrimaryBtn {{
        background-color: {p.accent};
        color: #081018;
        border: none;
        font-weight: 700;
        border-radius: 10px;
        padding: 6px 14px;
    }}
    QPushButton#PrimaryBtn:hover {{
        background-color: #38BDF8;
    }}
    QPushButton#PhasePill {{
        background: transparent;
        border: none;
        border-radius: 9px;
        padding: 4px 8px;
        color: {p.text_muted};
        font-size: 11px;
        font-weight: 600;
    }}
    QPushButton#PhasePill[active="true"] {{
        background-color: {p.accent};
        color: #081018;
    }}
    QPushButton#StarterChip {{
        background-color: {p.surface_bg};
        border: 1px solid {p.border};
        border-radius: 12px;
        padding: 4px 10px;
        color: {p.accent};
        font-size: 11px;
    }}
    QPushButton#StarterChip:hover {{
        border-color: {p.accent};
    }}
    QComboBox, QPlainTextEdit, QLineEdit {{
        background-color: {p.surface_bg};
        color: {p.text_primary};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: 4px 8px;
        selection-background-color: {p.accent};
        selection-color: #081018;
    }}
    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
    }}
    QScrollBar::handle:vertical {{
        background: rgba(148, 163, 184, 90);
        border-radius: 3px;
        min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    """


def apply_win11_dwm_effects(hwnd: int) -> None:
    """Apply Windows 11 native DWM rounded corners (graceful no-op on older OS)."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        preference = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(33),
            ctypes.byref(preference),
            ctypes.sizeof(preference),
        )
    except Exception:
        pass
