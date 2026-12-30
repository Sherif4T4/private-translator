"""Modern PyQt6 UI for Private Translator: DeepL-inspired desktop window, floating icon, and popup."""

from __future__ import annotations

import ctypes
import threading
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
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
    QPen,
    QPixmap,
    QTextOption,
)
from PyQt6.QtWidgets import (
    QApplication,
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
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from translator_engine import OfflineTranslator, TranslationResult, detect_language
from tts_engine import VoicePlayer


def _set_speak_button_state(btn: QPushButton, speaking: bool) -> None:
    btn.setText("⏹" if speaking else "🔊")
    btn.setProperty("speaking", "true" if speaking else "false")
    btn.style().unpolish(btn)
    btn.style().polish(btn)
    btn.update()

APP_DIR = Path(__file__).resolve().parent
ICON_ICO = APP_DIR / "assets" / "icon.ico"
ICON_PNG = APP_DIR / "assets" / "icon.png"


def set_windows_titlebar_dark(hwnd: int, dark: bool) -> None:
    """Enable native Windows 11/10 dark title bar via DWM so it blends with the app theme."""
    try:
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1 if dark else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win11 / Win10 2004+), fallback 19
        res = dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 20, ctypes.byref(value), ctypes.sizeof(value)
        )
        if res != 0:
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), 19, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:
        pass


def create_app_icon(size: int = 64) -> QIcon:
    """Load the crisp multi-resolution app icon from assets/icon.png or assets/icon.ico."""
    if ICON_PNG.exists():
        icon = QIcon(str(ICON_PNG))
        if not icon.isNull():
            return icon
    if ICON_ICO.exists():
        icon = QIcon(str(ICON_ICO))
        if not icon.isNull():
            return icon
    return QIcon()


def load_icon_pixmap(size: int) -> QPixmap:
    if ICON_PNG.exists():
        pm = QPixmap(str(ICON_PNG))
        if not pm.isNull():
            return pm.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
    return create_app_icon(size).pixmap(size, size)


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
    """Keep floating widgets inside the active monitor's available geometry."""
    screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
    if screen is None:
        return QPoint(pos.x() + offset_x, pos.y() + offset_y)

    avail = screen.availableGeometry()
    x = pos.x() + offset_x
    y = pos.y() + offset_y

    if x + width > avail.right() - 10:
        x = max(avail.left() + 10, pos.x() - width - offset_x)
    if x < avail.left() + 10:
        x = avail.left() + 10

    if y + height > avail.bottom() - 10:
        y = max(avail.top() + 10, pos.y() - height - offset_y)
    if y < avail.top() + 10:
        y = avail.top() + 10

    return QPoint(x, y)


