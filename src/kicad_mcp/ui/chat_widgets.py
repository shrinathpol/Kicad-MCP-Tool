from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


class ChatMessageCard(QFrame):
    """Asymmetric chat card supporting Markdown text for assistant and tinted bubbles for user."""

    def __init__(self, role: str, text: str) -> None:
        super().__init__()
        self.role = role
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        if role == "user":
            self.setStyleSheet(
                "QFrame { background: rgba(0,229,255,28); border: 1px solid rgba(0,229,255,65); "
                "border-radius: 14px; }"
            )
            header = QLabel("You")
            header.setStyleSheet("color: #00E5FF; font-weight: 700; font-size: 11px;")
            layout.addWidget(header)
        else:
            self.setStyleSheet(
                "QFrame { background: rgba(22,29,41,210); border: 1px solid rgba(255,255,255,18); "
                "border-radius: 14px; }"
            )
            header = QLabel(role)
            header.setStyleSheet("color: #10B981; font-weight: 700; font-size: 11px;")
            layout.addWidget(header)

        self.body = QTextBrowser()
        self.body.setOpenExternalLinks(False)
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setStyleSheet(
            "QTextBrowser { background: transparent; color: #F1F5F9; font-size: 12px; }"
        )
        self.body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.set_markdown(text)
        layout.addWidget(self.body)

    def set_markdown(self, text: str) -> None:
        self.body.setMarkdown(text.strip() or "(empty response)")
        self.body.document().setTextWidth(370)
        doc_h = int(self.body.document().size().height()) + 12
        self.body.setFixedHeight(max(28, min(420, doc_h)))


class ToolPillCard(QFrame):
    """Collapsible tool-execution chip replacing raw JSON dumps."""

    def __init__(self, tool_name: str, arguments: dict[str, Any], outcome: dict[str, Any]) -> None:
        super().__init__()
        ok = bool(outcome.get("ok"))
        color = "#10B981" if ok else "#EF4444"
        icon = "✓" if ok else "✕"
        self.setStyleSheet(
            f"QFrame {{ background: rgba(18,24,36,220); border: 1px solid {color}; border-radius: 10px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(4)

        self.toggle_btn = QPushButton(f"{icon}  {tool_name}  •  {'OK' if ok else 'Failed'}  (click to expand)")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {color}; "
            "text-align: left; font-family: 'Cascadia Code', Consolas, monospace; font-size: 11px; font-weight: 600; }}"
        )
        self.toggle_btn.clicked.connect(self._toggle_details)
        layout.addWidget(self.toggle_btn)

        self.details = QLabel(
            json.dumps({"arguments": arguments, "outcome": outcome}, indent=2, default=str)[:1400]
        )
        self.details.setWordWrap(True)
        self.details.setStyleSheet(
            "color: #94A3B8; font-family: 'Cascadia Code', Consolas, monospace; font-size: 10px;"
        )
        self.details.hide()
        layout.addWidget(self.details)

    def _toggle_details(self) -> None:
        self.details.setVisible(not self.details.isVisible())


class InlineApprovalCard(QFrame):
    """Inline glass approval card (zero Windows messagebox popups)."""

    decision_made = Signal(bool)

    def __init__(self, tool_name: str, arguments: dict[str, Any]) -> None:
        super().__init__()
        self.setStyleSheet(
            "QFrame { background: rgba(245,158,11,22); border: 1px solid #F59E0B; border-radius: 12px; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        title = QLabel(f"Approve file-modifying tool: {tool_name}")
        title.setStyleSheet("color: #F59E0B; font-weight: 700; font-size: 12px;")
        layout.addWidget(title)

        args_lbl = QLabel(json.dumps(arguments, indent=2, default=str)[:400])
        args_lbl.setWordWrap(True)
        args_lbl.setStyleSheet("color: #CBD5E1; font-family: 'Cascadia Code', Consolas, monospace; font-size: 10px;")
        layout.addWidget(args_lbl)

        btn_row = QHBoxLayout()
        approve_btn = QPushButton("Approve")
        approve_btn.setStyleSheet(
            "QPushButton { background: #10B981; color: #081018; border: none; border-radius: 8px; "
            "padding: 5px 12px; font-weight: 700; }"
        )
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setStyleSheet(
            "QPushButton { background: #334155; color: #F8FAFC; border: none; border-radius: 8px; padding: 5px 12px; }"
        )
        approve_btn.clicked.connect(lambda: self._decide(True))
        cancel_btn.clicked.connect(lambda: self._decide(False))
        btn_row.addWidget(approve_btn)
        btn_row.addWidget(cancel_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        self._btns = (approve_btn, cancel_btn)

    def _decide(self, approved: bool) -> None:
        for b in self._btns:
            b.setEnabled(False)
        self.decision_made.emit(approved)
