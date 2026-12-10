"""PyQt6 UI for Private Translator: Main desktop window, floating trigger, popup card, and tray icon."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QIcon,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
    QTextOption,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from translator_engine import OfflineTranslator, TranslationResult, detect_language

APP_DIR = Path(__file__).resolve().parent
ICON_FILE = APP_DIR / "assets" / "icon.ico"


def create_app_icon(size: int = 64) -> QIcon:
    """Load the generated assets/icon.ico, or fall back to rendering a QPainter icon."""
    if ICON_FILE.exists():
        icon = QIcon(str(ICON_FILE))
        if not icon.isNull():
            return icon

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#2563EB"))
    grad.setColorAt(0.55, QColor("#4F46E5"))
    grad.setColorAt(1.0, QColor("#7C3AED"))

    path = QPainterPath()
    radius = size * 0.24
    path.addRoundedRect(2, 2, size - 4, size - 4, radius, radius)
    painter.fillPath(path, grad)

    painter.setPen(QColor("#FFFFFF"))
    font = QFont("Segoe UI", int(size * 0.34), QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "Aع")
    painter.end()

    return QIcon(pixmap)


def apply_text_direction(edit: QPlainTextEdit, lang: str) -> None:
    """Set proper RTL direction for Arabic and LTR for English."""
    is_rtl = lang == "ar"
    opt = QTextOption()
    opt.setTextDirection(
        Qt.LayoutDirection.RightToLeft if is_rtl else Qt.LayoutDirection.LeftToRight
    )
    opt.setAlignment(Qt.AlignmentFlag.AlignRight if is_rtl else Qt.AlignmentFlag.AlignLeft)
    edit.document().setDefaultTextOption(opt)
    edit.setLayoutDirection(
        Qt.LayoutDirection.RightToLeft if is_rtl else Qt.LayoutDirection.LeftToRight
    )


def clamp_to_screen(pos: QPoint, width: int, height: int, offset_x: int = 12, offset_y: int = 16) -> QPoint:
    """Position a popup near `pos` while keeping it fully inside the active screen."""
    screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
    if screen is None:
        return QPoint(pos.x() + offset_x, pos.y() + offset_y)

    avail = screen.availableGeometry()
    x = pos.x() + offset_x
    y = pos.y() + offset_y

    if x + width > avail.right() - 8:
        x = max(avail.left() + 8, pos.x() - width - offset_x)
    if x < avail.left() + 8:
        x = avail.left() + 8

    if y + height > avail.bottom() - 8:
        y = max(avail.top() + 8, pos.y() - height - offset_y)
    if y < avail.top() + 8:
        y = avail.top() + 8

    return QPoint(x, y)


class FloatingTranslateButton(QWidget):
    """Non-activating floating pill icon that appears near selected text."""

    clicked_with_text = pyqtSignal(str, QPoint)

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._pending_text: str = ""
        self._anchor_pos: QPoint = QPoint(0, 0)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        self._btn = QPushButton("A ⇄ ع")
        self._btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn.setFixedHeight(34)
        self._btn.setMinimumWidth(70)
        self._btn.setToolTip("Translate selected text (Private / Offline)")
        self._btn.setStyleSheet(
            """
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #2563EB, stop:1 #6366F1);
                color: #FFFFFF;
                border: 1px solid rgba(255, 255, 255, 0.25);
                border-radius: 17px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 12px;
                font-weight: 700;
                padding: 0 12px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #1D4ED8, stop:1 #4F46E5);
                border: 1px solid rgba(255, 255, 255, 0.5);
            }
            QPushButton:pressed {
                background: #1E40AF;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self._btn)
        shadow.setBlurRadius(14)
        shadow.setOffset(0, 3)
        shadow.setColor(QColor(0, 0, 0, 140))
        self._btn.setGraphicsEffect(shadow)
        self._btn.clicked.connect(self._on_clicked)
        layout.addWidget(self._btn)

        self.adjustSize()

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_for_text(self, text: str, cursor_pos: QPoint) -> None:
        self._pending_text = text
        self._anchor_pos = cursor_pos
        target = clamp_to_screen(cursor_pos, self.width(), self.height(), offset_x=10, offset_y=14)
        self.move(target)
        self.show()
        self.raise_()
        self._hide_timer.start(6000)

    def _on_clicked(self) -> None:
        self._hide_timer.stop()
        text = self._pending_text
        pos = self._anchor_pos
        self.hide()
        if text:
            self.clicked_with_text.emit(text, pos)


class TranslatorPopup(QWidget):
    """Compact dark-mode floating popup card for quick selection translations."""

    _translation_finished = pyqtSignal(int, object)
    _translation_failed = pyqtSignal(int, str)
    translation_completed = pyqtSignal(object)
    expand_requested = pyqtSignal(str, str, str)

    def __init__(self, translator: OfflineTranslator) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._translator = translator
        self._source_lang: str = "en"
        self._target_lang: str = "ar"
        self._auto_detect: bool = True
        self._pinned: bool = False
        self._request_id: int = 0
        self._drag_offset: QPoint | None = None
        self._suppress_edit_signal: bool = False

        self._edit_debounce = QTimer(self)
        self._edit_debounce.setSingleShot(True)
        self._edit_debounce.setInterval(350)
        self._edit_debounce.timeout.connect(self._translate_current_input)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1500)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)

        self._translation_finished.connect(self._on_translation_finished)
        self._translation_failed.connect(self._on_translation_failed)

        self._build_ui()
        self.resize(450, 340)

    @property
    def is_pinned(self) -> bool:
        return self._pinned

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)

        self._card = QFrame()
        self._card.setObjectName("card")
        self._card.setStyleSheet(
            """
            QFrame#card {
                background-color: #141820;
                border: 1px solid #2A3244;
                border-radius: 14px;
            }
            QLabel {
                color: #E2E8F0;
                font-family: "Segoe UI", "Tahoma";
            }
            QPlainTextEdit {
                background-color: #1C222E;
                color: #F8FAFC;
                border: 1px solid #2A3244;
                border-radius: 10px;
                padding: 8px 10px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 13px;
                selection-background-color: #3B82F6;
            }
            QPlainTextEdit:focus {
                border: 1px solid #3B82F6;
            }
            QPushButton {
                background-color: #232A38;
                color: #E2E8F0;
                border: 1px solid #323B4E;
                border-radius: 8px;
                padding: 5px 10px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #2D3648;
                border-color: #475569;
            }
            QPushButton:pressed {
                background-color: #1E2430;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 175))
        self._card.setGraphicsEffect(shadow)
        outer.addWidget(self._card)

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)

        badge = QLabel("● Offline")
        badge.setStyleSheet(
            "color: #34D399; font-size: 11px; font-weight: 700; "
            "background: rgba(52, 211, 153, 0.12); border-radius: 9px; padding: 2px 8px;"
        )
        header.addWidget(badge)

        self._lang_btn = QPushButton("English  ⇄  العربية")
        self._lang_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lang_btn.setToolTip("Click to swap translation direction")
        self._lang_btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(59, 130, 246, 0.16);
                color: #93C5FD;
                border: 1px solid rgba(59, 130, 246, 0.35);
                border-radius: 9px;
                padding: 3px 12px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: rgba(59, 130, 246, 0.28);
            }
            """
        )
        self._lang_btn.clicked.connect(self._swap_languages)
        header.addWidget(self._lang_btn)

        header.addStretch()

        expand_btn = QPushButton("↗")
        expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        expand_btn.setToolTip("Open in Main App Window")
        expand_btn.setFixedSize(26, 26)
        expand_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #94A3B8; font-size: 14px; padding: 0; }"
            "QPushButton:hover { color: #FFFFFF; background-color: #334155; border-radius: 6px; }"
        )
        expand_btn.clicked.connect(self._on_expand)
        header.addWidget(expand_btn)

        self._pin_btn = QPushButton("Pin")
        self._pin_btn.setCheckable(True)
        self._pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pin_btn.setToolTip("Keep popup open when clicking outside")
        self._pin_btn.setFixedHeight(26)
        self._pin_btn.toggled.connect(self._on_pin_toggled)
        header.addWidget(self._pin_btn)

        close_btn = QPushButton("✕")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedSize(26, 26)
        close_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #94A3B8; font-size: 13px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { color: #FFFFFF; background-color: #334155; border-radius: 6px; }"
        )
        close_btn.clicked.connect(self.hide)
        header.addWidget(close_btn)
        layout.addLayout(header)

        self._src_label = QLabel("Source")
        self._src_label.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 600;")
        layout.addWidget(self._src_label)

        self._src_edit = QPlainTextEdit()
        self._src_edit.setPlaceholderText("Type or select English / Arabic text to translate...")
        self._src_edit.setMaximumHeight(95)
        self._src_edit.textChanged.connect(self._on_source_edited)
        layout.addWidget(self._src_edit)

        self._tgt_label = QLabel("Translation")
        self._tgt_label.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 600;")
        layout.addWidget(self._tgt_label)

        self._tgt_view = QPlainTextEdit()
        self._tgt_view.setReadOnly(True)
        self._tgt_view.setStyleSheet(
            """
            QPlainTextEdit {
                background-color: #18202E;
                color: #FFFFFF;
                border: 1px solid #2D3B55;
                border-radius: 10px;
                padding: 10px 12px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 15px;
                selection-background-color: #3B82F6;
            }
            """
        )
        layout.addWidget(self._tgt_view, stretch=1)

        footer = QHBoxLayout()
        footer.setSpacing(8)

        self._status_lbl = QLabel("100% local · Ctrl+Alt+T")
        self._status_lbl.setStyleSheet("color: #64748B; font-size: 11px;")
        footer.addWidget(self._status_lbl)

        footer.addStretch()

        clear_btn = QPushButton("Clear")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_all)
        footer.addWidget(clear_btn)

        self._copy_btn = QPushButton("Copy")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setStyleSheet(
            "QPushButton { background-color: #3B82F6; color: #FFFFFF; border: none; border-radius: 8px; padding: 5px 14px; font-weight: 700; }"
            "QPushButton:hover { background-color: #2563EB; }"
        )
        self._copy_btn.clicked.connect(self._copy_translation)
        footer.addWidget(self._copy_btn)
        layout.addLayout(footer)

    def _on_expand(self) -> None:
        src = self._src_edit.toPlainText().strip()
        self.hide()
        self.expand_requested.emit(src, self._source_lang, self._target_lang)

    def _update_lang_ui(self) -> None:
        if self._source_lang == "en":
            self._lang_btn.setText("English  ⇄  العربية")
            self._src_label.setText("English (Source)")
            self._tgt_label.setText("العربية (Translation)")
        else:
            self._lang_btn.setText("العربية  ⇄  English")
            self._src_label.setText("العربية (Source)")
            self._tgt_label.setText("English (Translation)")
        apply_text_direction(self._src_edit, self._source_lang)
        apply_text_direction(self._tgt_view, self._target_lang)

    def open_with_text(self, text: str | None, cursor_pos: QPoint) -> None:
        self._auto_detect = True
        self._suppress_edit_signal = True
        try:
            if text:
                self._src_edit.setPlainText(text)
            elif not self.isVisible():
                self._src_edit.clear()
                self._tgt_view.clear()
        finally:
            self._suppress_edit_signal = False

        if not self.isVisible() or not self._pinned:
            pos = clamp_to_screen(cursor_pos, self.width(), self.height(), offset_x=12, offset_y=16)
            self.move(pos)

        self.show()
        self.raise_()
        self.activateWindow()

        if text:
            self._translate_text(text, auto_detect=True)
        else:
            self._src_edit.setFocus()
            self._update_lang_ui()

    def _on_source_edited(self) -> None:
        if self._suppress_edit_signal:
            return
        self._edit_debounce.start()

    def _translate_current_input(self) -> None:
        text = self._src_edit.toPlainText().strip()
        if not text:
            self._tgt_view.clear()
            self._status_lbl.setText("100% local · Ctrl+Alt+T")
            return
        self._translate_text(text, auto_detect=self._auto_detect)

    def _translate_text(self, text: str, auto_detect: bool) -> None:
        if auto_detect:
            self._source_lang = detect_language(text)
            self._target_lang = "ar" if self._source_lang == "en" else "en"
        self._update_lang_ui()

        self._request_id += 1
        req_id = self._request_id
        src_lang = self._source_lang
        tgt_lang = self._target_lang

        self._status_lbl.setText("Translating locally...")
        if not self._tgt_view.toPlainText().strip():
            self._tgt_view.setPlainText("...")

        def worker() -> None:
            try:
                res = self._translator.translate(text, source_lang=src_lang, target_lang=tgt_lang)
                self._translation_finished.emit(req_id, res)
            except Exception as exc:
                self._translation_failed.emit(req_id, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_translation_finished(self, req_id: int, res: TranslationResult) -> None:
        if req_id != self._request_id:
            return
        self._source_lang = res.source_lang
        self._target_lang = res.target_lang
        self._update_lang_ui()
        self._tgt_view.setPlainText(res.translated_text)
        self._status_lbl.setText("Translated locally · 100% private")
        self.translation_completed.emit(res)

    def _on_translation_failed(self, req_id: int, err: str) -> None:
        if req_id != self._request_id:
            return
        self._tgt_view.setPlainText(f"Error: {err}")
        self._status_lbl.setText("Translation failed")

    def _swap_languages(self) -> None:
        self._auto_detect = False
        self._source_lang, self._target_lang = self._target_lang, self._source_lang
        current_translation = self._tgt_view.toPlainText().strip()
        if current_translation and current_translation != "...":
            self._suppress_edit_signal = True
            self._src_edit.setPlainText(current_translation)
            self._suppress_edit_signal = False
        self._update_lang_ui()
        text = self._src_edit.toPlainText().strip()
        if text:
            self._translate_text(text, auto_detect=False)

    def _copy_translation(self) -> None:
        text = self._tgt_view.toPlainText().strip()
        if not text:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self._copy_btn.setText("Copied ✓")
        self._copy_reset_timer.start()

    def _reset_copy_button(self) -> None:
        self._copy_btn.setText("Copy")

    def _clear_all(self) -> None:
        self._suppress_edit_signal = True
        self._src_edit.clear()
        self._tgt_view.clear()
        self._suppress_edit_signal = False
        self._auto_detect = True
        self._status_lbl.setText("100% local · Ctrl+Alt+T")
        self._src_edit.setFocus()

    def _on_pin_toggled(self, checked: bool) -> None:
        self._pinned = checked
        if checked:
            self._pin_btn.setText("Pinned")
            self._pin_btn.setStyleSheet(
                "QPushButton { background-color: #3B82F6; color: #FFFFFF; border: none; "
                "border-radius: 8px; padding: 3px 10px; font-weight: 700; }"
            )
        else:
            self._pin_btn.setText("Pin")
            self._pin_btn.setStyleSheet("")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)


