"""Persistent user preferences for Private Translator stored locally on Windows."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


def get_settings_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "PrivateTranslator" / "settings.json"
    return APP_DIR / "settings.json"


@dataclass
class AppSettings:
    auto_popup: bool = True
    enable_in_browsers: bool = True
    use_google_translate: bool = False
    edge_bar_enabled: bool = True


def load_settings() -> AppSettings:
    path = get_settings_path()
    if not path.exists():
        return AppSettings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppSettings()
        return AppSettings(
            auto_popup=bool(raw.get("auto_popup", True)),
            enable_in_browsers=bool(raw.get("enable_in_browsers", True)),
            use_google_translate=bool(raw.get("use_google_translate", False)),
            edge_bar_enabled=bool(raw.get("edge_bar_enabled", True)),
        )
    except Exception:
        return AppSettings()


def save_settings(settings: AppSettings) -> None:
    path = get_settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    except Exception:
        pass