class ToggleSwitch(QWidget):
    """Sleek modern pill toggle switch (replaces clunky native checkboxes)."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = checked
        self._dark = True
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool) -> None:
        if self._checked != checked:
            self._checked = checked
            self.update()

    def setDarkMode(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)
            event.accept()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        track_rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        radius = track_rect.height() / 2.0

        if self._checked:
            track_bg = QColor("#FAF5EB") if self._dark else QColor("#D5EBDC")
            thumb_bg = QColor("#8BC299") if self._dark else QColor("#2D7A4D")
        else:
            track_bg = QColor("#36473F") if self._dark else QColor("#CBD5D0")
            thumb_bg = QColor("#A9B8AF") if self._dark else QColor("#FFFFFF")

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track_bg)
        p.drawRoundedRect(track_rect, radius, radius)

        thumb_d = self.height() - 6
        x = self.width() - thumb_d - 3 if self._checked else 3
        p.setBrush(thumb_bg)
        p.drawEllipse(QRectF(x, 3, thumb_d, thumb_d))
        p.end()


class EmptyTranslationWidget(QWidget):
    """Friendly empty-state illustration with cute smiling speech bubbles."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dark = True
        self.setMinimumHeight(170)

    def setDarkMode(self, dark: bool) -> None:
        self._dark = dark
        self.update()

    @staticmethod
    def _bubble_path(rect: QRectF, tail_side: str) -> QPainterPath:
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        r = min(w, h) * 0.44
        path = QPainterPath()
        path.addRoundedRect(rect, r, r)
        tail = QPainterPath()
        if tail_side == "left":
            tail.moveTo(x + w * 0.25, y + h * 0.84)
            tail.quadTo(x + w * 0.16, y + h * 1.04, x + w * 0.10, y + h * 1.06)
            tail.quadTo(x + w * 0.28, y + h * 1.02, x + w * 0.40, y + h * 0.88)
            tail.closeSubpath()
        else:
            tail.moveTo(x + w * 0.75, y + h * 0.84)
            tail.quadTo(x + w * 0.84, y + h * 1.04, x + w * 0.90, y + h * 1.06)
            tail.quadTo(x + w * 0.72, y + h * 1.02, x + w * 0.60, y + h * 0.88)
            tail.closeSubpath()
        return path.united(tail)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        cx = self.width() / 2.0
        cy = self.height() / 2.0 - 14.0

        # Coral-peach bubble (top-left)
        peach_rect = QRectF(cx - 56, cy - 38, 62, 50)
        peach_path = self._bubble_path(peach_rect, "left")
        p.fillPath(peach_path, QColor("#F7A88E"))

        # Sage-green bubble (bottom-right, overlapping)
        sage_rect = QRectF(cx - 8, cy - 16, 62, 50)
        sage_shadow = self._bubble_path(sage_rect.translated(0, 2), "right")
        p.fillPath(sage_shadow, QColor(15, 25, 20, 45))
        sage_path = self._bubble_path(sage_rect, "right")
        p.fillPath(sage_path, QColor("#8FB894"))

        face_color = QColor("#22342A")
        p.setBrush(face_color)
        p.setPen(Qt.PenStyle.NoPen)

        # Cute eyes & smile on peach bubble
        p.drawEllipse(QPointF(peach_rect.x() + 21, peach_rect.y() + 21), 2.3, 2.3)
        p.drawEllipse(QPointF(peach_rect.x() + 40, peach_rect.y() + 21), 2.3, 2.3)
        smile_pen = QPen(face_color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(smile_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        s1 = QPainterPath()
        s1.moveTo(peach_rect.x() + 26, peach_rect.y() + 27)
        s1.quadTo(peach_rect.x() + 30.5, peach_rect.y() + 33, peach_rect.x() + 35, peach_rect.y() + 27)
        p.drawPath(s1)

        # Cute eyes & smile on sage bubble
        p.setBrush(face_color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(sage_rect.x() + 21, sage_rect.y() + 22), 2.3, 2.3)
        p.drawEllipse(QPointF(sage_rect.x() + 40, sage_rect.y() + 22), 2.3, 2.3)
        p.setPen(smile_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        s2 = QPainterPath()
        s2.moveTo(sage_rect.x() + 26, sage_rect.y() + 28)
        s2.quadTo(sage_rect.x() + 30.5, sage_rect.y() + 34, sage_rect.x() + 35, sage_rect.y() + 28)
        p.drawPath(s2)

        # Caption
        text_color = QColor("#DCE6DF") if self._dark else QColor("#4A6356")
        p.setPen(text_color)
        p.setFont(QFont("Segoe UI", 12, QFont.Weight.Medium))
        p.drawText(
            QRectF(16, cy + 54, self.width() - 32, 30),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            "Your translation will appear here",
        )
        p.end()


class EdgeHandleBar(QWidget):
    """Subtle vertical edge pill anchored near the bottom-right screen edge."""

    clicked = pyqtSignal()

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

        self._hovered: bool = False
        self._connected_screen = None

        self.setFixedSize(16, 78)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Private Translator — Click to open empty quick translator")

        app = QGuiApplication.instance()
        if app is not None and hasattr(app, "primaryScreenChanged"):
            app.primaryScreenChanged.connect(self._on_primary_screen_changed)
        self._bind_screen_geometry(QGuiApplication.primaryScreen())
        self.reposition()

    def _bind_screen_geometry(self, screen) -> None:
        if self._connected_screen is screen:
            return
        if self._connected_screen is not None:
            try:
                self._connected_screen.availableGeometryChanged.disconnect(self.reposition)
            except Exception:
                pass
        self._connected_screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self.reposition)

    def _on_primary_screen_changed(self, screen) -> None:
        self._bind_screen_geometry(screen)
        self.reposition()

    def reposition(self, *_args) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        x = avail.right() - self.width() + 1
        y = max(avail.top() + 8, avail.bottom() - self.height() - 28)
        self.move(x, y)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if self._hovered:
            bar_w = 11.0
            bar_h = 68.0
            x = self.width() - bar_w
            y = (self.height() - bar_h) / 2.0
            grad = QLinearGradient(x, y, x, y + bar_h)
            grad.setColorAt(0.0, QColor("#F7A88E"))
            grad.setColorAt(1.0, QColor("#B8DFBF"))
            border_color = QColor(28, 38, 34, 200)
        else:
            bar_w = 5.0
            bar_h = 58.0
            x = self.width() - bar_w
            y = (self.height() - bar_h) / 2.0
            grad = QLinearGradient(x, y, x, y + bar_h)
            grad.setColorAt(0.0, QColor(184, 223, 191, 205))
            grad.setColorAt(1.0, QColor(247, 168, 142, 205))
            border_color = QColor(28, 38, 34, 150)

        rect = QRectF(x, y, bar_w + 6.0, bar_h)
        radius = 5.5 if self._hovered else 2.5

        p.setPen(QPen(border_color, 1.0))
        p.setBrush(grad)
        p.drawRoundedRect(rect, radius, radius)

        if self._hovered:
            grip_rect = QRectF(self.width() - 6.5, (self.height() - 20.0) / 2.0, 2.0, 20.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#1C2622"))
            p.drawRoundedRect(grip_rect, 1.0, 1.0)

        p.end()


class FloatingTranslateButton(QWidget):
    """Compact, sleek floating app-icon badge that appears right next to selected text."""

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
        layout.setContentsMargins(8, 8, 8, 8)

        self._btn = QPushButton()
        self._btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn.setFixedSize(36, 36)
        self._btn.setIcon(create_app_icon(32))
        self._btn.setIconSize(QSize(28, 28))
        self._btn.setToolTip("Translate selected text (Offline EN ⇄ AR)")
        self._btn.setStyleSheet(
            """
            QPushButton {
                background-color: #212D28;
                border: 1.5px solid rgba(146, 179, 148, 0.50);
                border-radius: 11px;
                padding: 2px;
            }
            QPushButton:hover {
                background-color: #2A3A33;
                border: 1.5px solid #F7A88E;
            }
            QPushButton:pressed {
                background-color: #1A2420;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self._btn)
        shadow.setBlurRadius(16)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 160))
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
        target = clamp_to_screen(cursor_pos, self.width(), self.height(), offset_x=10, offset_y=12)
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
    """Refined glass-dark floating popup card for quick selection translations."""

    _translation_finished = pyqtSignal(int, object)
    _translation_failed = pyqtSignal(int, str)
    translation_completed = pyqtSignal(object)
    expand_requested = pyqtSignal(str, str, str)

    def __init__(
        self,
        translator: OfflineTranslator,
        voice_player: VoicePlayer | None = None,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._translator = translator
        self._voice_player = voice_player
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
        if self._voice_player is not None:
            self._voice_player.speaking_changed.connect(self._on_speaking_changed)
            self._voice_player.error_occurred.connect(self._on_voice_error)
        self.resize(450, 356)

    @property
    def is_pinned(self) -> bool:
        return self._pinned

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        self._card = QFrame()
        self._card.setObjectName("popupCard")
        self._card.setStyleSheet(
            """
            QFrame#popupCard {
                background-color: #1D2723;
                border: 1px solid #32423A;
                border-radius: 16px;
            }
            QFrame#popupHeader {
                background-color: #19231F;
                border-top-left-radius: 15px;
                border-top-right-radius: 15px;
                border-bottom: 1px solid #2C3A33;
            }
            QFrame#divider {
                background-color: #2C3A33;
                max-height: 1px;
                min-height: 1px;
            }
            QLabel {
                color: #FAF5EB;
                font-family: "Segoe UI", "Tahoma";
            }
            QPlainTextEdit#srcBox {
                background-color: #26332D;
                color: #E8EDE8;
                border: none;
                padding: 10px 14px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 13.5px;
                selection-background-color: #8FB894;
                selection-color: #182A20;
            }
            QPlainTextEdit#tgtBox {
                background-color: #22392D;
                color: #FAF5EB;
                border: none;
                padding: 12px 14px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 16px;
                selection-background-color: #8FB894;
                selection-color: #182A20;
            }
            QPushButton#ghostIcon {
                background: transparent;
                border: none;
                color: #A7B8AE;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 600;
                padding: 2px 6px;
            }
            QPushButton#ghostIcon:hover {
                color: #FAF5EB;
                background-color: rgba(184, 223, 191, 0.14);
            }
            QPushButton#popupSpeakBtn {
                background-color: transparent;
                color: #C3E4C9;
                border: 1px solid rgba(195, 228, 201, 0.25);
                border-radius: 7px;
                font-size: 12px;
                padding: 0;
            }
            QPushButton#popupSpeakBtn:hover {
                background-color: rgba(195, 228, 201, 0.16);
                border-color: #C3E4C9;
            }
            QPushButton#popupSpeakBtn[speaking="true"] {
                background-color: #F7A88E;
                color: #1C2520;
                border-color: #F7A88E;
            }
            QFrame#popupSrcBar {
                background-color: #26332D;
            }
            """
        )
        shadow = QGraphicsDropShadowEffect(self._card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 185))
        self._card.setGraphicsEffect(shadow)
        outer.addWidget(self._card)

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        # Header
        header_frame = QFrame()
        header_frame.setObjectName("popupHeader")
        header_frame.setFixedHeight(44)
        header = QHBoxLayout(header_frame)
        header.setContentsMargins(12, 0, 10, 0)
        header.setSpacing(8)

        mini_icon = QLabel()
        mini_icon.setPixmap(load_icon_pixmap(20))
        header.addWidget(mini_icon)

        self._lang_btn = QPushButton("English  ⇄  العربية")
        self._lang_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lang_btn.setToolTip("Swap translation direction")
        self._lang_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #F7A88E;
                color: #1C2520;
                border: none;
                border-radius: 9px;
                padding: 4px 12px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #F9B8A2;
            }
            """
        )
        self._lang_btn.clicked.connect(self._swap_languages)
        header.addWidget(self._lang_btn)

        header.addStretch()

        expand_btn = QPushButton("↗")
        expand_btn.setObjectName("ghostIcon")
        expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        expand_btn.setToolTip("Open in Main App Window")
        expand_btn.setFixedSize(28, 28)
        expand_btn.clicked.connect(self._on_expand)
        header.addWidget(expand_btn)

        self._pin_btn = QPushButton("Pin")
        self._pin_btn.setObjectName("ghostIcon")
        self._pin_btn.setCheckable(True)
        self._pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pin_btn.setToolTip("Keep popup open when clicking outside")
        self._pin_btn.setFixedHeight(26)
        self._pin_btn.toggled.connect(self._on_pin_toggled)
        header.addWidget(self._pin_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("ghostIcon")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedSize(28, 28)
        close_btn.clicked.connect(self.hide)
        header.addWidget(close_btn)

        card_layout.addWidget(header_frame)

        # Source box
        self._src_edit = QPlainTextEdit()
        self._src_edit.setObjectName("srcBox")
        self._src_edit.setPlaceholderText("Type or select English / Arabic text...")
        self._src_edit.setMaximumHeight(88)
        self._src_edit.textChanged.connect(self._on_source_edited)
        card_layout.addWidget(self._src_edit)

        src_bar = QFrame()
        src_bar.setObjectName("popupSrcBar")
        src_bar.setFixedHeight(26)
        sb_layout = QHBoxLayout(src_bar)
        sb_layout.setContentsMargins(14, 0, 10, 4)
        sb_layout.setSpacing(6)

        self._src_lang_lbl = QLabel("English")
        self._src_lang_lbl.setStyleSheet("color: #9CAE9F; font-size: 10.5px; font-weight: 600;")
        sb_layout.addWidget(self._src_lang_lbl)
        sb_layout.addStretch()

        self._src_speak_btn = QPushButton("🔊")
        self._src_speak_btn.setObjectName("popupSpeakBtn")
        self._src_speak_btn.setFixedSize(26, 22)
        self._src_speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._src_speak_btn.setToolTip("Listen to original text")
        self._src_speak_btn.setProperty("speaking", "false")
        self._src_speak_btn.clicked.connect(self._speak_source)
        sb_layout.addWidget(self._src_speak_btn)
        card_layout.addWidget(src_bar)

        div = QFrame()
        div.setObjectName("divider")
        card_layout.addWidget(div)

        # Target translation box
        self._tgt_view = QPlainTextEdit()
        self._tgt_view.setObjectName("tgtBox")
        self._tgt_view.setReadOnly(True)
        card_layout.addWidget(self._tgt_view, stretch=1)

        # Footer strip
        footer_frame = QFrame()
        footer_frame.setObjectName("popupFooter")
        footer_frame.setStyleSheet(
            "QFrame#popupFooter { background-color: #1E3228; border-bottom-left-radius: 15px; "
            "border-bottom-right-radius: 15px; border-top: 1px solid #2C3A33; }"
        )
        footer = QHBoxLayout(footer_frame)
        footer.setContentsMargins(14, 8, 12, 8)
        footer.setSpacing(8)

        self._status_lbl = QLabel(f"● {self._translator.engine_label}")
        self._status_lbl.setStyleSheet("color: #9CAE9F; font-size: 11px; font-weight: 600;")
        footer.addWidget(self._status_lbl)

        footer.addStretch()

        self._tgt_speak_btn = QPushButton("🔊")
        self._tgt_speak_btn.setObjectName("popupSpeakBtn")
        self._tgt_speak_btn.setFixedSize(30, 26)
        self._tgt_speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tgt_speak_btn.setToolTip("Listen to translation")
        self._tgt_speak_btn.setProperty("speaking", "false")
        self._tgt_speak_btn.clicked.connect(self._speak_target)
        footer.addWidget(self._tgt_speak_btn)

        self._copy_btn = QPushButton("Copy")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #C3E4C9;
                color: #182A20;
                border: none;
                border-radius: 9px;
                padding: 5px 15px;
                font-family: "Segoe UI", "Tahoma";
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #D4EED9;
            }
            """
        )
        self._copy_btn.clicked.connect(self._copy_translation)
        footer.addWidget(self._copy_btn)
        card_layout.addWidget(footer_frame)

    def _on_expand(self) -> None:
        src = self._src_edit.toPlainText().strip()
        self.hide()
        self.expand_requested.emit(src, self._source_lang, self._target_lang)

    def _update_lang_ui(self) -> None:
        if self._source_lang == "en":
            self._lang_btn.setText("English  ⇄  العربية")
            self._src_lang_lbl.setText("English")
        else:
            self._lang_btn.setText("العربية  ⇄  English")
            self._src_lang_lbl.setText("العربية")
        apply_text_direction(self._src_edit, self._source_lang)
        apply_text_direction(self._tgt_view, self._target_lang)

    def _speak_source(self) -> None:
        if self._voice_player is None:
            return
        text = self._src_edit.toPlainText().strip()
        if text:
            lang = detect_language(text) if self._auto_detect else self._source_lang
            self._voice_player.speak(text, lang, "popup_src")

    def _speak_target(self) -> None:
        if self._voice_player is None:
            return
        text = self._tgt_view.toPlainText().strip()
        if text and text != "...":
            self._voice_player.speak(text, self._target_lang, "popup_tgt")

    def _on_speaking_changed(self, slot_id: str, is_speaking: bool) -> None:
        if slot_id == "popup_src":
            _set_speak_button_state(self._src_speak_btn, is_speaking)
        elif slot_id == "popup_tgt":
            _set_speak_button_state(self._tgt_speak_btn, is_speaking)

    def _on_voice_error(self, message: str) -> None:
        if self.isVisible():
            self._status_lbl.setText(message)

    def hideEvent(self, event) -> None:
        if self._voice_player is not None and self._voice_player.active_slot in ("popup_src", "popup_tgt"):
            self._voice_player.stop()
        super().hideEvent(event)

    def open_with_text(self, text: str | None, cursor_pos: QPoint, force_clear: bool = False) -> None:
        self._auto_detect = True
        if force_clear and not text:
            self._edit_debounce.stop()
            self._request_id += 1
            if self._voice_player is not None and self._voice_player.active_slot in ("popup_src", "popup_tgt"):
                self._voice_player.stop()

        self._suppress_edit_signal = True
        try:
            if text:
                self._src_edit.setPlainText(text)
            elif force_clear or not self.isVisible():
                self._src_edit.clear()
                self._tgt_view.clear()
                self._status_lbl.setText(f"● {self._translator.engine_label}")
        finally:
            self._suppress_edit_signal = False

        if force_clear or not self.isVisible() or not self._pinned:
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
            self._status_lbl.setText(f"● {self._translator.engine_label}")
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
        secs = res.elapsed_ms / 1000.0
        self._status_lbl.setText(f"● {res.engine_name} · {secs:.2f}s · Offline")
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
        self._copy_btn.setStyleSheet(
            "QPushButton { background-color: #10B981; color: #FFFFFF; border: none; "
            "border-radius: 8px; padding: 5px 14px; font-size: 12px; font-weight: 700; }"
        )
        self._copy_reset_timer.start()

    def _reset_copy_button(self) -> None:
        self._copy_btn.setText("Copy")
        self._copy_btn.setStyleSheet(
            "QPushButton { background-color: #C3E4C9; color: #182A20; border: none; "
            "border-radius: 9px; padding: 5px 15px; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background-color: #D4EED9; }"
        )

    def _on_pin_toggled(self, checked: bool) -> None:
        self._pinned = checked
        if checked:
            self._pin_btn.setText("Pinned")
            self._pin_btn.setStyleSheet(
                "QPushButton { background-color: rgba(195, 228, 201, 0.22); color: #C3E4C9; "
                "border: 1px solid rgba(195, 228, 201, 0.45); border-radius: 7px; padding: 2px 8px; "
                "font-size: 12px; font-weight: 700; }"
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
    """Cozy Forest-Peach-Sage desktop interface for Private Translator (Dark & Light themes)."""

    _translation_finished = pyqtSignal(int, object)
    _translation_failed = pyqtSignal(int, str)
    auto_popup_toggled = pyqtSignal(bool)
    browsers_toggled = pyqtSignal(bool)
    google_translate_toggled = pyqtSignal(bool)
    edge_bar_toggled = pyqtSignal(bool)
    sync_requested = pyqtSignal()
    quit_requested = pyqtSignal()

    def __init__(
        self,
        translator: OfflineTranslator,
        app_icon: QIcon,
        voice_player: VoicePlayer | None = None,
    ) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._translator = translator
        self._voice_player = voice_player
        self._source_mode: str = "auto"  # 'auto' | 'en' | 'ar'
        self._detected_src: str = "en"
        self._target_lang: str = "ar"
        self._request_id: int = 0
        self._suppress_edit_signal: bool = False
        self._history: list[TranslationResult] = []
        self._force_close: bool = False
        self._shown_tray_hint: bool = False
        self._dark_mode: bool = True
        self._engine_ready: bool = False
        self._google_mode: bool = False
        self._on_minimized_to_tray: Callable[[], None] | None = None
        self._drag_offset: QPoint | None = None

        self.setWindowTitle("Private Translator")
        self.setWindowIcon(app_icon)
        self.resize(980, 590)
        self.setMinimumSize(760, 470)

        self._edit_debounce = QTimer(self)
        self._edit_debounce.setSingleShot(True)
        self._edit_debounce.setInterval(320)
        self._edit_debounce.timeout.connect(self._translate_current)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.setInterval(1600)
        self._copy_reset_timer.timeout.connect(self._reset_copy_btn)

        self._translation_finished.connect(self._on_translation_finished)
        self._translation_failed.connect(self._on_translation_failed)

        self._build_ui()
        self._apply_theme()
        if self._voice_player is not None:
            self._voice_player.speaking_changed.connect(self._on_speaking_changed)
            self._voice_player.error_occurred.connect(self._on_voice_error)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        set_windows_titlebar_dark(int(self.winId()), self._dark_mode)

    def set_tray_hint_callback(self, cb: Callable[[], None]) -> None:
        self._on_minimized_to_tray = cb

    def prepare_for_quit(self) -> None:
        self._force_close = True

    def set_auto_popup_checked(self, checked: bool) -> None:
        self._auto_toggle.blockSignals(True)
        self._auto_toggle.setChecked(checked)
        self._auto_toggle.blockSignals(False)

    def set_browsers_checked(self, checked: bool) -> None:
        self._browsers_toggle.blockSignals(True)
        self._browsers_toggle.setChecked(checked)
        self._browsers_toggle.blockSignals(False)

    def set_edge_bar_checked(self, checked: bool) -> None:
        self._edge_bar_toggle.blockSignals(True)
        self._edge_bar_toggle.setChecked(checked)
        self._edge_bar_toggle.blockSignals(False)

    def set_google_translate_checked(self, checked: bool) -> None:
        self._google_mode = checked
        self._google_toggle.blockSignals(True)
        self._google_toggle.setChecked(checked)
        self._google_toggle.blockSignals(False)
        self._update_mode_indicators()

    def _on_google_toggle_clicked(self, checked: bool) -> None:
        self._google_mode = checked
        self._update_mode_indicators()
        self.google_translate_toggled.emit(checked)
        if self._src_edit.toPlainText().strip():
            self._translate_current()

    def _update_mode_indicators(self) -> None:
        if self._google_mode:
            self._engine_badge.setText("🌐 Google Translate · offline fallback")
            self._engine_badge.setToolTip(
                "Uses Google Translate when internet is available; falls back to local CPU model offline"
            )
            self._privacy_lbl.setText("Google Translate (online) · offline fallback")
        else:
            if self._engine_ready:
                self._engine_badge.setText("🌿 works offline · on your pc")
                self._engine_badge.setToolTip(f"Active engine: {self._translator.engine_label}")
            self._privacy_lbl.setText("100% private · stays on your PC")
        self._style_engine_badge()

    def set_engine_status(self, text: str, ready: bool = True) -> None:
        self._engine_ready = ready
        if ready:
            self._update_mode_indicators()
        elif not self._google_mode:
            self._engine_badge.setText(f"● {text}")
            self._engine_badge.setToolTip("")
            self._style_engine_badge()
        else:
            self._update_mode_indicators()

    def _style_engine_badge(self) -> None:
        if self._google_mode:
            color = "#182A20"
            bg = "#B8DFBF" if self._dark_mode else "#CBEAD1"
        elif self._engine_ready:
            color = "#182A20"
            bg = "#B8DFBF" if self._dark_mode else "#CBEAD1"
        else:
            color = "#3B2510" if self._dark_mode else "#7C2D12"
            bg = "#F7C5A8" if self._dark_mode else "#FED7AA"
        self._engine_badge.setStyleSheet(
            f"color: {color}; background-color: {bg}; border-radius: 13px; "
            "padding: 5px 14px; font-size: 12px; font-weight: 700;"
        )

    def load_translation(self, source_text: str, source_lang: str = "auto") -> None:
        self._set_source_mode(source_lang if source_lang in ("en", "ar") else "auto", trigger=False)
        self._suppress_edit_signal = True
        self._src_edit.setPlainText(source_text)
        self._suppress_edit_signal = False
        self._update_char_count()
        if source_text.strip():
            self._translate_current()

    def add_history_entry(self, res: TranslationResult) -> None:
        if not res.source_text.strip() or not res.translated_text.strip():
            return
        if (
            self._history
            and self._history[0].source_text == res.source_text
            and self._history[0].target_lang == res.target_lang
        ):
            return
        self._history.insert(0, res)
        if len(self._history) > 40:
            self._history = self._history[:40]
        self._refresh_history_list()

    def _build_ui(self) -> None:
        outer = QWidget()
        outer.setObjectName("outerTransparent")
        self.setCentralWidget(outer)

        self._outer_layout = QVBoxLayout(outer)
        self._outer_layout.setContentsMargins(10, 10, 10, 10)

        self._shell = QFrame()
        self._shell.setObjectName("windowShell")
        shell_shadow = QGraphicsDropShadowEffect(self._shell)
        shell_shadow.setBlurRadius(28)
        shell_shadow.setOffset(0, 6)
        shell_shadow.setColor(QColor(0, 0, 0, 145))
        self._shell.setGraphicsEffect(shell_shadow)
        self._outer_layout.addWidget(self._shell)

        root = QVBoxLayout(self._shell)
        root.setContentsMargins(24, 16, 22, 14)
        root.setSpacing(14)

        # ── Top Bar: Brand + Offline Badge + Auto-Popup + Window Controls ──
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        brand_icon = QLabel()
        brand_icon.setPixmap(load_icon_pixmap(30))
        top_bar.addWidget(brand_icon)

        brand_title = QLabel("Private Translator")
        brand_title.setObjectName("brandTitle")
        top_bar.addWidget(brand_title)

        self._engine_badge = QLabel("● Loading offline model...")
        self._style_engine_badge()
        top_bar.addWidget(self._engine_badge)

        top_bar.addStretch()

        google_lbl = QLabel("Google")
        google_lbl.setObjectName("mutedLabel")
        top_bar.addWidget(google_lbl)

        self._google_toggle = ToggleSwitch(checked=False)
        self._google_toggle.setToolTip(
            "Use Google Translate when online (auto-falls back to local offline model)"
        )
        self._google_toggle.toggled.connect(self._on_google_toggle_clicked)
        top_bar.addWidget(self._google_toggle)

        top_bar.addSpacing(4)

        auto_lbl = QLabel("Auto-Popup")
        auto_lbl.setObjectName("mutedLabel")
        top_bar.addWidget(auto_lbl)

        self._auto_toggle = ToggleSwitch(checked=True)
        self._auto_toggle.setToolTip("Show floating translate icon when selecting text in any app")
        self._auto_toggle.toggled.connect(self.auto_popup_toggled.emit)
        top_bar.addWidget(self._auto_toggle)

        top_bar.addSpacing(8)

        min_btn = QPushButton("—")
        min_btn.setObjectName("winCtrlBtn")
        min_btn.setFixedSize(30, 28)
        min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        min_btn.setToolTip("Minimize")
        min_btn.clicked.connect(self.showMinimized)
        top_bar.addWidget(min_btn)

        self._max_btn = QPushButton("□")
        self._max_btn.setObjectName("winCtrlBtn")
        self._max_btn.setFixedSize(30, 28)
        self._max_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._max_btn.setToolTip("Maximize / Restore")
        self._max_btn.clicked.connect(self._toggle_maximize)
        top_bar.addWidget(self._max_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("winCloseBtn")
        close_btn.setFixedSize(30, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip("Close to System Tray")
        close_btn.clicked.connect(self.close)
        top_bar.addWidget(close_btn)

        root.addLayout(top_bar)

        # ── Second Row: Language Tabs | Swap + Target | In Browsers + History + Sync + Theme ──
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)

        self._tab_auto = QPushButton("Auto-Detect")
        self._tab_en = QPushButton("English")
        self._tab_ar = QPushButton("العربية")
        for btn, mode in ((self._tab_auto, "auto"), (self._tab_en, "en"), (self._tab_ar, "ar")):
            btn.setObjectName("langTab")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked, m=mode: self._set_source_mode(m, trigger=True))
            toolbar.addWidget(btn)
        self._tab_auto.setChecked(True)

        toolbar.addStretch(1)

        self._swap_btn = QPushButton("⇄")
        self._swap_btn.setObjectName("swapCircle")
        self._swap_btn.setFixedSize(36, 36)
        self._swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._swap_btn.setToolTip("Swap English ⇄ Arabic")
        self._swap_btn.clicked.connect(self._swap_languages)
        toolbar.addWidget(self._swap_btn)

        toolbar.addSpacing(4)

        self._tgt_lang_lbl = QLabel("العربية")
        self._tgt_lang_lbl.setObjectName("targetLangTitle")
        toolbar.addWidget(self._tgt_lang_lbl)

        toolbar.addStretch(1)

        # Cream pill containing "In Browsers" + ToggleSwitch
        self._browsers_pill = QFrame()
        self._browsers_pill.setObjectName("browsersPill")
        bp_layout = QHBoxLayout(self._browsers_pill)
        bp_layout.setContentsMargins(12, 4, 8, 4)
        bp_layout.setSpacing(8)

        browsers_lbl = QLabel("In Browsers")
        browsers_lbl.setObjectName("browsersPillLabel")
        bp_layout.addWidget(browsers_lbl)

        self._browsers_toggle = ToggleSwitch(checked=True)
        self._browsers_toggle.setToolTip(
            "Activate selection translator inside web browsers (Chrome, Edge, Firefox, etc.)"
        )
        self._browsers_toggle.toggled.connect(self.browsers_toggled.emit)
        bp_layout.addWidget(self._browsers_toggle)
        toolbar.addWidget(self._browsers_pill)

        self._history_btn = QPushButton("History")
        self._history_btn.setObjectName("peachPill")
        self._history_btn.setCheckable(True)
        self._history_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._history_btn.toggled.connect(self._toggle_history_drawer)
        toolbar.addWidget(self._history_btn)

        self._sync_btn = QPushButton("↻")
        self._sync_btn.setObjectName("peachCircle")
        self._sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_btn.setToolTip("Sync latest changes from GitHub repo")
        self._sync_btn.setFixedSize(34, 34)
        self._sync_btn.clicked.connect(self.sync_requested.emit)
        toolbar.addWidget(self._sync_btn)

        self._theme_btn = QPushButton("☀")
        self._theme_btn.setObjectName("peachCircle")
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.setToolTip("Switch Light / Dark theme")
        self._theme_btn.setFixedSize(34, 34)
        self._theme_btn.clicked.connect(self._toggle_theme)
        toolbar.addWidget(self._theme_btn)

        root.addLayout(toolbar)

        # ── Main Content Area: Separate Source & Translation Cards + Optional History Drawer ──
        content_row = QHBoxLayout()
        content_row.setSpacing(16)

        # Left Card (Source)
        left_card = QFrame()
        left_card.setObjectName("sourceCard")
        lp_layout = QVBoxLayout(left_card)
        lp_layout.setContentsMargins(20, 18, 20, 16)
        lp_layout.setSpacing(12)

        self._src_edit = QPlainTextEdit()
        self._src_edit.setObjectName("mainSrcEdit")
        self._src_edit.setPlaceholderText("Type or paste English or Arabic text here...")
        self._src_edit.textChanged.connect(self._on_source_edited)
        lp_layout.addWidget(self._src_edit, stretch=1)

        lp_footer = QHBoxLayout()
        lp_footer.setSpacing(10)
        self._src_speak_btn = QPushButton("🔊")
        self._src_speak_btn.setObjectName("speakBtn")
        self._src_speak_btn.setFixedSize(32, 30)
        self._src_speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._src_speak_btn.setToolTip("Listen to original text")
        self._src_speak_btn.setProperty("speaking", "false")
        self._src_speak_btn.clicked.connect(self._speak_source)
        lp_footer.addWidget(self._src_speak_btn)
        self._char_lbl = QLabel("0 / 5000")
        self._char_lbl.setObjectName("mutedSmall")
        lp_footer.addWidget(self._char_lbl)
        lp_footer.addStretch()

        paste_btn = QPushButton("Paste")
        paste_btn.setObjectName("peachBtn")
        paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        paste_btn.clicked.connect(self._paste_source)
        lp_footer.addWidget(paste_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("mintBtn")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_all)
        lp_footer.addWidget(clear_btn)

        lp_layout.addLayout(lp_footer)
        content_row.addWidget(left_card, stretch=1)

        # Right Card (Translation)
        right_card = QFrame()
        right_card.setObjectName("targetCard")
        rp_layout = QVBoxLayout(right_card)
        rp_layout.setContentsMargins(20, 16, 20, 16)
        rp_layout.setSpacing(8)

        rp_header = QHBoxLayout()
        rp_header.setSpacing(8)
        tgt_card_title = QLabel("Translation")
        tgt_card_title.setObjectName("cardTitle")
        rp_header.addWidget(tgt_card_title)
        rp_header.addStretch()
        self._latency_lbl = QLabel("")
        self._latency_lbl.setObjectName("mutedSmall")
        rp_header.addWidget(self._latency_lbl)
        rp_layout.addLayout(rp_header)

        self._tgt_stack = QStackedWidget()
        self._empty_state = EmptyTranslationWidget()
        self._tgt_stack.addWidget(self._empty_state)

        self._tgt_view = QPlainTextEdit()
        self._tgt_view.setObjectName("mainTgtEdit")
        self._tgt_view.setReadOnly(True)
        self._tgt_view.setPlaceholderText("Translation")
        self._tgt_stack.addWidget(self._tgt_view)

        rp_layout.addWidget(self._tgt_stack, stretch=1)

        rp_footer = QHBoxLayout()
        rp_footer.setSpacing(10)
        self._tgt_speak_btn = QPushButton("🔊")
        self._tgt_speak_btn.setObjectName("speakBtn")
        self._tgt_speak_btn.setFixedSize(32, 30)
        self._tgt_speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tgt_speak_btn.setToolTip("Listen to translation")
        self._tgt_speak_btn.setProperty("speaking", "false")
        self._tgt_speak_btn.clicked.connect(self._speak_target)
        rp_footer.addWidget(self._tgt_speak_btn)
        self._privacy_lbl = QLabel("100% private · stays on your PC")
        self._privacy_lbl.setObjectName("mutedSmall")
        rp_footer.addWidget(self._privacy_lbl)
        rp_footer.addStretch()

        self._copy_btn = QPushButton("Copy")
        self._copy_btn.setObjectName("mintBtn")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.clicked.connect(self._copy_translation)
        rp_footer.addWidget(self._copy_btn)

        rp_layout.addLayout(rp_footer)
        content_row.addWidget(right_card, stretch=1)

        # Optional Slide-in History Drawer (hidden by default for clean canvas)
        self._history_drawer = QFrame()
        self._history_drawer.setObjectName("historyDrawer")
        self._history_drawer.setFixedWidth(250)
        self._history_drawer.setVisible(False)
        hd_layout = QVBoxLayout(self._history_drawer)
        hd_layout.setContentsMargins(14, 14, 14, 12)
        hd_layout.setSpacing(10)

        hd_top = QHBoxLayout()
        hd_title = QLabel("Session History")
        hd_title.setObjectName("drawerTitle")
        hd_top.addWidget(hd_title)
        hd_top.addStretch()
        hd_clear = QPushButton("Clear")
        hd_clear.setObjectName("ghostBtn")
        hd_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        hd_clear.clicked.connect(self._clear_history)
        hd_top.addWidget(hd_clear)
        hd_layout.addLayout(hd_top)

        self._history_list = QListWidget()
        self._history_list.setObjectName("historyList")
        self._history_list.itemClicked.connect(self._on_history_clicked)
        hd_layout.addWidget(self._history_list, stretch=1)

        hd_note = QLabel("Stored in memory only · cleared on exit")
        hd_note.setObjectName("mutedSmall")
        hd_layout.addWidget(hd_note)

        content_row.addWidget(self._history_drawer)
        root.addLayout(content_row, stretch=1)

        # ── Minimal Bottom Status Strip ──
        footer_bar = QHBoxLayout()
        footer_bar.setContentsMargins(2, 2, 2, 0)
        hint = QLabel("Select text in any app to translate  ·  Shortcut: Ctrl + Alt + T")
        hint.setObjectName("mutedSmall")
        footer_bar.addWidget(hint)
        footer_bar.addStretch()

        edge_lbl = QLabel("Edge Bar")
        edge_lbl.setObjectName("mutedSmall")
        footer_bar.addWidget(edge_lbl)

        self._edge_bar_toggle = ToggleSwitch(checked=True)
        self._edge_bar_toggle.setToolTip(
            "Show thin quick-open line on the bottom-right edge of the screen"
        )
        self._edge_bar_toggle.toggled.connect(self.edge_bar_toggled.emit)
        footer_bar.addWidget(self._edge_bar_toggle)
        footer_bar.addSpacing(10)

        tray_btn = QPushButton("Minimize to Tray")
        tray_btn.setObjectName("trayGhost")
        tray_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tray_btn.clicked.connect(self.hide)
        footer_bar.addWidget(tray_btn)

        quit_btn = QPushButton("Quit")
        quit_btn.setObjectName("dangerGhost")
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.clicked.connect(self.quit_requested.emit)
        footer_bar.addWidget(quit_btn)

        root.addLayout(footer_bar)
        self._update_lang_ui()
        self._sync_target_placeholder()

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
            self._outer_layout.setContentsMargins(10, 10, 10, 10)
            self._max_btn.setText("□")
        else:
            self.showMaximized()
            self._outer_layout.setContentsMargins(0, 0, 0, 0)
            self._max_btn.setText("❐")
        self._apply_theme()

    def _sync_target_placeholder(self) -> None:
        has_text = bool(self._tgt_view.toPlainText().strip())
        self._tgt_stack.setCurrentIndex(1 if has_text else 0)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self.isMaximized():
            # Allow dragging the frameless window from the top bar or shell background
            if event.position().y() <= 115:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 68:
            self._toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _apply_theme(self) -> None:
        self._google_toggle.setDarkMode(self._dark_mode)
        self._auto_toggle.setDarkMode(self._dark_mode)
        self._browsers_toggle.setDarkMode(False if self._dark_mode else True)
        self._edge_bar_toggle.setDarkMode(self._dark_mode)
        self._empty_state.setDarkMode(self._dark_mode)
        self._theme_btn.setText("☀" if self._dark_mode else "☾")
        self._style_engine_badge()
        if self.isVisible():
            set_windows_titlebar_dark(int(self.winId()), self._dark_mode)

        shell_radius = "0px" if self.isMaximized() else "18px"

        if self._dark_mode:
            c = {
                "canvas": "#1C2622",
                "shell_border": "#2D3B34",
                "src_card": "#27342F",
                "src_border": "#33433C",
                "tgt_card": "#22392D",
                "tgt_border": "#2F4B3C",
                "text": "#FAF5EB",
                "text_sub": "#DCE6DF",
                "muted": "#9CAE9F",
                "tab_active_bg": "#B8DFBF",
                "tab_active_fg": "#182A20",
                "tab_fg": "#E5ECE6",
                "peach": "#F7A88E",
                "peach_hover": "#F9B8A2",
                "peach_fg": "#1C2520",
                "mint": "#C3E4C9",
                "mint_hover": "#D4EED9",
                "mint_fg": "#182A20",
                "pill_bg": "#FAF5EB",
                "pill_fg": "#1C2520",
                "ghost_hover": "rgba(184, 223, 191, 0.12)",
                "danger_fg": "#F7A88E",
                "danger_hover": "rgba(247, 168, 142, 0.14)",
                "sel_bg": "#8FB894",
                "sel_fg": "#182A20",
            }
        else:
            c = {
                "canvas": "#F2F6F3",
                "shell_border": "#D6E2D9",
                "src_card": "#FFFFFF",
                "src_border": "#DCE6DF",
                "tgt_card": "#EAF4ED",
                "tgt_border": "#C9DFCF",
                "text": "#182A20",
                "text_sub": "#2F473A",
                "muted": "#5E7567",
                "tab_active_bg": "#B8DFBF",
                "tab_active_fg": "#182A20",
                "tab_fg": "#3B5245",
                "peach": "#F7A88E",
                "peach_hover": "#F9B8A2",
                "peach_fg": "#1C2520",
                "mint": "#B8DFBF",
                "mint_hover": "#C8E8CE",
                "mint_fg": "#182A20",
                "pill_bg": "#212D28",
                "pill_fg": "#FAF5EB",
                "ghost_hover": "rgba(24, 42, 32, 0.07)",
                "danger_fg": "#C25E44",
                "danger_hover": "rgba(194, 94, 68, 0.10)",
                "sel_bg": "#2D7A4D",
                "sel_fg": "#FFFFFF",
            }

        self.setStyleSheet(
            f"""
            QWidget#outerTransparent {{
                background: transparent;
            }}
            QFrame#windowShell {{
                background-color: {c['canvas']};
                border: 1px solid {c['shell_border']};
                border-radius: {shell_radius};
                color: {c['text']};
                font-family: "Segoe UI", "Tahoma";
            }}
            QLabel {{
                font-family: "Segoe UI", "Tahoma";
            }}
            QLabel#brandTitle {{
                font-size: 16.5px;
                font-weight: 700;
                color: {c['text']};
            }}
            QLabel#cardTitle {{
                font-size: 14.5px;
                font-weight: 700;
                color: {c['text']};
            }}
            QLabel#drawerTitle {{
                font-size: 13px;
                font-weight: 700;
                color: {c['text']};
            }}
            QLabel#mutedLabel {{
                font-size: 12.5px;
                font-weight: 600;
                color: {c['text_sub']};
            }}
            QLabel#mutedSmall {{
                font-size: 11.5px;
                color: {c['muted']};
            }}
            QLabel#targetLangTitle {{
                font-size: 14px;
                font-weight: 700;
                color: {c['text']};
            }}
            QFrame#browsersPill {{
                background-color: {c['pill_bg']};
                border-radius: 15px;
            }}
            QLabel#browsersPillLabel {{
                font-size: 12px;
                font-weight: 700;
                color: {c['pill_fg']};
            }}
            QFrame#sourceCard {{
                background-color: {c['src_card']};
                border: 1px solid {c['src_border']};
                border-radius: 16px;
            }}
            QFrame#targetCard {{
                background-color: {c['tgt_card']};
                border: 1px solid {c['tgt_border']};
                border-radius: 16px;
            }}
            QFrame#historyDrawer {{
                background-color: {c['src_card']};
                border: 1px solid {c['src_border']};
                border-radius: 16px;
            }}
            QPlainTextEdit#mainSrcEdit {{
                background-color: transparent;
                color: {c['text']};
                border: none;
                font-family: "Segoe UI", "Tahoma";
                font-size: 15px;
                selection-background-color: {c['sel_bg']};
                selection-color: {c['sel_fg']};
            }}
            QPlainTextEdit#mainTgtEdit {{
                background-color: transparent;
                color: {c['text']};
                border: none;
                font-family: "Segoe UI", "Tahoma";
                font-size: 16.5px;
                selection-background-color: {c['sel_bg']};
                selection-color: {c['sel_fg']};
            }}
            QPushButton#winCtrlBtn, QPushButton#winCloseBtn {{
                background-color: transparent;
                color: {c['text_sub']};
                border: none;
                border-radius: 7px;
                font-size: 13px;
                font-weight: 600;
                padding: 0;
            }}
            QPushButton#winCtrlBtn:hover {{
                background-color: {c['ghost_hover']};
                color: {c['text']};
            }}
            QPushButton#winCloseBtn:hover {{
                background-color: rgba(247, 168, 142, 0.25);
                color: {c['peach']};
            }}
            QPushButton#langTab {{
                background-color: transparent;
                color: {c['tab_fg']};
                border: none;
                border-radius: 11px;
                padding: 6px 14px;
                font-size: 13px;
                font-weight: 600;
            }}
            QPushButton#langTab:hover {{
                background-color: {c['ghost_hover']};
                color: {c['text']};
            }}
            QPushButton#langTab:checked {{
                background-color: {c['tab_active_bg']};
                color: {c['tab_active_fg']};
                font-weight: 700;
            }}
            QPushButton#swapCircle {{
                background-color: {c['peach']};
                color: {c['peach_fg']};
                border: none;
                border-radius: 18px;
                font-size: 16px;
                font-weight: 700;
                padding: 0;
            }}
            QPushButton#swapCircle:hover {{
                background-color: {c['peach_hover']};
            }}
            QPushButton#peachPill {{
                background-color: {c['peach']};
                color: {c['peach_fg']};
                border: none;
                border-radius: 14px;
                padding: 6px 15px;
                font-size: 12.5px;
                font-weight: 700;
            }}
            QPushButton#peachPill:hover {{
                background-color: {c['peach_hover']};
            }}
            QPushButton#peachPill:checked {{
                background-color: {c['mint']};
                color: {c['mint_fg']};
            }}
            QPushButton#peachCircle {{
                background-color: {c['peach']};
                color: {c['peach_fg']};
                border: none;
                border-radius: 17px;
                font-size: 15px;
                font-weight: 700;
                padding: 0;
            }}
            QPushButton#peachCircle:hover {{
                background-color: {c['peach_hover']};
            }}
            QPushButton#peachBtn {{
                background-color: {c['peach']};
                color: {c['peach_fg']};
                border: none;
                border-radius: 11px;
                padding: 7px 18px;
                font-size: 12.5px;
                font-weight: 700;
            }}
            QPushButton#peachBtn:hover {{
                background-color: {c['peach_hover']};
            }}
            QPushButton#mintBtn {{
                background-color: {c['mint']};
                color: {c['mint_fg']};
                border: none;
                border-radius: 11px;
                padding: 7px 18px;
                font-size: 12.5px;
                font-weight: 700;
            }}
            QPushButton#mintBtn:hover {{
                background-color: {c['mint_hover']};
            }}
            QPushButton#speakBtn {{
                background-color: transparent;
                color: {c['text_sub']};
                border: 1px solid {c['src_border']};
                border-radius: 9px;
                font-size: 13px;
                padding: 0;
            }}
            QPushButton#speakBtn:hover {{
                background-color: {c['ghost_hover']};
                color: {c['text']};
                border-color: {c['mint']};
            }}
            QPushButton#speakBtn[speaking="true"] {{
                background-color: {c['peach']};
                color: {c['peach_fg']};
                border-color: {c['peach']};
            }}
            QPushButton#ghostBtn, QPushButton#trayGhost {{
                background-color: transparent;
                color: {c['text']};
                border: none;
                border-radius: 7px;
                padding: 5px 10px;
                font-size: 12px;
                font-weight: 700;
            }}
            QPushButton#ghostBtn:hover, QPushButton#trayGhost:hover {{
                background-color: {c['ghost_hover']};
            }}
            QPushButton#dangerGhost {{
                background-color: transparent;
                color: {c['danger_fg']};
                border: none;
                border-radius: 7px;
                padding: 5px 10px;
                font-size: 12px;
                font-weight: 700;
            }}
            QPushButton#dangerGhost:hover {{
                background-color: {c['danger_hover']};
            }}
            QListWidget#historyList {{
                background-color: transparent;
                color: {c['text_sub']};
                border: none;
                font-size: 12.5px;
            }}
            QListWidget#historyList::item {{
                padding: 9px 10px;
                margin-bottom: 4px;
                border-radius: 9px;
                background-color: {c['tgt_card']};
            }}
            QListWidget#historyList::item:hover {{
                background-color: {c['ghost_hover']};
                color: {c['text']};
            }}
            QListWidget#historyList::item:selected {{
                background-color: {c['tab_active_bg']};
                color: {c['tab_active_fg']};
            }}
            """
        )

    def set_sync_status(self, text: str, busy: bool = False) -> None:
        self._sync_btn.setEnabled(not busy)
        self._sync_btn.setToolTip(text)
        if text:
            self._latency_lbl.setText(text)

    def _toggle_theme(self) -> None:
        self._dark_mode = not self._dark_mode
        self._apply_theme()

    def _toggle_history_drawer(self, checked: bool) -> None:
        self._history_drawer.setVisible(checked)

    def _set_source_mode(self, mode: str, trigger: bool = True) -> None:
        self._source_mode = mode
        for btn, m in ((self._tab_auto, "auto"), (self._tab_en, "en"), (self._tab_ar, "ar")):
            btn.blockSignals(True)
            btn.setChecked(m == mode)
            btn.blockSignals(False)
        if mode in ("en", "ar"):
            self._detected_src = mode
        self._update_lang_ui()
        if trigger and self._src_edit.toPlainText().strip():
            self._translate_current()

    def _update_lang_ui(self) -> None:
        active_src = self._detected_src if self._source_mode == "auto" else self._source_mode
        self._target_lang = "ar" if active_src == "en" else "en"

        if self._source_mode == "auto":
            detected_label = "English" if active_src == "en" else "العربية"
            self._tab_auto.setText(f"Auto ({detected_label})" if self._src_edit.toPlainText().strip() else "Auto-Detect")
        else:
            self._tab_auto.setText("Auto-Detect")

        self._tgt_lang_lbl.setText("العربية" if self._target_lang == "ar" else "English")
        apply_text_direction(self._src_edit, active_src)
        apply_text_direction(self._tgt_view, self._target_lang)

    def _update_char_count(self) -> None:
        n = len(self._src_edit.toPlainText())
        self._char_lbl.setText(f"{n} / 5000")

    def _on_source_edited(self) -> None:
        self._update_char_count()
        if self._suppress_edit_signal:
            return
        self._edit_debounce.start()

    def _translate_current(self) -> None:
        text = self._src_edit.toPlainText().strip()
        if not text:
            self._tgt_view.clear()
            self._sync_target_placeholder()
            self._latency_lbl.setText("")
            self._update_lang_ui()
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
        self._latency_lbl.setText("Translating...")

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
        self._sync_target_placeholder()
        secs = res.elapsed_ms / 1000.0
        self._latency_lbl.setText(f"{secs:.2f}s · {res.engine_name}")
        self.add_history_entry(res)

    def _on_translation_failed(self, req_id: int, err: str) -> None:
        if req_id != self._request_id:
            return
        self._tgt_view.setPlainText(f"Error: {err}")
        self._sync_target_placeholder()
        self._latency_lbl.setText("Error")

    def _swap_languages(self) -> None:
        active_src = self._detected_src if self._source_mode == "auto" else self._source_mode
        new_src = "ar" if active_src == "en" else "en"
        self._set_source_mode(new_src, trigger=False)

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

    def _speak_source(self) -> None:
        if self._voice_player is None:
            return
        text = self._src_edit.toPlainText().strip()
        if text:
            lang = detect_language(text) if self._source_mode == "auto" else self._source_mode
            self._voice_player.speak(text, lang, "main_src")

    def _speak_target(self) -> None:
        if self._voice_player is None:
            return
        text = self._tgt_view.toPlainText().strip()
        if text and text != "...":
            self._voice_player.speak(text, self._target_lang, "main_tgt")

    def _on_speaking_changed(self, slot_id: str, is_speaking: bool) -> None:
        if slot_id == "main_src":
            _set_speak_button_state(self._src_speak_btn, is_speaking)
        elif slot_id == "main_tgt":
            _set_speak_button_state(self._tgt_speak_btn, is_speaking)

    def _on_voice_error(self, message: str) -> None:
        self._latency_lbl.setText(message)

    def _clear_all(self) -> None:
        if self._voice_player is not None and self._voice_player.active_slot in ("main_src", "main_tgt"):
            self._voice_player.stop()
        self._suppress_edit_signal = True
        self._src_edit.clear()
        self._tgt_view.clear()
        self._suppress_edit_signal = False
        self._sync_target_placeholder()
        self._update_char_count()
        self._latency_lbl.setText("")
        self._update_lang_ui()
        self._src_edit.setFocus()

    def _copy_translation(self) -> None:
        text = self._tgt_view.toPlainText().strip()
        if not text:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        self._copy_btn.setText("Copied ✓")
        self._copy_btn.setStyleSheet(
            "QPushButton { background-color: #8FB894; color: #182A20; border: none; "
            "border-radius: 11px; padding: 7px 18px; font-size: 12.5px; font-weight: 700; }"
        )
        self._copy_reset_timer.start()

    def _reset_copy_btn(self) -> None:
        self._copy_btn.setText("Copy")
        self._copy_btn.setStyleSheet("")

    def _refresh_history_list(self) -> None:
        self._history_list.clear()
        for entry in self._history:
            direction = "EN → AR" if entry.source_lang == "en" else "AR → EN"
            src_short = entry.source_text.replace("\n", " ")[:38]
            tgt_short = entry.translated_text.replace("\n", " ")[:38]
            item = QListWidgetItem(f"{direction}\n{src_short}\n→ {tgt_short}")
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
    sig_update_result = pyqtSignal(object, bool)

    def __init__(
        self,
        translator: OfflineTranslator,
        on_toggle_auto_popup: Callable[[bool], None],
        on_quit: Callable[[], None],
        on_sync_now: Callable[[], None] | None = None,
        on_restart_for_update: Callable[[bool], None] | None = None,
        startup_enabled: bool = False,
        on_toggle_startup: Callable[[bool], bool] | None = None,
        auto_popup_enabled: bool = True,
        browsers_enabled: bool = True,
        on_toggle_browsers: Callable[[bool], None] | None = None,
        google_translate_enabled: bool = False,
        on_toggle_google_translate: Callable[[bool], None] | None = None,
        voice_player: VoicePlayer | None = None,
        edge_bar_enabled: bool = True,
        on_toggle_edge_bar: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__()
        self._translator = translator
        self._on_toggle_auto_popup = on_toggle_auto_popup
        self._on_quit = on_quit
        self._on_sync_now = on_sync_now
        self._on_restart_for_update = on_restart_for_update
        self._startup_enabled = startup_enabled
        self._on_toggle_startup = on_toggle_startup
        self._auto_popup_enabled = auto_popup_enabled
        self._browsers_enabled = browsers_enabled
        self._on_toggle_browsers = on_toggle_browsers
        self._google_translate_enabled = google_translate_enabled
        self._on_toggle_google_translate = on_toggle_google_translate
        self._voice_player = voice_player
        self._edge_bar_enabled = edge_bar_enabled
        self._on_toggle_edge_bar = on_toggle_edge_bar
        self._icon = create_app_icon(64)

        self.main_window = MainWindow(translator, self._icon, voice_player=voice_player)
        self.main_window.set_auto_popup_checked(auto_popup_enabled)
        self.main_window.set_browsers_checked(browsers_enabled)
        self.main_window.set_google_translate_checked(google_translate_enabled)
        self.main_window.set_edge_bar_checked(edge_bar_enabled)
        self.floating_btn = FloatingTranslateButton()
        self.popup = TranslatorPopup(translator, voice_player=voice_player)
        self.edge_bar = EdgeHandleBar()
        self.edge_bar.clicked.connect(self._on_edge_bar_clicked)

        self.main_window.auto_popup_toggled.connect(self._set_auto_popup_from_ui)
        self.main_window.browsers_toggled.connect(self._set_browsers_from_ui)
        self.main_window.google_translate_toggled.connect(self._set_google_from_ui)
        self.main_window.edge_bar_toggled.connect(self._set_edge_bar_from_ui)
        self.main_window.sync_requested.connect(self._handle_sync_now)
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
        self.sig_update_result.connect(self._handle_update_result)

        self._setup_tray()
        self._apply_edge_bar_visibility(edge_bar_enabled)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._icon)
        self.tray.setToolTip(f"Private Translator ({self._translator.engine_label} · EN ⇄ AR)")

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
        self._auto_action.setChecked(self._auto_popup_enabled)
        self._auto_action.toggled.connect(self._set_auto_popup_from_tray)
        menu.addAction(self._auto_action)

        self._browsers_action = QAction("Enable in Web Browsers", menu)
        self._browsers_action.setCheckable(True)
        self._browsers_action.setChecked(self._browsers_enabled)
        self._browsers_action.toggled.connect(self._set_browsers_from_tray)
        menu.addAction(self._browsers_action)

        self._google_action = QAction("Use Google Translate (when online)", menu)
        self._google_action.setCheckable(True)
        self._google_action.setChecked(self._google_translate_enabled)
        self._google_action.toggled.connect(self._set_google_from_tray)
        menu.addAction(self._google_action)

        self._edge_bar_action = QAction("Show Bottom-Right Edge Bar", menu)
        self._edge_bar_action.setCheckable(True)
        self._edge_bar_action.setChecked(self._edge_bar_enabled)
        self._edge_bar_action.toggled.connect(self._set_edge_bar_from_tray)
        menu.addAction(self._edge_bar_action)

        self._startup_action = QAction("Run on Windows Startup", menu)
        self._startup_action.setCheckable(True)
        self._startup_action.setChecked(self._startup_enabled)
        self._startup_action.toggled.connect(self._handle_toggle_startup)
        menu.addAction(self._startup_action)

        sync_now_action = QAction("Pull Updates from GitHub", menu)
        sync_now_action.triggered.connect(self._handle_sync_now)
        menu.addAction(sync_now_action)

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

    def _set_browsers_from_ui(self, enabled: bool) -> None:
        self._browsers_action.blockSignals(True)
        self._browsers_action.setChecked(enabled)
        self._browsers_action.blockSignals(False)
        if self._on_toggle_browsers is not None:
            self._on_toggle_browsers(enabled)

    def _set_browsers_from_tray(self, enabled: bool) -> None:
        self.main_window.set_browsers_checked(enabled)
        if self._on_toggle_browsers is not None:
            self._on_toggle_browsers(enabled)

    def _set_google_from_ui(self, enabled: bool) -> None:
        self._google_translate_enabled = enabled
        self._google_action.blockSignals(True)
        self._google_action.setChecked(enabled)
        self._google_action.blockSignals(False)
        if self._on_toggle_google_translate is not None:
            self._on_toggle_google_translate(enabled)
        self.tray.setToolTip(f"Private Translator ({self._translator.engine_label} · EN ⇄ AR)")

    def _set_google_from_tray(self, enabled: bool) -> None:
        self._google_translate_enabled = enabled
        if self._on_toggle_google_translate is not None:
            self._on_toggle_google_translate(enabled)
        self.main_window.set_google_translate_checked(enabled)
        self.tray.setToolTip(f"Private Translator ({self._translator.engine_label} · EN ⇄ AR)")

    def _apply_edge_bar_visibility(self, enabled: bool) -> None:
        if enabled:
            self.edge_bar.reposition()
            self.edge_bar.show()
            self.edge_bar.raise_()
        else:
            self.edge_bar.hide()

    def _set_edge_bar_from_ui(self, enabled: bool) -> None:
        self._edge_bar_enabled = enabled
        self._edge_bar_action.blockSignals(True)
        self._edge_bar_action.setChecked(enabled)
        self._edge_bar_action.blockSignals(False)
        self._apply_edge_bar_visibility(enabled)
        if self._on_toggle_edge_bar is not None:
            self._on_toggle_edge_bar(enabled)

    def _set_edge_bar_from_tray(self, enabled: bool) -> None:
        self._edge_bar_enabled = enabled
        self.main_window.set_edge_bar_checked(enabled)
        self._apply_edge_bar_visibility(enabled)
        if self._on_toggle_edge_bar is not None:
            self._on_toggle_edge_bar(enabled)

    def _on_edge_bar_clicked(self) -> None:
        self.floating_btn.hide()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            anchor = QPoint(avail.right() - 18, avail.bottom() - 14)
        else:
            anchor = QCursor.pos()
        self.popup.open_with_text(None, anchor, force_clear=True)

    def _handle_quit(self) -> None:
        self.edge_bar.hide()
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

    def _handle_sync_now(self) -> None:
        if self._on_sync_now is not None:
            self.main_window.set_sync_status("Checking GitHub...", busy=True)
            self._on_sync_now()

    def _handle_update_result(self, result: object, is_manual: bool) -> None:
        status = getattr(result, "status", "error")
        msg = getattr(result, "message", "")

        if status == "updated":
            self.main_window.set_sync_status("Updated! Restarting...", busy=True)
            self.tray.showMessage(
                "Private Translator Updated",
                f"{msg}\nRestarting automatically...",
                self._icon,
                2500,
            )
            was_minimized = not self.main_window.isVisible()
            if self._on_restart_for_update is not None:
                QTimer.singleShot(800, lambda: self._on_restart_for_update(was_minimized))
            return

        if is_manual:
            if status == "up_to_date":
                self.main_window.set_sync_status("Up to date ✓", busy=False)
                if not self.main_window.isVisible():
                    self.tray.showMessage("Private Translator", "Already up to date with GitHub.", self._icon, 2000)
            else:
                self.main_window.set_sync_status(msg or "Sync skipped", busy=False)
                if not self.main_window.isVisible():
                    self.tray.showMessage("Private Translator Sync", msg, self._icon, 3000)
        else:
            self.main_window.set_sync_status("Sync latest changes from GitHub repo", busy=False)
            # Keep background checks silent unless dirty warning needs attention
            if status == "dirty":
                self.tray.showMessage("Private Translator Sync", msg, self._icon, 3500)

    def _handle_toggle_startup(self, checked: bool) -> None:
        if self._on_toggle_startup is None:
            return
        ok = self._on_toggle_startup(checked)
        if not ok:
            self._startup_action.blockSignals(True)
            self._startup_action.setChecked(not checked)
            self._startup_action.blockSignals(False)

    def _handle_models_loaded(self, msg: str, ready: bool) -> None:
        label = self._translator.engine_label if ready else "Model Warning"
        self.main_window.set_engine_status(label, ready=ready)
        self.tray.setToolTip(f"Private Translator ({label} · EN ⇄ AR)")
        if not self.main_window.isVisible():
            self.tray.showMessage("Private Translator Ready", msg, self._icon, 2500)
