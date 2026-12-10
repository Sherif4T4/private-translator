"""Automatic GitHub repository updater for Private Translator.

Checks origin/<branch> for newly pushed commits, pulls updates cleanly with
zero flashing console windows, applies dependency/icon updates if needed,
and signals the app to restart into the latest version.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

_sync_lock = threading.Lock()


@dataclass
class UpdateResult:
    status: str  # "up_to_date" | "updated" | "offline" | "dirty" | "error"
    message: str = ""
    old_commit: str = ""
    new_commit: str = ""
    commit_subject: str = ""
    changed_files: list[str] = field(default_factory=list)


def _run_hidden(cmd: list[str], cwd: Path = APP_DIR, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def _git(*args: str, timeout: int = 25) -> subprocess.CompletedProcess[str]:
    return _run_hidden(["git", *args], cwd=APP_DIR, timeout=timeout)


def _apply_post_update_hooks(changed_files: list[str]) -> None:
    """Install updated dependencies or regenerate icon/shortcut if those files changed."""
    venv_python = APP_DIR / ".venv" / "Scripts" / "python.exe"
    venv_pip = APP_DIR / ".venv" / "Scripts" / "pip.exe"
    python_exe = str(venv_python if venv_python.exists() else Path(sys.executable))

    normalized = {f.replace("\\", "/") for f in changed_files}

    if "requirements.txt" in normalized and venv_pip.exists():
        _run_hidden([str(venv_pip), "install", "-r", "requirements.txt"], timeout=180)

    if "generate_icon.py" in normalized:
        _run_hidden([python_exe, str(APP_DIR / "generate_icon.py")], timeout=60)
        icon_src = APP_DIR / "assets" / "icon.ico"
        icon_v2 = APP_DIR / "assets" / "icon_v2.ico"
        if icon_src.exists():
            shutil.copy2(icon_src, icon_v2)

    if "create_desktop_shortcut.ps1" in normalized or "generate_icon.py" in normalized:
        shortcut_script = APP_DIR / "create_desktop_shortcut.ps1"
        if shortcut_script.exists():
            _run_hidden(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(shortcut_script),
                ],
                timeout=30,
            )

    if "download_models.py" in normalized:
        model_bin = APP_DIR / "models" / "nllb-200-600M-int8" / "model.bin"
        if not model_bin.exists():
            _run_hidden([python_exe, str(APP_DIR / "download_models.py")], timeout=600)


def check_and_apply_updates() -> UpdateResult:
    """Fetch origin and fast-forward pull any new commits pushed to the GitHub repo."""
    if not (APP_DIR / ".git").exists():
        return UpdateResult(status="error", message="Not a git repository.")

    if not _sync_lock.acquire(blocking=False):
        return UpdateResult(status="up_to_date", message="Sync already in progress.")

    try:
        # Determine active branch (default to main)
        br = _git("rev-parse", "--abbrev-ref", "HEAD")
        if br.returncode != 0:
            return UpdateResult(status="error", message="Could not detect git branch.")
        branch = br.stdout.strip()
        if not branch or branch == "HEAD":
            branch = "main"

        # Fetch latest commits from origin
        try:
            fetch = _git("fetch", "origin", branch, "--quiet", timeout=20)
        except subprocess.TimeoutExpired:
            return UpdateResult(status="offline", message="Update check timed out (offline).")

        if fetch.returncode != 0:
            return UpdateResult(status="offline", message="Offline or unable to reach GitHub.")

        # Check how many commits origin/<branch> is ahead of HEAD
        count_proc = _git("rev-list", f"HEAD..origin/{branch}", "--count")
        if count_proc.returncode != 0:
            return UpdateResult(status="error", message=count_proc.stderr.strip())

        try:
            behind = int(count_proc.stdout.strip())
        except ValueError:
            behind = 0

        if behind <= 0:
            return UpdateResult(status="up_to_date", message="Already up to date.")

        # Ensure working tree has no conflicting uncommitted changes
        status_proc = _git("status", "--porcelain")
        if status_proc.stdout.strip():
            return UpdateResult(
                status="dirty",
                message="Remote updates available, but local uncommitted changes exist.",
            )

        old_head = _git("rev-parse", "--short", "HEAD").stdout.strip()

        # Pull updates cleanly (fast-forward only)
        pull = _git("pull", "--ff-only", "origin", branch, timeout=60)
        if pull.returncode != 0:
            return UpdateResult(
                status="error",
                message=f"git pull failed: {pull.stderr.strip() or pull.stdout.strip()}",
            )

        new_head = _git("rev-parse", "--short", "HEAD").stdout.strip()
        subj = _git("log", "-1", "--pretty=%s").stdout.strip()
        diff_proc = _git("diff", "--name-only", old_head, new_head)
        changed = [line.strip() for line in diff_proc.stdout.splitlines() if line.strip()]

        # Apply any dependency/icon/shortcut updates
        _apply_post_update_hooks(changed)

        return UpdateResult(
            status="updated",
            message=f"Updated to {new_head}: {subj}",
            old_commit=old_head,
            new_commit=new_head,
            commit_subject=subj,
            changed_files=changed,
        )
    except FileNotFoundError:
        return UpdateResult(status="error", message="Git is not installed or not in PATH.")
    except Exception as exc:
        return UpdateResult(status="error", message=str(exc))
    finally:
        _sync_lock.release()


def spawn_restarted_app(minimized: bool = False) -> None:
    """Launch a fresh instance of app.py detached from the current process."""
    venv_pythonw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    venv_python = APP_DIR / ".venv" / "Scripts" / "python.exe"
    if venv_pythonw.exists():
        exe = str(venv_pythonw)
    elif venv_python.exists():
        exe = str(venv_python)
    else:
        exe = sys.executable

    cmd = [exe, str(APP_DIR / "app.py"), "--restarted"]
    if minimized:
        cmd.append("--minimized")

    creation_flags = 0
    if sys.platform == "win32":
        creation_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    subprocess.Popen(
        cmd,
        cwd=str(APP_DIR),
        close_fds=True,
        creationflags=creation_flags,
    )