class MainWindow(QMainWindow):
    """Full desktop application window for Private Translator (EN <-> AR)."""

    _translation_finished = pyqtSignal(int, object)
    _translation_failed = pyqtSignal(int, str)
    auto_popup_toggled = pyqtSignal(bool)
    quit_requested = pyqtSignal()

    def __init__(self, translator: OfflineTranslator, app_icon: QIcon) -> None:
        super().__init__()
        self._translator = translator
        self._source_mode: str = "auto"  # 'auto' | 'en' | 'ar'
        self._detected_src: str = "en"
        self._target_lang: str = "ar"
        self._request_id: int = 0
        self._suppress_edit_signal: bool = False
        self._history: list[TranslationResult] = []
        self._force_close: bool = False
        self._shown_tray_hint: bool = False
        self._on_minimized_to_tray: Callable[[], None] | None = None

        self.setWindowTitle("Private Translator — Offline English ⇄ Arabic")
        self.setWindowIcon(app_icon)
        self.resize(880, 580)
        self.setMinimumSize(680, 460)

        self._edit_debounce = QTimer(self)
        self._edit_debounce.setSingleShot(True)
        self._edit_debounce.setInterval(350)
        self._edit_debounce.timeout.connect(self._translate_current)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1500)
        self._copy_reset_timer.timeout.connect(lambda: self._copy_btn.setText("Copy Translation"))

        self._translation_finished.connect(self._on_translation_finished)
        self._translation_failed.connect(self._on_translation_failed)

        self._build_ui()

    def set_tray_hint_callback(self, cb: Callable[[], None]) -> None:
        self._on_minimized_to_tray = cb

    def prepare_for_quit(self) -> None:
        self._force_close = True

    def set_auto_popup_checked(self, checked: bool) -> None:
        self._auto_checkbox.blockSignals(True)
        self._auto_checkbox.setChecked(checked)
        self._auto_checkbox.blockSignals(False)

    def set_engine_status(self, text: str, ready: bool = True) -> None:
        color = "#34D399" if ready else "#FBBF24"
        bg = "rgba(52, 211, 153, 0.14)" if ready else "rgba(251, 191, 36, 0.14)"
        self._engine_badge.setText(f"● {text}")
        self._engine_badge.setStyleSheet(
            f"color: {color}; background: {bg}; font-size: 12px; font-weight: 700; "
            "border-radius: 10px; padding: 4px 10px;"
        )

    def load_translation(self, source_text: str, source_lang: str = "auto") -> None:
        if source_lang == "en":
            self._src_combo.setCurrentIndex(1)
        elif source_lang == "ar":
            self._src_combo.setCurrentIndex(2)
        else:
            self._src_combo.setCurrentIndex(0)

        self._suppress_edit_signal = True
        self._src_edit.setPlainText(source_text)
        self._suppress_edit_signal = False
        self._update_char_count()
        if source_text.strip():
            self._translate_current()

    def add_history_entry(self, res: TranslationResult) -> None:
        if not res.source_text.strip() or not res.translated_text.strip():
            return
        # Deduplicate consecutive identical entries
        if self._history and self._history[0].source_text == res.source_text and self._history[0].target_lang == res.target_lang:
            return
        self._history.insert(0, res)
        if len(self._history) > 30:
            self._history = self._history[:30]
        self._refresh_history_list()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget#central {
                background-color: #0F131A;
                color: #E2E8F0;
                font-family: "Segoe UI", "Tahoma";
            }
            QFrame#panel {
                background-color: #161C26;
                border: 1px solid #252E3F;
                border-radius: 12px;
            }
            QPlainTextEdit {
                background-color: #1B2230;
                color: #F8FAFC;
                border: 1px solid #2A3447;
                border-radius: 10px;
                padding: 12px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 15px;
                selection-background-color: #3B82F6;
            }
            QPlainTextEdit:focus {
                border: 1px solid #3B82F6;
            }
            QComboBox {
                background-color: #1E2636;
                color: #F1F5F9;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 6px 12px;
                font-size: 13px;
                font-weight: 600;
                min-width: 150px;
            }
            QComboBox::drop-down {
                border: none;
                width: 24px;
            }
            QComboBox QAbstractItemView {
                background-color: #1E2636;
                color: #F1F5F9;
                selection-background-color: #2563EB;
                border: 1px solid #334155;
            }
            QPushButton {
                background-color: #222B3B;
                color: #E2E8F0;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 7px 14px;
                font-size: 13px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #2C374B;
                border-color: #475569;
            }
            QPushButton:pressed {
                background-color: #1A212E;
            }
            QCheckBox {
                color: #CBD5E1;
                font-size: 13px;
                font-weight: 600;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 5px;
                border: 1px solid #475569;
                background-color: #1E2636;
            }
            QCheckBox::indicator:checked {
                background-color: #3B82F6;
                border-color: #3B82F6;
            }
            QListWidget {
                background-color: #161C26;
                color: #E2E8F0;
                border: 1px solid #252E3F;
                border-radius: 10px;
                padding: 4px;
                font-size: 13px;
            }
            QListWidget::item {
                padding: 8px 10px;
                border-radius: 6px;
            }
            QListWidget::item:hover {
                background-color: #1E2636;
            }
            QListWidget::item:selected {
                background-color: rgba(59, 130, 246, 0.22);
                color: #FFFFFF;
            }
            """
        )

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(14)

        # Header bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Private Translator")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #FFFFFF;")
        subtitle = QLabel("100% Local Neural Translation · Select text anywhere or press Ctrl+Alt+T")
        subtitle.setStyleSheet("font-size: 12px; color: #94A3B8;")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        top_bar.addLayout(title_col)

        top_bar.addStretch()

        self._engine_badge = QLabel("● Loading offline models...")
        self._engine_badge.setStyleSheet(
            "color: #FBBF24; background: rgba(251, 191, 36, 0.14); "
            "font-size: 12px; font-weight: 700; border-radius: 10px; padding: 4px 10px;"
        )
        top_bar.addWidget(self._engine_badge)

        self._auto_checkbox = QCheckBox("Auto-Popup on Selection")
        self._auto_checkbox.setChecked(True)
        self._auto_checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
        self._auto_checkbox.toggled.connect(self.auto_popup_toggled.emit)
        top_bar.addWidget(self._auto_checkbox)

        root.addLayout(top_bar)

        # Language controls bar
        lang_bar = QHBoxLayout()
        lang_bar.setSpacing(12)

        self._src_combo = QComboBox()
        self._src_combo.addItems(["Auto-Detect (EN / AR)", "English", "العربية (Arabic)"])
        self._src_combo.currentIndexChanged.connect(self._on_lang_mode_changed)
        lang_bar.addWidget(self._src_combo)

        self._swap_btn = QPushButton("⇄  Swap")
        self._swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._swap_btn.setStyleSheet(
            "QPushButton { background-color: rgba(59, 130, 246, 0.16); color: #93C5FD; "
            "border: 1px solid rgba(59, 130, 246, 0.35); border-radius: 8px; padding: 6px 16px; font-weight: 700; }"
            "QPushButton:hover { background-color: rgba(59, 130, 246, 0.28); }"
        )
        self._swap_btn.clicked.connect(self._swap_languages)
        lang_bar.addWidget(self._swap_btn)

        self._tgt_pill = QLabel("Target: العربية (Arabic)")
        self._tgt_pill.setStyleSheet(
            "background-color: #1E2636; color: #F1F5F9; border: 1px solid #334155; "
            "border-radius: 8px; padding: 6px 14px; font-size: 13px; font-weight: 600;"
        )
        lang_bar.addWidget(self._tgt_pill)

        lang_bar.addStretch()

        translate_btn = QPushButton("Translate Now")
        translate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        translate_btn.setStyleSheet(
            "QPushButton { background-color: #2563EB; color: #FFFFFF; border: none; "
            "border-radius: 8px; padding: 7px 18px; font-weight: 700; }"
            "QPushButton:hover { background-color: #1D4ED8; }"
        )
        translate_btn.clicked.connect(self._translate_current)
        lang_bar.addWidget(translate_btn)

        root.addLayout(lang_bar)

        # Main vertical splitter: Translation boxes on top, Recent History on bottom
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setHandleWidth(6)

        # Side-by-side panels
        panels_widget = QWidget()
        panels_row = QHBoxLayout(panels_widget)
        panels_row.setContentsMargins(0, 0, 0, 0)
        panels_row.setSpacing(12)

        # Left panel (Source)
        left_frame = QFrame()
        left_frame.setObjectName("panel")
        left_layout = QVBoxLayout(left_frame)
        left_layout.setContentsMargins(12, 10, 12, 10)
        left_layout.setSpacing(8)

        left_header = QHBoxLayout()
        self._src_heading = QLabel("Source Text")
        self._src_heading.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 700;")
        left_header.addWidget(self._src_heading)
        left_header.addStretch()
        self._char_lbl = QLabel("0 chars")
        self._char_lbl.setStyleSheet("color: #64748B; font-size: 11px;")
        left_header.addWidget(self._char_lbl)
        left_layout.addLayout(left_header)

        self._src_edit = QPlainTextEdit()
        self._src_edit.setPlaceholderText("Type or paste English or Arabic text here...")
        self._src_edit.textChanged.connect(self._on_source_edited)
        left_layout.addWidget(self._src_edit, stretch=1)

        left_actions = QHBoxLayout()
        paste_btn = QPushButton("Paste")
        paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        paste_btn.clicked.connect(self._paste_source)
        left_actions.addWidget(paste_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_all)
        left_actions.addWidget(clear_btn)
        left_actions.addStretch()
        left_layout.addLayout(left_actions)

        panels_row.addWidget(left_frame, stretch=1)

        # Right panel (Translation)
        right_frame = QFrame()
        right_frame.setObjectName("panel")
        right_layout = QVBoxLayout(right_frame)
        right_layout.setContentsMargins(12, 10, 12, 10)
        right_layout.setSpacing(8)

        right_header = QHBoxLayout()
        self._tgt_heading = QLabel("Translation")
        self._tgt_heading.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 700;")
        right_header.addWidget(self._tgt_heading)
        right_header.addStretch()
        self._status_lbl = QLabel("Ready")
        self._status_lbl.setStyleSheet("color: #64748B; font-size: 11px;")
        right_header.addWidget(self._status_lbl)
        right_layout.addLayout(right_header)

        self._tgt_view = QPlainTextEdit()
        self._tgt_view.setReadOnly(True)
        self._tgt_view.setPlaceholderText("Translation appears here instantly...")
        self._tgt_view.setStyleSheet(
            "QPlainTextEdit { background-color: #182132; color: #FFFFFF; border: 1px solid #2D3B55; "
            "border-radius: 10px; padding: 12px; font-family: 'Segoe UI', 'Tahoma'; font-size: 16px; }"
        )
        right_layout.addWidget(self._tgt_view, stretch=1)

        right_actions = QHBoxLayout()
        right_actions.addStretch()
        self._copy_btn = QPushButton("Copy Translation")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setStyleSheet(
            "QPushButton { background-color: #3B82F6; color: #FFFFFF; border: none; "
            "border-radius: 8px; padding: 7px 16px; font-weight: 700; }"
            "QPushButton:hover { background-color: #2563EB; }"
        )
        self._copy_btn.clicked.connect(self._copy_translation)
        right_actions.addWidget(self._copy_btn)
        right_layout.addLayout(right_actions)

        panels_row.addWidget(right_frame, stretch=1)
        splitter.addWidget(panels_widget)

        # History section
        history_widget = QWidget()
        history_layout = QVBoxLayout(history_widget)
        history_layout.setContentsMargins(0, 6, 0, 0)
        history_layout.setSpacing(6)

        hist_header = QHBoxLayout()
        hist_title = QLabel("Recent Session Translations (memory only · never saved to disk)")
        hist_title.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 700;")
        hist_header.addWidget(hist_title)
        hist_header.addStretch()
        clear_hist_btn = QPushButton("Clear History")
        clear_hist_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_hist_btn.setStyleSheet("QPushButton { padding: 3px 10px; font-size: 11px; }")
        clear_hist_btn.clicked.connect(self._clear_history)
        hist_header.addWidget(clear_hist_btn)
        history_layout.addLayout(hist_header)

        self._history_list = QListWidget()
        self._history_list.setMaximumHeight(130)
        self._history_list.itemClicked.connect(self._on_history_clicked)
        history_layout.addWidget(self._history_list)

        splitter.addWidget(history_widget)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, stretch=1)

        # Bottom footer
        bottom_bar = QHBoxLayout()
        tip = QLabel("Tip: Closing this window keeps Private Translator running quietly in your system tray.")
        tip.setStyleSheet("color: #64748B; font-size: 11px;")
        bottom_bar.addWidget(tip)
        bottom_bar.addStretch()

        hide_btn = QPushButton("Minimize to Tray")
        hide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        hide_btn.setStyleSheet("QPushButton { padding: 5px 12px; font-size: 12px; }")
        hide_btn.clicked.connect(self.hide)
        bottom_bar.addWidget(hide_btn)

        quit_btn = QPushButton("Quit App")
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.setStyleSheet(
            "QPushButton { background-color: rgba(239, 68, 68, 0.14); color: #FCA5A5; "
            "border: 1px solid rgba(239, 68, 68, 0.35); border-radius: 8px; padding: 5px 12px; font-size: 12px; }"
            "QPushButton:hover { background-color: rgba(239, 68, 68, 0.25); }"
        )
        quit_btn.clicked.connect(self.quit_requested.emit)
        bottom_bar.addWidget(quit_btn)

        root.addLayout(bottom_bar)
        self._update_lang_ui()

    def _on_lang_mode_changed(self, index: int) -> None:
        if index == 0:
            self._source_mode = "auto"
        elif index == 1:
            self._source_mode = "en"
            self._detected_src = "en"
            self._target_lang = "ar"
        else:
            self._source_mode = "ar"
            self._detected_src = "ar"
            self._target_lang = "en"
        self._update_lang_ui()
        if self._src_edit.toPlainText().strip():
            self._translate_current()

    def _update_lang_ui(self) -> None:
        active_src = self._detected_src if self._source_mode == "auto" else self._source_mode
        self._target_lang = "ar" if active_src == "en" else "en"

        if active_src == "en":
            self._src_heading.setText("English (Source)" if self._source_mode == "en" else "English (Detected)")
            self._tgt_heading.setText("العربية (Translation)")
            self._tgt_pill.setText("Target: العربية (Arabic)")
        else:
            self._src_heading.setText("العربية (Source)" if self._source_mode == "ar" else "العربية (Detected)")
            self._tgt_heading.setText("English (Translation)")
            self._tgt_pill.setText("Target: English")

        apply_text_direction(self._src_edit, active_src)
        apply_text_direction(self._tgt_view, self._target_lang)

    def _update_char_count(self) -> None:
        n = len(self._src_edit.toPlainText())
        self._char_lbl.setText(f"{n} chars")

    def _on_source_edited(self) -> None:
        self._update_char_count()
        if self._suppress_edit_signal:
            return
        self._edit_debounce.start()

    def _translate_current(self) -> None:
        text = self._src_edit.toPlainText().strip()
        if not text:
            self._tgt_view.clear()
            self._status_lbl.setText("Ready")
            return

        if self._source_mode == "auto":
            self._detected_src = detect_language(text)
            src_lang = self._detected_src
        else:
            src_lang = self._source_mode

        tgt_lang = "ar" if src_lang == "en" else "en"
        self._target_lang = tgt_lang
        self._update_lang_ui()

        self._request_id += 1
        req_id = self._request_id
        self._status_lbl.setText("Translating locally...")

        def worker() -> None:
            try:
                res = self._translator.translate(text, source_lang=src_lang, target_lang=tgt_lang)
                self._translation_finished.emit(req_id, res)
            except Exception as exc:
                self._translation_failed.emit(req_id, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_translation_finished(self, req_id: int, res: TranslationResult) -> None:
        if req_id != self._request_id:
            return
        self._detected_src = res.source_lang
        self._target_lang = res.target_lang
        self._update_lang_ui()
        self._tgt_view.setPlainText(res.translated_text)
        self._status_lbl.setText("Translated locally · 100% private")
        self.add_history_entry(res)

    def _on_translation_failed(self, req_id: int, err: str) -> None:
        if req_id != self._request_id:
            return
        self._tgt_view.setPlainText(f"Error: {err}")
        self._status_lbl.setText("Translation failed")

    def _swap_languages(self) -> None:
        active_src = self._detected_src if self._source_mode == "auto" else self._source_mode
        new_src = "ar" if active_src == "en" else "en"
        self._src_combo.blockSignals(True)
        self._src_combo.setCurrentIndex(1 if new_src == "en" else 2)
        self._src_combo.blockSignals(False)
        self._source_mode = new_src
        self._detected_src = new_src
        self._target_lang = "ar" if new_src == "en" else "en"

        current_out = self._tgt_view.toPlainText().strip()
        if current_out:
            self._suppress_edit_signal = True
            self._src_edit.setPlainText(current_out)
            self._suppress_edit_signal = False
            self._update_char_count()
        self._update_lang_ui()
        if self._src_edit.toPlainText().strip():
            self._translate_current()

    def _paste_source(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            text = clipboard.text()
            if text:
                self._src_edit.setPlainText(text)

    def _clear_all(self) -> None:
        self._suppress_edit_signal = True
        self._src_edit.clear()
        self._tgt_view.clear()
        self._suppress_edit_signal = False
        self._update_char_count()
        self._status_lbl.setText("Ready")
        self._src_edit.setFocus()

    def _copy_translation(self) -> None:
        text = self._tgt_view.toPlainText().strip()
        if not text:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self._copy_btn.setText("Copied ✓")
        self._copy_reset_timer.start()

    def _refresh_history_list(self) -> None:
        self._history_list.clear()
        for entry in self._history:
            direction = "EN → AR" if entry.source_lang == "en" else "AR → EN"
            src_short = entry.source_text.replace("\n", " ")[:48]
            tgt_short = entry.translated_text.replace("\n", " ")[:48]
            item = QListWidgetItem(f"[{direction}]  {src_short}  →  {tgt_short}")
            self._history_list.addItem(item)

    def _on_history_clicked(self, item: QListWidgetItem) -> None:
        row = self._history_list.row(item)
        if 0 <= row < len(self._history):
            entry = self._history[row]
            self.load_translation(entry.source_text, entry.source_lang)

    def _clear_history(self) -> None:
        self._history.clear()
        self._history_list.clear()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._force_close:
            event.accept()
            return
        event.ignore()
        self.hide()
        if not self._shown_tray_hint and self._on_minimized_to_tray is not None:
            self._shown_tray_hint = True
            self._on_minimized_to_tray()


class TranslatorController(QObject):
    """Bridges background selection/hotkey events to PyQt6 UI on the main thread."""

    sig_text_selected = pyqtSignal(str)
    sig_hotkey = pyqtSignal(object)
    sig_outside_click = pyqtSignal()
    sig_models_loaded = pyqtSignal(str, bool)
    sig_activate_main = pyqtSignal()

    def __init__(
        self,
        translator: OfflineTranslator,
        on_toggle_auto_popup: Callable[[bool], None],
        on_quit: Callable[[], None],
    ) -> None:
        super().__init__()
        self._translator = translator
        self._on_toggle_auto_popup = on_toggle_auto_popup
        self._on_quit = on_quit
        self._icon = create_app_icon(64)

        self.main_window = MainWindow(translator, self._icon)
        self.floating_btn = FloatingTranslateButton()
        self.popup = TranslatorPopup(translator)

        self.main_window.auto_popup_toggled.connect(self._set_auto_popup_from_ui)
        self.main_window.quit_requested.connect(self._handle_quit)
        self.main_window.set_tray_hint_callback(self._show_tray_minimized_notice)

        self.floating_btn.clicked_with_text.connect(self._on_floating_clicked)
        self.popup.translation_completed.connect(self.main_window.add_history_entry)
        self.popup.expand_requested.connect(self._on_expand_to_main)

        self.sig_text_selected.connect(self._handle_text_selected)
        self.sig_hotkey.connect(self._handle_hotkey)
        self.sig_outside_click.connect(self._handle_outside_click)
        self.sig_models_loaded.connect(self._handle_models_loaded)
        self.sig_activate_main.connect(self.show_main_window)

        self._setup_tray()

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._icon)
        self.tray.setToolTip("Private Translator (EN ⇄ AR · Offline)")

        menu = QMenu()

        open_main_action = QAction("Open Private Translator", menu)
        open_main_action.triggered.connect(self.show_main_window)
        menu.addAction(open_main_action)

        quick_popup_action = QAction("Quick Popup (Ctrl+Alt+T)", menu)
        quick_popup_action.triggered.connect(lambda: self.popup.open_with_text(None, QCursor.pos()))
        menu.addAction(quick_popup_action)

        menu.addSeparator()

        self._auto_action = QAction("Auto-Popup on Text Selection", menu)
        self._auto_action.setCheckable(True)
        self._auto_action.setChecked(True)
        self._auto_action.toggled.connect(self._set_auto_popup_from_tray)
        menu.addAction(self._auto_action)

        menu.addSeparator()

        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(self._handle_quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def show_main_window(self) -> None:
        self.main_window.show()
        self.main_window.setWindowState(
            self.main_window.windowState() & ~Qt.WindowState.WindowMinimized
        )
        self.main_window.raise_()
        self.main_window.activateWindow()

    def _on_expand_to_main(self, text: str, src_lang: str, _tgt_lang: str) -> None:
        self.show_main_window()
        if text:
            self.main_window.load_translation(text, src_lang)

    def _set_auto_popup_from_ui(self, enabled: bool) -> None:
        self._auto_action.blockSignals(True)
        self._auto_action.setChecked(enabled)
        self._auto_action.blockSignals(False)
        self._on_toggle_auto_popup(enabled)

    def _set_auto_popup_from_tray(self, enabled: bool) -> None:
        self.main_window.set_auto_popup_checked(enabled)
        self._on_toggle_auto_popup(enabled)

    def _handle_quit(self) -> None:
        self.main_window.prepare_for_quit()
        self.tray.hide()
        self._on_quit()

    def _show_tray_minimized_notice(self) -> None:
        self.tray.showMessage(
            "Private Translator is still running",
            "Select any text or press Ctrl+Alt+T anytime. Click the tray icon to reopen.",
            self._icon,
            3000,
        )

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_main_window()

    def _on_floating_clicked(self, text: str, pos: QPoint) -> None:
        self.popup.open_with_text(text, pos)

    def _handle_text_selected(self, text: str) -> None:
        pos = QCursor.pos()
        if self.popup.isVisible() and self.popup.is_pinned:
            self.popup.open_with_text(text, pos)
        else:
            self.floating_btn.show_for_text(text, pos)

    def _handle_hotkey(self, text: object) -> None:
        self.floating_btn.hide()
        pos = QCursor.pos()
        self.popup.open_with_text(text if isinstance(text, str) else None, pos)

    def _handle_outside_click(self) -> None:
        if self.floating_btn.isVisible():
            self.floating_btn.hide()
        if self.popup.isVisible() and not self.popup.is_pinned:
            self.popup.hide()

    def _handle_models_loaded(self, msg: str, ready: bool) -> None:
        self.main_window.set_engine_status("100% Offline · Ready" if ready else "Model Warning", ready=ready)
        if not self.main_window.isVisible():
            self.tray.showMessage("Private Translator Ready", msg, self._icon, 2500)
