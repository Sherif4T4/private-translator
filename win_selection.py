"""Windows system-wide text selection detector, clipboard capture, and global hotkey.

Uses native Win32 SetWindowsHookExW (WH_MOUSE_LL) and RegisterHotKey instead of
pynput so that:
1. WM_MOUSEMOVE is never processed in Python (zero GIL contention on mouse move).
2. The WH_MOUSE_LL callback only enqueues click coordinates in microseconds,
   preventing Windows LowLevelHooksTimeout silent hook eviction.
3. A lightweight self-healing timer + power/session resume listener refreshes the
   mouse hook automatically so selection popup keeps working indefinitely.
4. Ctrl+Alt+T uses native RegisterHotKey (never evicted by Windows).
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import queue
import threading
import time
from ctypes import wintypes
from typing import Callable

logger = logging.getLogger("private_translator.selection")

# Win32 constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

BROWSER_EXECUTABLES = frozenset(
    {
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "brave.exe",
        "opera.exe",
        "opera_gx.exe",
        "vivaldi.exe",
        "arc.exe",
        "waterfox.exe",
        "librewolf.exe",
        "zen.exe",
        "thorium.exe",
        "floorp.exe",
        "chromium.exe",
        "iexplore.exe",
        "safari.exe",
        "yandex.exe",
        "browser.exe",
        "duckduckgo.exe",
        "whale.exe",
        "comet.exe",
        "dia.exe",
        "tor.exe",
    }
)

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_LBUTTON = 0x01
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_C = 0x43
VK_T = 0x54

WH_MOUSE_LL = 14
LLMHF_INJECTED = 0x00000001

WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_APP = 0x8000
WM_STOP_WATCHER = WM_APP + 1
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
WM_HOTKEY = 0x0312
WM_POWERBROADCAST = 0x0218
WM_WTSSESSION_CHANGE = 0x02B1

PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000

HOTKEY_ID = 1
REHOOK_TIMER_ID = 1
REHOOK_INTERVAL_MS = 45_000

_INTERESTING_MOUSE_MSGS = frozenset(
    (WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_MBUTTONDOWN)
)

LRESULT = ctypes.c_ssize_t

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    wtsapi32 = ctypes.windll.wtsapi32
except Exception:
    wtsapi32 = None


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


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


_HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
_WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HCURSOR),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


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
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT

user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wintypes.BOOL
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL

kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL


def get_cursor_pos() -> tuple[int, int]:
    """Return current cursor position in screen coordinates."""
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 0, 0


def is_own_foreground_window() -> bool:
    """Return True if the currently focused Windows window belongs to this process."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def get_foreground_process_name() -> str | None:
    """Return lowercase executable filename (e.g. 'chrome.exe') of the active window."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return None
    try:
        buf_len = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(buf_len.value)
        if not kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(buf_len)):
            return None
        full_path = buf.value
        if not full_path:
            return None
        return os.path.basename(full_path).lower()
    finally:
        kernel32.CloseHandle(hproc)


def is_browser_foreground_window() -> bool:
    """Return True if the currently focused Windows window belongs to a web browser."""
    proc_name = get_foreground_process_name()
    return proc_name in BROWSER_EXECUTABLES if proc_name else False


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


def _open_clipboard_retry(retries: int = 12, delay: float = 0.015) -> bool:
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


def _send_ctrl_c() -> int:
    """Send Ctrl+C via Win32 SendInput and return number of events inserted."""
    scan_ctrl = user32.MapVirtualKeyW(VK_CONTROL, 0)
    scan_c = user32.MapVirtualKeyW(VK_C, 0)
    inputs = (_INPUT * 4)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].union.ki = _KEYBDINPUT(VK_CONTROL, scan_ctrl, 0, 0, 0)
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].union.ki = _KEYBDINPUT(VK_C, scan_c, 0, 0, 0)
    inputs[2].type = INPUT_KEYBOARD
    inputs[2].union.ki = _KEYBDINPUT(VK_C, scan_c, KEYEVENTF_KEYUP, 0, 0)
    inputs[3].type = INPUT_KEYBOARD
    inputs[3].union.ki = _KEYBDINPUT(VK_CONTROL, scan_ctrl, KEYEVENTF_KEYUP, 0, 0)

    return int(user32.SendInput(4, inputs, ctypes.sizeof(_INPUT)))


def _wait_modifiers_released(timeout: float = 0.8) -> None:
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
            _wait_modifiers_released(timeout=0.8)

        prev_text = get_clipboard_text()
        seq_before = user32.GetClipboardSequenceNumber()

        _send_ctrl_c()

        # Wait up to 400ms for slower apps (Electron, browsers, PDF readers) to update clipboard
        changed = False
        deadline = time.monotonic() + 0.40
        while time.monotonic() < deadline:
            if user32.GetClipboardSequenceNumber() != seq_before:
                changed = True
                break
            time.sleep(0.012)

        if not changed:
            return None

        time.sleep(0.015)
        captured = get_clipboard_text()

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
        self.browsers_enabled: bool = True

        self._press_pos: tuple[int, int] | None = None
        self._press_time: float = 0.0
        self._press_in_own_ui: bool = False
        self._last_click_pos: tuple[int, int] | None = None
        self._last_click_time: float = 0.0

        self._event_queue: queue.SimpleQueue[tuple[int, int, int, float] | None] = queue.SimpleQueue()
        self._debounce_timer: threading.Timer | None = None
        self._timer_lock = threading.Lock()

        self._hook_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._ready_event = threading.Event()
        self._stop_event = threading.Event()

        self._hwnd: int | None = None
        self._mouse_hook: int | None = None
        self._hotkey_registered: bool = False
        self._wts_registered: bool = False

        # Keep strong references to ctypes callbacks so GC never collects them
        self._hook_proc_ref = _HOOKPROC(self._low_level_mouse_proc)
        self._wnd_proc_ref = _WNDPROC(self._wnd_proc)

    def start(self) -> None:
        self._stop_event.clear()
        self._ready_event.clear()

        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            name="SelectionWorker",
            daemon=True,
        )
        self._worker_thread.start()

        self._hook_thread = threading.Thread(
            target=self._win32_message_loop,
            name="SelectionHookLoop",
            daemon=True,
        )
        self._hook_thread.start()
        self._ready_event.wait(timeout=3.0)

    def stop(self) -> None:
        self._stop_event.set()
        with self._timer_lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
                self._debounce_timer = None

        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_STOP_WATCHER, 0, 0)

        self._event_queue.put(None)

        if self._hook_thread is not None and self._hook_thread.is_alive():
            self._hook_thread.join(timeout=1.5)
        self._hook_thread = None

        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=1.5)
        self._worker_thread = None

    def _low_level_mouse_proc(self, nCode: int, wParam: int, lParam: int) -> int:
        # Must return in microseconds so Windows never evicts WH_MOUSE_LL.
        if nCode >= 0 and wParam in _INTERESTING_MOUSE_MSGS and lParam:
            try:
                info = ctypes.cast(lParam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                if not (info.flags & LLMHF_INJECTED):
                    self._event_queue.put_nowait(
                        (int(wParam), int(info.pt.x), int(info.pt.y), time.monotonic())
                    )
            except Exception:
                pass
        return user32.CallNextHookEx(None, nCode, wParam, lParam)

    def _install_mouse_hook(self) -> None:
        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None
        hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc_ref, None, 0)
        if hook:
            self._mouse_hook = hook
        else:
            logger.warning("SetWindowsHookExW(WH_MOUSE_LL) failed with error=%s", kernel32.GetLastError())

    def _uninstall_mouse_hook(self) -> None:
        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None

    def _ensure_hotkey(self, hwnd: int) -> None:
        if self._hotkey_registered:
            return
        ok = user32.RegisterHotKey(hwnd, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_T)
        if not ok:
            ok = user32.RegisterHotKey(hwnd, HOTKEY_ID, MOD_CONTROL | MOD_ALT, VK_T)
        self._hotkey_registered = bool(ok)
        if not ok:
            logger.warning("RegisterHotKey(Ctrl+Alt+T) failed")

    def _wnd_proc(self, hwnd: int, msg: int, wParam: int, lParam: int) -> int:
        if msg == WM_HOTKEY and wParam == HOTKEY_ID:
            x, y = get_cursor_pos()
            self._event_queue.put_nowait((WM_HOTKEY, x, y, time.monotonic()))
            return 0

        if msg == WM_TIMER and wParam == REHOOK_TIMER_ID:
            # Self-heal WH_MOUSE_LL periodically when idle (left button not held).
            if not _is_key_down(VK_LBUTTON):
                self._install_mouse_hook()
            self._ensure_hotkey(hwnd)
            return 0

        if msg == WM_POWERBROADCAST and wParam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
            logger.info("Power resume detected; refreshing selection hook")
            self._install_mouse_hook()
            self._ensure_hotkey(hwnd)
            return 1

        if msg == WM_WTSSESSION_CHANGE and wParam == WTS_SESSION_UNLOCK:
            logger.info("Session unlock detected; refreshing selection hook")
            self._install_mouse_hook()
            self._ensure_hotkey(hwnd)
            return 0

        if msg == WM_STOP_WATCHER:
            user32.DestroyWindow(hwnd)
            return 0

        if msg == WM_DESTROY:
            user32.KillTimer(hwnd, REHOOK_TIMER_ID)
            if self._hotkey_registered:
                user32.UnregisterHotKey(hwnd, HOTKEY_ID)
                self._hotkey_registered = False
            if self._wts_registered and wtsapi32 is not None:
                try:
                    wtsapi32.WTSUnRegisterSessionNotification(hwnd)
                except Exception:
                    pass
                self._wts_registered = False
            self._uninstall_mouse_hook()
            user32.PostQuitMessage(0)
            return 0

        return user32.DefWindowProcW(hwnd, msg, wParam, lParam)

    def _win32_message_loop(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"PrivateTranslatorWatcher_{os.getpid()}_{id(self)}"

        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = self._wnd_proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        atom = user32.RegisterClassExW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0,
            class_name if atom else "STATIC",
            "PrivateTranslatorHookWindow",
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            hinst,
            None,
        )
        self._hwnd = hwnd

        if hwnd:
            self._ensure_hotkey(hwnd)
            user32.SetTimer(hwnd, REHOOK_TIMER_ID, REHOOK_INTERVAL_MS, None)
            if wtsapi32 is not None:
                try:
                    self._wts_registered = bool(
                        wtsapi32.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION)
                    )
                except Exception:
                    self._wts_registered = False

        self._install_mouse_hook()
        logger.info(
            "SelectionWatcher started (mouse_hook=%s, hotkey=%s)",
            bool(self._mouse_hook),
            self._hotkey_registered,
        )
        self._ready_event.set()

        msg = wintypes.MSG()
        while not self._stop_event.is_set():
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self._uninstall_mouse_hook()
        self._hwnd = None

    def _worker_loop(self) -> None:
        while True:
            item = self._event_queue.get()
            if item is None:
                break
            msg_id, x, y, ts = item
            try:
                if msg_id == WM_HOTKEY:
                    self._handle_hotkey(x, y)
                elif msg_id in (WM_RBUTTONDOWN, WM_MBUTTONDOWN):
                    if not self._is_point_in_own_ui(x, y):
                        self._on_outside_click(x, y)
                elif msg_id == WM_LBUTTONDOWN:
                    self._handle_lbutton_down(x, y, ts)
                elif msg_id == WM_LBUTTONUP:
                    self._handle_lbutton_up(x, y, ts)
            except Exception:
                logger.exception("Error processing selection watcher event %s", msg_id)

    def _handle_lbutton_down(self, x: int, y: int, ts: float) -> None:
        in_own_ui = self._is_point_in_own_ui(x, y)
        self._press_in_own_ui = in_own_ui
        if not in_own_ui:
            self._on_outside_click(x, y)
        self._press_pos = (x, y)
        self._press_time = ts

    def _handle_lbutton_up(self, x: int, y: int, ts: float) -> None:
        if not self.auto_popup_enabled:
            return
        if self._press_pos is None or self._press_in_own_ui:
            return
        if self._is_point_in_own_ui(x, y) or is_own_foreground_window():
            return
        if not self.browsers_enabled and is_browser_foreground_window():
            return
        if (
            _is_key_down(VK_CONTROL)
            or _is_key_down(VK_MENU)
            or _is_key_down(VK_LWIN)
            or _is_key_down(VK_RWIN)
        ):
            return

        px, py = self._press_pos
        dist = math.hypot(x - px, y - py)
        duration = ts - self._press_time

        is_drag = dist >= 10.0 and duration < 6.0
        is_double_click = False
        if not is_drag and self._last_click_pos is not None:
            lpx, lpy = self._last_click_pos
            if (ts - self._last_click_time) <= 0.45 and math.hypot(x - lpx, y - lpy) <= 8.0:
                is_double_click = True

        self._last_click_pos = (x, y)
        self._last_click_time = ts

        if is_drag or is_double_click:
            self._schedule_capture(x, y, delay=0.09 if is_double_click else 0.06)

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
        if not self.browsers_enabled and is_browser_foreground_window():
            return
        text = capture_selected_text(wait_for_modifiers=False)
        if text:
            self._on_text_selected(text, x, y)

    def _handle_hotkey(self, x: int, y: int) -> None:
        threading.Thread(
            target=self._run_hotkey_capture,
            args=(x, y),
            daemon=True,
        ).start()

    def _run_hotkey_capture(self, x: int, y: int) -> None:
        if not self.browsers_enabled and is_browser_foreground_window():
            return
        text = None
        if not is_own_foreground_window():
            text = capture_selected_text(wait_for_modifiers=True)
        self._on_hotkey_triggered(text, x, y)
