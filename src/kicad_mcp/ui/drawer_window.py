from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from ..core import workspace_root
from ..embedded_engine import EmbeddedKiCadEngine, discover_local_gguf_models, invoke_direct_tool, resource_root
from ..ipc_bridge import format_live_selection_context, get_ipc_client
from ..session_store import create_checkpoint, rollback_checkpoint
from ..settings import load_settings, save_settings
from ..setup_check import discover_projects
from .chat_widgets import ChatMessageCard, InlineApprovalCard, ToolPillCard
from .floating_orb import FloatingOrb
from .spotlight import CommandSpotlight
from .theme import THEMES, apply_win11_dwm_effects, build_qss
from .worker import EngineWorker


class DrawerWindow(QWidget):
    """Smooth expanding 440x720 glassmorphic side drawer with drag-and-drop PDF & slide-over settings."""

    def __init__(
        self,
        engine: EmbeddedKiCadEngine,
        orb: FloatingOrb,
        spotlight: CommandSpotlight,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self.setObjectName("DrawerRoot")
        self.setFixedSize(440, 720)

        self.engine = engine
        self.orb = orb
        self.spotlight = spotlight
        self.settings = load_settings()
        self.current_theme = "Obsidian EDA"
        self._worker: EngineWorker | None = None
        self._attached_pdf: str = ""
        self._active_approval: InlineApprovalCard | None = None
        self._phase_buttons: dict[str, QPushButton] = {}
        self._last_checkpoint_project = ""

        self._build_ui()
        self.setStyleSheet(build_qss(self.current_theme))

        # Live selection & status refresh every 2.5s when drawer is visible
        self._ctx_timer = QTimer(self)
        self._ctx_timer.timeout.connect(self._refresh_live_context)
        self._ctx_timer.start(2500)

        # Ctrl+Shift+K Spotlight shortcut
        self._spotlight_sc = QShortcut(QKeySequence("Ctrl+Shift+K"), self)
        self._spotlight_sc.activated.connect(self.spotlight.show_centered)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        root_card = QWidget()
        root_card.setObjectName("DrawerRoot")
        outer.addWidget(root_card)

        main_col = QVBoxLayout(root_card)
        main_col.setContentsMargins(0, 0, 0, 10)
        main_col.setSpacing(8)

        # 1. Top Header (48 px)
        header = QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(48)
        h_row = QHBoxLayout(header)
        h_row.setContentsMargins(12, 6, 10, 6)
        h_row.setSpacing(6)

        title = QLabel("KiCad AI")
        title.setStyleSheet("color: #00E5FF; font-size: 14px; font-weight: 700;")
        h_row.addWidget(title)

        self.ipc_pill = QLabel("Disk Mode")
        self.ipc_pill.setStyleSheet(
            "background: rgba(245,158,11,30); color: #F59E0B; border-radius: 8px; padding: 2px 7px; font-size: 10px; font-weight: 700;"
        )
        h_row.addWidget(self.ipc_pill)

        self.offline_pill = QLabel("Offline")
        self.offline_pill.setStyleSheet(
            "background: rgba(16,185,129,30); color: #10B981; border-radius: 8px; padding: 2px 7px; font-size: 10px; font-weight: 700;"
        )
        h_row.addWidget(self.offline_pill)

        h_row.addStretch()

        self.settings_btn = QPushButton("Settings")
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self._toggle_settings_drawer)
        h_row.addWidget(self.settings_btn)

        collapse_btn = QPushButton("Orb")
        collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        collapse_btn.clicked.connect(self.collapse_to_orb)
        h_row.addWidget(collapse_btn)

        main_col.addWidget(header)

        body = QVBoxLayout()
        body.setContentsMargins(10, 0, 10, 0)
        body.setSpacing(7)
        main_col.addLayout(body, 1)

        # 2. Project & Live Context Bar
        ctx_bar = QFrame()
        ctx_bar.setObjectName("ContextBar")
        ctx_col = QVBoxLayout(ctx_bar)
        ctx_col.setContentsMargins(8, 6, 8, 6)
        ctx_col.setSpacing(4)

        proj_row = QHBoxLayout()
        proj_row.addWidget(QLabel("Project:"))
        self.project_combo = QComboBox()
        self.project_combo.setEditable(True)
        projects = discover_projects(workspace_root())
        self.project_combo.addItems(projects)
        proj_row.addWidget(self.project_combo, 1)

        browse_btn = QPushButton("Folder")
        browse_btn.clicked.connect(self._pick_workspace)
        proj_row.addWidget(browse_btn)
        ctx_col.addLayout(proj_row)

        self.selection_lbl = QLabel("Selection: (none — enable KiCad API for live context)")
        self.selection_lbl.setObjectName("MutedLabel")
        ctx_col.addWidget(self.selection_lbl)
        body.addWidget(ctx_bar)

        # 3. Animated Segmented Phase Switcher
        phase_row = QHBoxLayout()
        phase_row.setSpacing(3)
        for pid, label in (
            ("auto", "Auto"),
            ("architect", "Arch"),
            ("schematic", "Sch"),
            ("layout", "PCB"),
            ("verify", "Verify"),
            ("repair", "Fix"),
            ("export", "Export"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("PhasePill")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("active", pid == "auto")
            btn.clicked.connect(lambda _c=False, m=pid: self._select_phase(m))
            self._phase_buttons[pid] = btn
            phase_row.addWidget(btn)
        body.addLayout(phase_row)

        # 4. Slide-Over Settings Card (hidden by default)
        self.settings_card = QFrame()
        self.settings_card.setObjectName("SettingsCard")
        s_col = QVBoxLayout(self.settings_card)
        s_col.setContentsMargins(10, 8, 10, 8)
        s_col.setSpacing(6)

        t_row = QHBoxLayout()
        t_row.addWidget(QLabel("Theme:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.currentTextChanged.connect(self._change_theme)
        t_row.addWidget(self.theme_combo, 1)
        s_col.addLayout(t_row)

        m_row = QHBoxLayout()
        m_row.addWidget(QLabel("GGUF Model:"))
        self.gguf_combo = QComboBox()
        ggufs = [str(p) for p in discover_local_gguf_models()]
        self.gguf_combo.addItems(ggufs or ["(using local Ollama fallback: kicad-offline)"])
        m_row.addWidget(self.gguf_combo, 1)
        s_col.addLayout(m_row)

        self.confirm_cb = QCheckBox("Require inline approval before file edits")
        self.confirm_cb.setChecked(True)
        s_col.addWidget(self.confirm_cb)

        self.online_cb = QCheckBox("Allow Opt-In Online Connectors (fail-closed by default)")
        self.online_cb.setChecked(bool(self.settings.get("allow_online_apis", False)))
        self.online_cb.toggled.connect(self._toggle_online_mode)
        s_col.addWidget(self.online_cb)

        self.settings_card.hide()
        body.addWidget(self.settings_card)

        # 5. Streaming Chat Feed
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.feed_container = QWidget()
        self.feed_layout = QVBoxLayout(self.feed_container)
        self.feed_layout.setContentsMargins(2, 4, 4, 4)
        self.feed_layout.setSpacing(8)
        self.feed_layout.addStretch()
        self.scroll_area.setWidget(self.feed_container)
        body.addWidget(self.scroll_area, 1)

        # Undo Toast (hidden until a mutating edit completes)
        self.undo_bar = QFrame()
        self.undo_bar.setStyleSheet(
            "QFrame { background: rgba(16,185,129,26); border: 1px solid #10B981; border-radius: 10px; }"
        )
        u_row = QHBoxLayout(self.undo_bar)
        u_row.setContentsMargins(10, 4, 10, 4)
        u_row.addWidget(QLabel("Checkpoint saved before edit."))
        u_row.addStretch()
        undo_btn = QPushButton("Undo Last Step")
        undo_btn.clicked.connect(self._undo_last_checkpoint)
        u_row.addWidget(undo_btn)
        self.undo_bar.hide()
        body.addWidget(self.undo_bar)

        # 6. Starter Chips Row
        chips_row = QHBoxLayout()
        chips_row.setSpacing(5)
        for label, prompt in (
            ("Run ERC", "Run ERC and schematic rules on the active project."),
            ("Run DRC", "Run DRC on the active project."),
            ("Auto-Fix", "Run auto_fix_schematic on the active project."),
            ("50Ω Trace", "Calculate 50 Ohm microstrip trace width for JLCPCB 4L JLC04161H."),
        ):
            chip = QPushButton(label)
            chip.setObjectName("StarterChip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _c=False, p=prompt: self.submit_prompt(p))
            chips_row.addWidget(chip)
        body.addLayout(chips_row)

        # 7. Smart Bottom Composer (Drag-and-Drop PDF ready)
        composer = QFrame()
        composer.setObjectName("ComposerCard")
        c_col = QVBoxLayout(composer)
        c_col.setContentsMargins(8, 6, 8, 6)
        c_col.setSpacing(5)

        self.pdf_chip = QLabel("")
        self.pdf_chip.setStyleSheet(
            "color: #00E5FF; font-size: 11px; background: rgba(0,229,255,20); border-radius: 6px; padding: 2px 6px;"
        )
        self.pdf_chip.hide()
        c_col.addWidget(self.pdf_chip)

        in_row = QHBoxLayout()
        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask KiCad AI anything or drop a PDF datasheet here...")
        self.input_box.returnPressed.connect(self._on_send_clicked)
        in_row.addWidget(self.input_box, 1)

        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("PrimaryBtn")
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.clicked.connect(self._on_send_clicked)
        in_row.addWidget(self.send_btn)
        c_col.addLayout(in_row)
        body.addWidget(composer)

        self._add_card(
            "KiCad AI",
            "Ready in **Obsidian EDA** mode (`Ctrl+Shift+K` for Spotlight). Drop a vendor PDF datasheet here, "
            "pick a starter chip, or ask anything about your KiCad 10 project.",
        )

    def _add_widget_to_feed(self, widget: QWidget) -> None:
        self.feed_layout.insertWidget(self.feed_layout.count() - 1, widget)
        QTimer.singleShot(20, lambda: self.scroll_area.verticalScrollBar().setValue(
            self.scroll_area.verticalScrollBar().maximum()
        ))

    def _add_card(self, role: str, text: str) -> ChatMessageCard:
        card = ChatMessageCard(role, text)
        self._add_widget_to_feed(card)
        return card

    def _select_phase(self, mode: str) -> None:
        self.engine.set_phase_mode(mode)
        for pid, btn in self._phase_buttons.items():
            btn.setProperty("active", pid == mode)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_settings_drawer(self) -> None:
        self.settings_card.setVisible(not self.settings_card.isVisible())

    def _change_theme(self, name: str) -> None:
        self.current_theme = name
        self.setStyleSheet(build_qss(name))

    def _toggle_online_mode(self, checked: bool) -> None:
        self.settings["allow_online_apis"] = bool(checked)
        save_settings(self.settings)
        if checked:
            self.offline_pill.setText("Online Opt-In")
            self.offline_pill.setStyleSheet(
                "background: rgba(245,158,11,30); color: #F59E0B; border-radius: 8px; padding: 2px 7px; font-size: 10px; font-weight: 700;"
            )
        else:
            self.offline_pill.setText("Offline")
            self.offline_pill.setStyleSheet(
                "background: rgba(16,185,129,30); color: #10B981; border-radius: 8px; padding: 2px 7px; font-size: 10px; font-weight: 700;"
            )

    def _pick_workspace(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select KiCad Workspace", str(workspace_root()))
        if chosen:
            os.environ["KICAD_MCP_WORKSPACE"] = str(Path(chosen).resolve())
            self.project_combo.clear()
            self.project_combo.addItems(discover_projects(Path(chosen)))

    def _refresh_live_context(self) -> None:
        if not self.isVisible():
            return
        try:
            sel = get_ipc_client().get_live_selection(timeout_ms=250)
            if sel.get("connected"):
                self.ipc_pill.setText("IPC Live")
                self.ipc_pill.setStyleSheet(
                    "background: rgba(16,185,129,30); color: #10B981; border-radius: 8px; padding: 2px 7px; font-size: 10px; font-weight: 700;"
                )
                ctx = format_live_selection_context(sel)
                self.selection_lbl.setText(ctx or f"IPC Live ({sel.get('board_name') or 'PCB open'})")
            else:
                self.ipc_pill.setText("Disk Mode")
        except Exception:
            pass

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile().lower().endswith(".pdf"):
                    event.acceptProposedAction()
                    return

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local.lower().endswith(".pdf"):
                self._attached_pdf = local
                self.pdf_chip.setText(f"Attached Datasheet PDF: {Path(local).name}")
                self.pdf_chip.show()
                return

    def expand_from_orb(self) -> None:
        self.orb.hide()
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            target = QRect(geo.right() - self.width() - 18, geo.bottom() - self.height() - 22, self.width(), self.height())
            start = QRect(target.right() - 60, target.bottom() - 60, 60, 60)
            self.setGeometry(start)
            self.show()
            apply_win11_dwm_effects(int(self.winId()))
            anim = QPropertyAnimation(self, b"geometry", self)
            anim.setDuration(220)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.setStartValue(start)
            anim.setEndValue(target)
            anim.start()
            self._morph_anim = anim
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        self.input_box.setFocus()

    def collapse_to_orb(self) -> None:
        self.hide()
        self.orb.show()

    def run_quick_action(self, action: str) -> None:
        if action == "expand":
            self.expand_from_orb()
            return
        self.expand_from_orb()
        proj = self.project_combo.currentText().strip()
        if not proj:
            self._add_card("KiCad AI", "Select a project in the **Project** dropdown first.")
            return
        tool_map = {"run_erc": "run_erc", "run_drc": "run_drc", "auto_fix": "auto_fix_schematic"}
        tname = tool_map.get(action, action)
        self.orb.set_orb_state("tool")
        outcome = invoke_direct_tool(tname, {"project_name": proj})
        self._add_widget_to_feed(ToolPillCard(tname, {"project_name": proj}, outcome))
        self.orb.set_orb_state("idle")

    def _on_send_clicked(self) -> None:
        text = self.input_box.text().strip()
        if not text:
            return
        self.input_box.clear()
        self.submit_prompt(text)

    def submit_prompt(self, prompt: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        if not self.isVisible():
            self.expand_from_orb()

        self._add_card("user", prompt)
        proj = self.project_combo.currentText().strip()
        prefixes: list[str] = []
        if proj:
            prefixes.append(f"[Active KiCad project: {proj}]")
        if self._attached_pdf:
            prefixes.append(f"[Attached Datasheet PDF: {self._attached_pdf}]")
            self._attached_pdf = ""
            self.pdf_chip.hide()
        effective = "\n".join(prefixes) + "\n" + prompt if prefixes else prompt

        self.engine.confirm_mutating_tool = (
            (lambda _n, _a: True) if self.confirm_cb.isChecked() else None
        )
        self.send_btn.setEnabled(False)
        self.orb.set_orb_state("thinking")

        self._worker = EngineWorker(self.engine, effective)
        self._worker.tool_event.connect(self._on_tool_event)
        self._worker.approval_requested.connect(self._on_approval_requested)
        self._worker.finished_reply.connect(self._on_reply_finished)
        self._worker.failed.connect(self._on_reply_failed)
        self._worker.start()

    def _on_approval_requested(self, tool_name: str, args: dict[str, Any]) -> None:
        proj = self.project_combo.currentText().strip()
        if proj:
            try:
                create_checkpoint(proj, label=f"before_{tool_name}")
                self._last_checkpoint_project = proj
            except Exception:
                pass
        self.orb.set_orb_state("warning")
        card = InlineApprovalCard(tool_name, args)
        card.decision_made.connect(self._resolve_approval)
        self._active_approval = card
        self._add_widget_to_feed(card)

    def _resolve_approval(self, approved: bool) -> None:
        self.orb.set_orb_state("tool" if approved else "idle")
        if self._worker is not None:
            self._worker.resolve_approval(approved)
        if approved and self._last_checkpoint_project:
            self.undo_bar.show()

    def _on_tool_event(self, event: dict[str, Any]) -> None:
        self._add_widget_to_feed(
            ToolPillCard(event["name"], event.get("arguments") or {}, event.get("outcome") or {})
        )

    def _on_reply_finished(self, result: dict[str, Any]) -> None:
        label = f"KiCad AI  •  {result.get('phase', 'auto')} ({result.get('active_tool_count', 0)}/{result.get('total_tool_count', 0)} tools)"
        self._add_card(label, str(result.get("reply") or ""))
        self.send_btn.setEnabled(True)
        self.orb.set_orb_state("idle")

    def _on_reply_failed(self, err: str) -> None:
        self._add_card("Error", f"**Error:** {err}")
        self.send_btn.setEnabled(True)
        self.orb.set_orb_state("warning")

    def _undo_last_checkpoint(self) -> None:
        if not self._last_checkpoint_project:
            return
        try:
            res = rollback_checkpoint(self._last_checkpoint_project)
            self._add_card(
                "KiCad AI",
                f"Rolled back **{self._last_checkpoint_project}** to checkpoint `{res['checkpoint_id']}` "
                f"({res['restored_count']} files restored byte-identically).",
            )
            self.undo_bar.hide()
        except Exception as exc:
            self._add_card("Error", f"Rollback failed: {exc}")


class KiCadAIApp:
    """Coordinates FloatingOrb, CommandSpotlight, DrawerWindow, and System Tray."""

    def __init__(
        self,
        *,
        workspace: str | None = None,
        start_expanded: bool = False,
        gguf_path: str | None = None,
    ) -> None:
        if workspace:
            os.environ["KICAD_MCP_WORKSPACE"] = str(Path(workspace).expanduser().resolve())
        self.qt_app = QApplication.instance() or QApplication(sys.argv)
        self.qt_app.setQuitOnLastWindowClosed(False)

        icon_path = resource_root() / "assets" / "kicad_ai.ico"
        if icon_path.is_file():
            self.qt_app.setWindowIcon(QIcon(str(icon_path)))

        self.engine = EmbeddedKiCadEngine(gguf_path=gguf_path)
        self.orb = FloatingOrb()
        self.spotlight = CommandSpotlight()
        self.drawer = DrawerWindow(self.engine, self.orb, self.spotlight)

        self.orb.clicked.connect(self.drawer.expand_from_orb)
        self.orb.quick_action.connect(self.drawer.run_quick_action)
        self.spotlight.prompt_submitted.connect(self.drawer.submit_prompt)

        self._tray = self._init_tray(icon_path)
        if start_expanded:
            self.drawer.expand_from_orb()
        else:
            self.orb.show()

    def _init_tray(self, icon_path: Path) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(QIcon(str(icon_path)) if icon_path.is_file() else QIcon(), self.qt_app)
        menu = QMenu()
        open_act = QAction("Open KiCad AI Drawer", menu)
        open_act.triggered.connect(self.drawer.expand_from_orb)
        spot_act = QAction("Command Spotlight (Ctrl+Shift+K)", menu)
        spot_act.triggered.connect(self.spotlight.show_centered)
        quit_act = QAction("Quit KiCad AI", menu)
        quit_act.triggered.connect(self.shutdown)
        menu.addAction(open_act)
        menu.addAction(spot_act)
        menu.addSeparator()
        menu.addAction(quit_act)
        tray.setContextMenu(menu)
        tray.setToolTip("KiCad AI Assistant (Offline)")
        tray.show()
        return tray

    def shutdown(self) -> None:
        self.engine.close()
        self.orb.toolbar.hide()
        self.orb.hide()
        self.spotlight.hide()
        self.drawer.hide()
        if self._tray is not None:
            self._tray.hide()
        self.qt_app.quit()

    def run(self) -> int:
        return int(self.qt_app.exec())


def launch_pyside_ui(
    *,
    workspace: str | None = None,
    start_expanded: bool = False,
    gguf_path: str | None = None,
) -> int:
    app = KiCadAIApp(workspace=workspace, start_expanded=start_expanded, gguf_path=gguf_path)
    return app.run()
