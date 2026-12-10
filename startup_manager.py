"""Manage Windows Startup shortcut for Private Translator."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
SHORTCUT_NAME = "Private Translator.lnk"


def get_startup_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
        / SHORTCUT_NAME
    )


def is_startup_enabled() -> bool:
    if sys.platform != "win32":
        return False
    return get_startup_shortcut_path().exists()


def _resolve_pythonw_and_icon() -> tuple[Path, Path]:
    local_venv = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    fallback_dir = Path(os.environ.get("LOCALAPPDATA", "")) / "PrivateTranslator"
    fallback_venv = fallback_dir / "Scripts" / "pythonw.exe"
    fallback_venv_dot = fallback_dir / ".venv" / "Scripts" / "pythonw.exe"

    if local_venv.exists():
        pythonw = local_venv
    elif fallback_venv_dot.exists():
        pythonw = fallback_venv_dot
    elif fallback_venv.exists():
        pythonw = fallback_venv
    else:
        pythonw = Path(sys.executable)

    icon_local = fallback_dir / "icon_v2.ico"
    icon_repo = APP_DIR / "assets" / "icon_v2.ico"
    if not icon_repo.exists():
        icon_repo = APP_DIR / "assets" / "icon.ico"
    if icon_repo.exists():
        import hashlib
        digest = hashlib.sha256(icon_repo.read_bytes()).hexdigest()[:8]
        fallback_dir.mkdir(parents=True, exist_ok=True)
        hashed_icon = fallback_dir / f"icon_{digest}.ico"
        if not hashed_icon.exists():
            import shutil
            shutil.copy2(icon_repo, hashed_icon)
        icon = hashed_icon
    elif icon_local.exists():
        icon = icon_local
    else:
        icon = APP_DIR / "assets" / "icon.ico"

    return pythonw, icon


def set_startup_enabled(enabled: bool) -> bool:
    """Enable or disable running Private Translator automatically at Windows login."""
    if sys.platform != "win32":
        return False

    shortcut_path = get_startup_shortcut_path()
    if not enabled:
        if shortcut_path.exists():
            shortcut_path.unlink(missing_ok=True)
        return True

    pythonw, icon = _resolve_pythonw_and_icon()
    app_script = APP_DIR / "app.py"
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)

    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{str(shortcut_path).replace(chr(39), chr(39)*2)}'); "
        f"$s.TargetPath = '{str(pythonw).replace(chr(39), chr(39)*2)}'; "
        f"$s.Arguments = '\"{str(app_script).replace(chr(39), chr(39)*2)}\" --minimized'; "
        f"$s.WorkingDirectory = '{str(APP_DIR).replace(chr(39), chr(39)*2)}'; "
        f"$s.IconLocation = '{str(icon).replace(chr(39), chr(39)*2)},0'; "
        "$s.Description = 'Private Translator (100% Offline English <-> Arabic)'; "
        "$s.Save()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
        timeout=20,
    )
    return proc.returncode == 0 and shortcut_path.exists()
