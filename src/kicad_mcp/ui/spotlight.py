from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from .theme import apply_win11_dwm_effects


class CommandSpotlight(QWidget):
    """Centered Ctrl+Shift+K translucent command pill floating over KiCad."""

    prompt_submitted = Signal(str)

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(560, 64)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 14, 10)
        layout.setSpacing(10)

        badge = QLabel("KiCad AI")
        badge.setStyleSheet(
            "color: #00E5FF; font-weight: 700; font-size: 12px; padding: 2px 6px; "
            "background: rgba(0,229,255,22); border-radius: 8px;"
        )
        layout.addWidget(badge)

        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask KiCad AI anything... (e.g. 'Calc 50 ohm width on 4L', 'Run DRC')")
        self.input_box.setStyleSheet(
            "QLineEdit { background: transparent; border: none; color: #F8FAFC; font-size: 13px; }"
        )
        self.input_box.returnPressed.connect(self._submit)
        layout.addWidget(self.input_box, 1)

        run_btn = QPushButton("Run")
        run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        run_btn.setStyleSheet(
            "QPushButton { background: #00E5FF; color: #081018; border: none; border-radius: 10px; "
            "padding: 6px 14px; font-weight: 700; font-size: 12px; }"
            "QPushButton:hover { background: #38BDF8; }"
        )
        run_btn.clicked.connect(self._submit)
        layout.addWidget(run_btn)

    def show_centered(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(
                geo.center().x() - self.width() // 2,
                geo.top() + int(geo.height() * 0.18),
            )
        self.show()
        apply_win11_dwm_effects(int(self.winId()))
        self.raise_()
        self.activateWindow()
        self.input_box.setFocus()
        self.input_box.selectAll()

    def _submit(self) -> None:
        text = self.input_box.text().strip()
        if not text:
            return
        self.input_box.clear()
        self.hide()
        self.prompt_submitted.emit(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        painter.setBrush(QColor(15, 20, 28, 242))
        painter.setPen(QPen(QColor(0, 229, 255, 110), 1.4))
        painter.drawRoundedRect(rect, 20, 20)
