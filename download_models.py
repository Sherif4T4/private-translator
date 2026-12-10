"""Download Google MADLAD-400-3B-MT (CTranslate2 INT8) for high-precision 100% offline CPU EN <-> AR translation."""

from __future__ import annotations

import os
import shutil
import sys
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


def get_data_dir() -> Path:
    """Use native Windows %LOCALAPPDATA%\\PrivateTranslator when running from a WSL/UNC path."""
    if str(APP_DIR).startswith("\\\\"):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "PrivateTranslator"
    return APP_DIR


DATA_DIR = get_data_dir()
MODELS_DIR = DATA_DIR / "models"
MADLAD_DIR = MODELS_DIR / "madlad400-3b-mt-ct2-int8"

HF_BASE_URL = (
    "https://huggingface.co/Nextcloud-AI/madlad400-3b-mt-ct2-int8/resolve/main"
)
REQUIRED_FILES = [
    "config.json",
    "shared_vocabulary.json",
    "spiece.model",
    "model.bin",
]


def download_file(url: str, dest: Path) -> None:
    tmp_dest = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "PrivateTranslator/3.0"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        total = int(resp.headers.get("Content-Length", 0))
        downloaded = 0
        chunk_size = 1024 * 1024
        last_pct = -1
        with open(tmp_dest, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = downloaded * 100 // total
                    if pct != last_pct:
                        last_pct = pct
                        mb = downloaded / (1024 * 1024)
                        total_mb = total / (1024 * 1024)
                        print(
                            f"\r  {dest.name}: {mb:.1f} / {total_mb:.1f} MB ({pct}%)",
                            end="",
                            flush=True,
                        )
        print()
    tmp_dest.replace(dest)


def main() -> int:
    MADLAD_DIR.mkdir(parents=True, exist_ok=True)
    print("Downloading Google MADLAD-400-3B-MT (CTranslate2 INT8, pure Python CPU)...")
    print(f"Destination: {MADLAD_DIR}\n")

    for filename in REQUIRED_FILES:
        dest = MADLAD_DIR / filename
        if dest.exists() and dest.stat().st_size > 0:
            print(f"  [OK] {filename} already exists ({dest.stat().st_size / (1024 * 1024):.1f} MB)")
            continue
        url = f"{HF_BASE_URL}/{filename}"
        print(f"  Fetching {filename}...")
        download_file(url, dest)

    # Clean up any unused legacy/temporary model folders to save disk space
    for old_name in ("qwen3-4b", "en_ar", "ar_en"):
        old_dir = MODELS_DIR / old_name
        if old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
            print(f"  Cleaned up unused model folder: {old_name}")

    print("\nGoogle MADLAD-400-3B-MT offline English <-> Arabic model is ready!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
