"""Windows system-wide text selection detector, clipboard capture, and global hotkey."""

from __future__ import annotations

import ctypes
import math
import os
import threading
import time
from ctypes import wintypes
from typing import Callable

from pynput import keyboard, mouse

# Win32 constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_C = 0x43

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Set proper argtypes/restypes for 64-bit Windows safety
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
user32.GetClipboardSequenceNumber.argtypes = []
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("ki", _KEYBDINPUT),
        ("mi", _MOUSEINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT


def is_own_foreground_window() -> bool:
    """Return True if the currently focused Windows window belongs to this process."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def is_point_in_own_process(x: int, y: int) -> bool:
    """Return True if the physical screen point (x, y) lies over a window of this process."""
    hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def _is_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _open_clipboard_retry(retries: int = 8, delay: float = 0.015) -> bool:
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def get_clipboard_text() -> str | None:
    """Safely read Unicode text from the Windows clipboard."""
    if not _open_clipboard_retry():
        return None
    try:
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Safely write Unicode text to the Windows clipboard."""
    encoded = (text + "\0").encode("utf-16-le")
    if not _open_clipboard_retry():
        return False
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            return False
        return True
    finally:
        user32.CloseClipboard()


def _send_ctrl_c() -> None:
    """Send Ctrl+C via Win32 SendInput."""
    inputs = (_INPUT * 4)()
    # Ctrl down
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki = _KEYBDINPUT(VK_CONTROL, 0, 0, 0, 0)
    # C down
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].union.ki = _KEYBDINPUT(VK_C, 0, 0, 0, 0)
    # C up
    inputs[2].type = INPUT_KEYBOARD
    inputs[2].union.ki = _KEYBDINPUT(VK_C, 0, KEYEVENTF_KEYUP, 0, 0)
    # Ctrl up
    inputs[3].type = INPUT_KEYBOARD
    inputs[3].union.ki = _KEYBDINPUT(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0, 0)

    user32.SendInput(4, inputs, ctypes.sizeof(_INPUT))


