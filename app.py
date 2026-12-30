"""Main entry point for Private Translator (100% Offline English <-> Arabic)."""

from __future__ import annotations

import ctypes
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
import time

from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication, QMessageBox

from settings import load_settings, save_settings
from startup_manager import is_startup_enabled, set_startup_enabled
from translator_engine import OfflineTranslator
from tts_engine import VoicePlayer
from ui import TranslatorController, create_app_icon
from updater import check_and_apply_updates, spawn_restarted_app
from win_selection import SelectionWatcher, is_point_in_own_process

IPC_SERVER_NAME = "PrivateTranslatorEnArSingleInstancePipe"


def configure_logging() -> logging.Logger:
    """Configure local rotating diagnostic logs (never logs user text)."""
    log_root = Path(os.environ.get("LOCALAPPDATA") or Path(__file__).resolve().parent) / "PrivateTranslator"
    log_root.mkdir(parents=True, exist_ok=True)
    log_file = log_root / "app.log"

    root_logger = logging.getLogger("private_translator")
    root_logger.setLevel(logging.INFO)
    if not root_logger.handlers:
        handler = RotatingFileHandler(
            log_file,
            maxBytes=262_144,
            backupCount=1,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        root_logger.addHandler(handler)

    def _sys_excepthook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        root_logger.critical("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))

    def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is not SystemExit:
            root_logger.error(
                "Unhandled thread exception in %s",
                args.thread.name if args.thread else "unknown",
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )

    sys.excepthook = _sys_excepthook
    threading.excepthook = _thread_excepthook
    return root_logger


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
    logger = configure_logging()
    set_windows_app_id()

    is_restarted = "--restarted" in sys.argv
    start_minimized = "--minimized" in sys.argv
    logger.info("Starting Private Translator (minimized=%s, restarted=%s)", start_minimized, is_restarted)

    app = QApplication(sys.argv)
    app.setApplicationName("Private Translator")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(create_app_icon(64))

    # If already running, bring existing main window to front instead of opening a duplicate
    if notify_existing_instance(wait_if_restarting=is_restarted):
        return 0

    settings = load_settings()
    translator = OfflineTranslator()
    translator.use_google_translate = settings.use_google_translate
    if not settings.use_google_translate and not translator.models_available():
        QMessageBox.critical(
            None,
            "Offline Models Missing",
            "Offline English <-> Arabic models were not found.\n\n"
            "Please run download_models.py once to download them.",
        )
        return 1

    watcher_ref: list[SelectionWatcher] = []
    server_ref: list[QLocalServer] = []
    voice_player = VoicePlayer()

    def on_toggle_auto_popup(enabled: bool) -> None:
        settings.auto_popup = enabled
        save_settings(settings)
        if watcher_ref:
            watcher_ref[0].auto_popup_enabled = enabled

    def on_toggle_browsers(enabled: bool) -> None:
        settings.enable_in_browsers = enabled
        save_settings(settings)
        if watcher_ref:
            watcher_ref[0].browsers_enabled = enabled

    def on_toggle_google_translate(enabled: bool) -> None:
        settings.use_google_translate = enabled
        save_settings(settings)
        translator.use_google_translate = enabled

    def on_toggle_edge_bar(enabled: bool) -> None:
        settings.edge_bar_enabled = enabled
        save_settings(settings)

    def _cleanup_resources() -> None:
        if watcher_ref:
            watcher_ref[0].stop()
        if server_ref:
            server_ref[0].close()
            QLocalServer.removeServer(IPC_SERVER_NAME)
        voice_player.shutdown()
        translator.shutdown()

    def on_quit() -> None:
        _cleanup_resources()
        app.quit()

    def on_restart_for_update(was_minimized: bool) -> None:
        controller.edge_bar.hide()
        controller.main_window.prepare_for_quit()
        controller.tray.hide()
        _cleanup_resources()
        spawn_restarted_app(minimized=was_minimized)
        app.quit()

    def run_manual_repo_sync() -> None:
        """Manual-only sync triggered explicitly by the user (never runs automatically)."""
        def worker() -> None:
            result = check_and_apply_updates()
            controller.sig_update_result.emit(result, True)

        threading.Thread(target=worker, daemon=True).start()

    controller = TranslatorController(
        translator=translator,
        on_toggle_auto_popup=on_toggle_auto_popup,
        on_quit=on_quit,
        on_sync_now=run_manual_repo_sync,
        on_restart_for_update=on_restart_for_update,
        startup_enabled=is_startup_enabled(),
        on_toggle_startup=set_startup_enabled,
        auto_popup_enabled=settings.auto_popup,
        browsers_enabled=settings.enable_in_browsers,
        on_toggle_browsers=on_toggle_browsers,
        google_translate_enabled=settings.use_google_translate,
        on_toggle_google_translate=on_toggle_google_translate,
        voice_player=voice_player,
        edge_bar_enabled=settings.edge_bar_enabled,
        on_toggle_edge_bar=on_toggle_edge_bar,
    )

    server = start_ipc_server(lambda: controller.sig_activate_main.emit())
    server_ref.append(server)

    watcher = SelectionWatcher(
        on_text_selected=lambda text, _x, _y: controller.sig_text_selected.emit(text),
        on_hotkey_triggered=lambda text, _x, _y: controller.sig_hotkey.emit(text),
        on_outside_click=lambda _x, _y: controller.sig_outside_click.emit(),
        is_point_in_own_ui=is_point_in_own_process,
    )
    watcher.auto_popup_enabled = settings.auto_popup
    watcher.browsers_enabled = settings.enable_in_browsers
    watcher_ref.append(watcher)
    watcher.start()

    # Open the desktop interface immediately unless launched with --minimized
    if not start_minimized:
        controller.show_main_window()

    def preload_worker() -> None:
        if not translator.models_available():
            controller.sig_models_loaded.emit(
                "Using Google Translate online (run download_models.py for offline fallback).",
                bool(translator.use_google_translate),
            )
            return
        try:
            translator.preload()
            ready_msg = (
                "Google Translate active (with offline fallback ready)."
                if translator.use_google_translate
                else "Select any text or press Ctrl+Alt+T to translate offline (EN ⇄ AR)."
            )
            controller.sig_models_loaded.emit(ready_msg, True)
        except Exception as exc:
            controller.sig_models_loaded.emit(f"Model preload warning: {exc}", False)

    threading.Thread(target=preload_worker, daemon=True).start()

    exit_code = app.exec()
    _cleanup_resources()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
