from __future__ import annotations

import math
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QEasingCurve, QPoint, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget

from ..embedded_engine import resource_root

OrbState = Literal["idle", "thinking", "tool", "warning", "sleeping"]


class HoverMicroToolbar(QWidget):
    """Compact frosted-glass hover pill appearing beside the floating orb."""

    action_triggered = Signal(str)

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(6)
        for label, cmd in (("ERC", "run_erc"), ("DRC", "run_drc"), ("Auto-Fix", "auto_fix"), ("Expand", "expand")):
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background: rgba(22,29,41,235); color: #E2E8F0; border: 1px solid rgba(0,229,255,80); "
                "border-radius: 10px; padding: 4px 9px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { background: #00E5FF; color: #081018; }"
            )
            btn.clicked.connect(lambda _checked=False, c=cmd: self.action_triggered.emit(c))
            layout.addWidget(btn)
        self.adjustSize()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        painter.setBrush(QColor(11, 16, 24, 232))
        painter.setPen(QPen(QColor(255, 255, 255, 35), 1.0))
        painter.drawRoundedRect(rect, 14, 14)


class FloatingOrb(QWidget):
    """True per-pixel transparent 56x56 animated circular logo orb with magnetic edge snapping."""

    clicked = Signal()
    quick_action = Signal(str)

    def __init__(self, size: int = 58) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._orb_size = size
        self._pad = 6
        total = size + self._pad * 2
        self.setFixedSize(total, total)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._state: OrbState = "idle"
        self._phase_angle = 0.0
        self._drag_origin: QPoint | None = None
        self._drag_moved = False

        self._logo_pixmap: QPixmap | None = None
        for cand in (
            resource_root() / "assets" / "kicad_ai_logo.png",
            resource_root() / "assets" / "kicad_ai.ico",
        ):
            if cand.is_file():
                pm = QPixmap(str(cand))
                if not pm.isNull():
                    self._logo_pixmap = pm
                    break

        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(360.0)
        self._anim.setDuration(3200)
        self._anim.setLoopCount(-1)
        self._anim.valueChanged.connect(self._on_anim_tick)
        self._anim.start()

        self.toolbar = HoverMicroToolbar()
        self.toolbar.action_triggered.connect(self.quick_action.emit)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._maybe_hide_toolbar)

        self.dock_bottom_right()

    def set_logo_path(self, path: Path) -> None:
        pm = QPixmap(str(path))
        if not pm.isNull():
            self._logo_pixmap = pm
            self.update()

    def set_orb_state(self, state: OrbState) -> None:
        self._state = state
        if state == "thinking":
            self._anim.setDuration(1100)
        elif state == "tool":
            self._anim.setDuration(1400)
        else:
            self._anim.setDuration(3600)
        self.update()

    def _on_anim_tick(self, value: float) -> None:
        self._phase_angle = float(value)
        self.update()

    def dock_bottom_right(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 22, geo.bottom() - self.height() - 28)

    def _snap_to_nearest_edge(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        cx = self.x() + self.width() // 2
        target_x = geo.left() + 14 if abs(cx - geo.left()) < abs(geo.right() - cx) else geo.right() - self.width() - 14
        target_y = max(geo.top() + 14, min(geo.bottom() - self.height() - 14, self.y()))
        self.move(target_x, target_y)

    def enterEvent(self, _event) -> None:
        self._hide_timer.stop()
        tx = self.x() - self.toolbar.width() - 8
        if tx < 10:
            tx = self.x() + self.width() + 8
        ty = self.y() + (self.height() - self.toolbar.height()) // 2
        self.toolbar.move(tx, ty)
        self.toolbar.show()

    def leaveEvent(self, _event) -> None:
        self._hide_timer.start(420)

    def _maybe_hide_toolbar(self) -> None:
        if not self.underMouse() and not self.toolbar.underMouse():
            self.toolbar.hide()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._drag_moved = False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            new_pos = event.globalPosition().toPoint() - self._drag_origin
            if (new_pos - self.pos()).manhattanLength() > 4:
                self._drag_moved = True
                self.toolbar.hide()
            self.move(new_pos)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = None
            if self._drag_moved:
                self._snap_to_nearest_edge()
            else:
                self.toolbar.hide()
                self.clicked.emit()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self._orb_size / 2.0
        orb_rect = QRectF(cx - r, cy - r, self._orb_size, self._orb_size)

        # Soft ambient glow
        pulse = 0.5 + 0.5 * math.sin(math.radians(self._phase_angle))
        glow_color = {
            "idle": QColor(0, 229, 255, int(45 + 35 * pulse)),
            "thinking": QColor(0, 229, 255, 110),
            "tool": QColor(245, 158, 11, int(70 + 50 * pulse)),
            "warning": QColor(239, 68, 68, 120),
            "sleeping": QColor(100, 116, 139, 40),
        }[self._state]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow_color)
        painter.drawEllipse(orb_rect.adjusted(-4, -4, 4, 4))

        # Deep obsidian circular body
        painter.setBrush(QColor(11, 16, 24, 248))
        painter.drawEllipse(orb_rect)

        # Clipped circular logo inside orb
        if self._logo_pixmap is not None:
            clip = QPainterPath()
            inner = orb_rect.adjusted(3, 3, -3, -3)
            clip.addEllipse(inner)
            painter.save()
            painter.setClipPath(clip)
            painter.drawPixmap(inner.toRect(), self._logo_pixmap)
            painter.restore()

        # Animated outer ring
        if self._state == "thinking":
            grad = QConicalGradient(cx, cy, -self._phase_angle)
            grad.setColorAt(0.0, QColor("#00E5FF"))
            grad.setColorAt(0.4, QColor("#10B981"))
            grad.setColorAt(0.75, QColor("#F59E0B"))
            grad.setColorAt(1.0, QColor("#00E5FF"))
            ring_pen = QPen(QBrush(grad), 3.2)
        elif self._state == "tool":
            ring_pen = QPen(QColor("#F59E0B"), 3.2)
        elif self._state == "sleeping":
            ring_pen = QPen(QColor("#475569"), 2.0)
        else:
            grad = QLinearGradient(orb_rect.topLeft(), orb_rect.bottomRight())
            grad.setColorAt(0.0, QColor("#00E5FF"))
            grad.setColorAt(0.55, QColor("#10B981"))
            grad.setColorAt(1.0, QColor("#F59E0B"))
            ring_pen = QPen(QBrush(grad), 2.6)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(orb_rect.adjusted(1.5, 1.5, -1.5, -1.5))

        # Notification dot for warning/approval
        if self._state == "warning":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#EF4444"))
            painter.drawEllipse(QRectF(orb_rect.right() - 12, orb_rect.top() + 2, 11, 11))