def _wait_modifiers_released(timeout: float = 0.5) -> None:
    """Wait briefly for Alt/Shift/Win/Ctrl keys to be released (useful after hotkeys)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not (
            _is_key_down(VK_MENU)
            or _is_key_down(VK_SHIFT)
            or _is_key_down(VK_LWIN)
            or _is_key_down(VK_RWIN)
            or _is_key_down(VK_CONTROL)
        ):
            return
        time.sleep(0.015)


_capture_lock = threading.Lock()


def capture_selected_text(wait_for_modifiers: bool = False, max_chars: int = 5000) -> str | None:
    """
    Capture currently selected text in the active Windows application
    by simulating Ctrl+C and checking GetClipboardSequenceNumber.
    Restores the user's previous clipboard text afterwards.
    """
    if not _capture_lock.acquire(blocking=False):
        return None
    try:
        if wait_for_modifiers:
            _wait_modifiers_released(timeout=0.55)

        prev_text = get_clipboard_text()
        seq_before = user32.GetClipboardSequenceNumber()

        _send_ctrl_c()

        # Wait up to 220ms for the target app to update the clipboard
        changed = False
        deadline = time.monotonic() + 0.22
        while time.monotonic() < deadline:
            if user32.GetClipboardSequenceNumber() != seq_before:
                changed = True
                break
            time.sleep(0.015)

        if not changed:
            return None

        # Tiny pause so app finishes writing clipboard payload
        time.sleep(0.015)
        captured = get_clipboard_text()

        # Restore previous clipboard text if there was any
        if prev_text is not None:
            set_clipboard_text(prev_text)

        if not captured:
            return None
        cleaned = captured.strip()
        if not cleaned:
            return None
        if len(cleaned) > max_chars:
            cleaned = cleaned[:max_chars]
        return cleaned
    finally:
        _capture_lock.release()


class SelectionWatcher:
    """
    Listens globally for:
    1. Text selection via mouse drag or double-click -> invokes on_text_selected(text, x, y)
    2. Global hotkey Ctrl+Alt+T -> invokes on_hotkey_triggered(text, x, y)
    3. Mouse click outside own app -> invokes on_outside_click(x, y)
    """

    def __init__(
        self,
        on_text_selected: Callable[[str, int, int], None],
        on_hotkey_triggered: Callable[[str | None, int, int], None],
        on_outside_click: Callable[[int, int], None],
        is_point_in_own_ui: Callable[[int, int], bool],
    ) -> None:
        self._on_text_selected = on_text_selected
        self._on_hotkey_triggered = on_hotkey_triggered
        self._on_outside_click = on_outside_click
        self._is_point_in_own_ui = is_point_in_own_ui

        self.auto_popup_enabled: bool = True

        self._press_pos: tuple[int, int] | None = None
        self._press_time: float = 0.0
        self._last_click_pos: tuple[int, int] | None = None
        self._last_click_time: float = 0.0
        self._cursor_pos: tuple[int, int] = (0, 0)

        self._mouse_listener: mouse.Listener | None = None
        self._hotkey_listener: keyboard.GlobalHotKeys | None = None
        self._debounce_timer: threading.Timer | None = None
        self._timer_lock = threading.Lock()

    def start(self) -> None:
        self._mouse_listener = mouse.Listener(
            on_click=self._handle_click,
            on_move=self._handle_move,
        )
        self._mouse_listener.daemon = True
        self._mouse_listener.start()

        self._hotkey_listener = keyboard.GlobalHotKeys(
            {
                "<ctrl>+<alt>+t": self._handle_hotkey,
            }
        )
        self._hotkey_listener.daemon = True
        self._hotkey_listener.start()

    def stop(self) -> None:
        with self._timer_lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
                self._debounce_timer = None
        if self._mouse_listener is not None:
            self._mouse_listener.stop()
            self._mouse_listener = None
        if self._hotkey_listener is not None:
            self._hotkey_listener.stop()
            self._hotkey_listener = None

    def _handle_move(self, x: int, y: int) -> None:
        self._cursor_pos = (int(x), int(y))

    def _handle_click(self, x: int, y: int, button: mouse.Button, pressed: bool) -> None:
        ix, iy = int(x), int(y)
        self._cursor_pos = (ix, iy)

        if button != mouse.Button.left:
            if pressed and not self._is_point_in_own_ui(ix, iy):
                self._on_outside_click(ix, iy)
            return

        if pressed:
            if not self._is_point_in_own_ui(ix, iy):
                self._on_outside_click(ix, iy)
            self._press_pos = (ix, iy)
            self._press_time = time.monotonic()
            return

        # Left mouse button released
        if not self.auto_popup_enabled:
            return
        if self._press_pos is None:
            return
        if self._is_point_in_own_ui(ix, iy) or is_own_foreground_window():
            return
        # Ignore if Ctrl/Alt/Win is held (not a normal text selection)
        if _is_key_down(VK_CONTROL) or _is_key_down(VK_MENU) or _is_key_down(VK_LWIN) or _is_key_down(VK_RWIN):
            return

        px, py = self._press_pos
        dist = math.hypot(ix - px, iy - py)
        now = time.monotonic()
        duration = now - self._press_time

        is_drag = dist >= 10.0 and duration < 6.0
        is_double_click = False
        if not is_drag and self._last_click_pos is not None:
            lpx, lpy = self._last_click_pos
            if (now - self._last_click_time) <= 0.45 and math.hypot(ix - lpx, iy - lpy) <= 8.0:
                is_double_click = True

        self._last_click_pos = (ix, iy)
        self._last_click_time = now

        if is_drag or is_double_click:
            self._schedule_capture(ix, iy, delay=0.09 if is_double_click else 0.06)

    def _schedule_capture(self, x: int, y: int, delay: float) -> None:
        with self._timer_lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
            self._debounce_timer = threading.Timer(delay, self._run_selection_capture, args=(x, y))
            self._debounce_timer.daemon = True
            self._debounce_timer.start()

    def _run_selection_capture(self, x: int, y: int) -> None:
        if is_own_foreground_window():
            return
        text = capture_selected_text(wait_for_modifiers=False)
        if text:
            self._on_text_selected(text, x, y)

    def _handle_hotkey(self) -> None:
        x, y = self._cursor_pos
        threading.Thread(
            target=self._run_hotkey_capture,
            args=(x, y),
            daemon=True,
        ).start()

    def _run_hotkey_capture(self, x: int, y: int) -> None:
        text = None
        if not is_own_foreground_window():
            text = capture_selected_text(wait_for_modifiers=True)
        self._on_hotkey_triggered(text, x, y)
