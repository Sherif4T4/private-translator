"""Main entry point for Private Translator (Offline English <-> Arabic)."""

from __future__ import annotations

import ctypes
import sys
import threading
import time

from PyQt6.QtCore import QTimer
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMessageBox

from translator_engine import OfflineTranslator
from ui import TranslatorController, create_app_icon
from updater import check_and_apply_updates, spawn_restarted_app
from win_selection import SelectionWatcher, is_point_in_own_process

IPC_SERVER_NAME = "PrivateTranslatorEnArSingleInstancePipe"
AUTO_SYNC_INTERVAL_MS = 2 * 60 * 1000  # Check GitHub repo every 2 minutes


def set_windows_app_id() -> None:
    """Assign an explicit AppUserModelID so Windows taskbar uses our custom app icon."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "PrivateTranslator.OfflineEnAr.1"
        )
    except Exception:
        pass


def notify_existing_instance(wait_if_restarting: bool = False) -> bool:
    """If an instance is already running, ask it to show its main window and return True."""
    if wait_if_restarting:
        # Brief wait while the previous process releases the IPC pipe during self-restart
        for _ in range(15):
            sock = QLocalSocket()
            sock.connectToServer(IPC_SERVER_NAME)
            if not sock.waitForConnected(100):
                return False
            sock.disconnectFromServer()
            time.sleep(0.1)
        return False

    socket = QLocalSocket()
    socket.connectToServer(IPC_SERVER_NAME)
    if socket.waitForConnected(250):
        socket.write(b"SHOW")
        socket.flush()
        socket.waitForBytesWritten(250)
        socket.disconnectFromServer()
        return True
    return False


def start_ipc_server(on_show_requested) -> QLocalServer:
    """Listen for secondary launches so double-clicking the desktop icon reopens the window."""
    QLocalServer.removeServer(IPC_SERVER_NAME)
    server = QLocalServer()
    server.listen(IPC_SERVER_NAME)

    def handle_connection() -> None:
        while server.hasPendingConnections():
            client = server.nextPendingConnection()
            if client is None:
                continue
            client.waitForReadyRead(200)
            data = bytes(client.readAll())
            client.disconnectFromServer()
            client.deleteLater()
            if b"SHOW" in data:
                on_show_requested()

    server.newConnection.connect(handle_connection)
    return server


def main() -> int:
    set_windows_app_id()

    is_restarted = "--restarted" in sys.argv
    start_minimized = "--minimized" in sys.argv

    app = QApplication(sys.argv)
    app.setApplicationName("Private Translator")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(create_app_icon(64))

    # If already running, bring existing main window to front instead of opening a duplicate
    if notify_existing_instance(wait_if_restarting=is_restarted):
        return 0

    translator = OfflineTranslator()
    if not translator.models_available():
        QMessageBox.critical(
            None,
            "Offline Models Missing",
            "Offline English <-> Arabic models were not found.\n\n"
            "Please run download_models.py once to download them.",
        )
        return 1

    watcher_ref: list[SelectionWatcher] = []
    server_ref: list[QLocalServer] = []
    auto_sync_enabled = [True]

    def on_toggle_auto_popup(enabled: bool) -> None:
        if watcher_ref:
            watcher_ref[0].auto_popup_enabled = enabled

    def on_toggle_auto_sync(enabled: bool) -> None:
        auto_sync_enabled[0] = enabled

    def _cleanup_resources() -> None:
        if watcher_ref:
            watcher_ref[0].stop()
        if server_ref:
            server_ref[0].close()
            QLocalServer.removeServer(IPC_SERVER_NAME)

    def on_quit() -> None:
        _cleanup_resources()
        app.quit()

    def on_restart_for_update(was_minimized: bool) -> None:
        controller.main_window.prepare_for_quit()
        controller.tray.hide()
        _cleanup_resources()
        spawn_restarted_app(minimized=was_minimized)
        app.quit()

    def run_repo_sync(is_manual: bool) -> None:
        if not is_manual and not auto_sync_enabled[0]:
            return

        def worker() -> None:
            result = check_and_apply_updates()
            controller.sig_update_result.emit(result, is_manual)

        threading.Thread(target=worker, daemon=True).start()

    controller = TranslatorController(
        translator=translator,
        on_toggle_auto_popup=on_toggle_auto_popup,
        on_quit=on_quit,
        on_sync_now=lambda: run_repo_sync(is_manual=True),
        on_toggle_auto_sync=on_toggle_auto_sync,
        on_restart_for_update=on_restart_for_update,
    )

    server = start_ipc_server(lambda: controller.sig_activate_main.emit())
    server_ref.append(server)

    watcher = SelectionWatcher(
        on_text_selected=lambda text, _x, _y: controller.sig_text_selected.emit(text),
        on_hotkey_triggered=lambda text, _x, _y: controller.sig_hotkey.emit(text),
        on_outside_click=lambda _x, _y: controller.sig_outside_click.emit(),
        is_point_in_own_ui=is_point_in_own_process,
    )
    watcher_ref.append(watcher)
    watcher.start()

    # Open the desktop interface immediately unless launched with --minimized
    if not start_minimized:
        controller.show_main_window()

    def preload_worker() -> None:
        try:
            translator.preload()
            controller.sig_models_loaded.emit(
                "Select any text or press Ctrl+Alt+T to translate offline (EN ⇄ AR).",
                True,
            )
        except Exception as exc:
            controller.sig_models_loaded.emit(f"Model preload warning: {exc}", False)

    threading.Thread(target=preload_worker, daemon=True).start()

    # Automatic GitHub repo sync: check shortly after startup + periodically every 2 minutes
    if not is_restarted:
        QTimer.singleShot(3000, lambda: run_repo_sync(is_manual=False))

    sync_timer = QTimer()
    sync_timer.setInterval(AUTO_SYNC_INTERVAL_MS)
    sync_timer.timeout.connect(lambda: run_repo_sync(is_manual=False))
    sync_timer.start()

    exit_code = app.exec()
    _cleanup_resources()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
