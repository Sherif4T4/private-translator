"""Download Meta NLLB-200-distilled-600M (CTranslate2 INT8) for high-precision offline EN <-> AR translation."""

from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
MODELS_DIR = APP_DIR / "models"
NLLB_DIR = MODELS_DIR / "nllb-200-600M-int8"

HF_BASE_URL = (
    "https://huggingface.co/JustFrederik/nllb-200-distilled-600M-ct2-int8/resolve/main"
)
REQUIRED_FILES = [
    "config.json",
    "shared_vocabulary.txt",
    "sentencepiece.bpe.model",
    "model.bin",
]


def download_file(url: str, dest: Path) -> None:
    tmp_dest = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "PrivateTranslator/2.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        total = int(resp.headers.get("Content-Length", 0))
        downloaded = 0
        chunk_size = 1024 * 512
        with open(tmp_dest, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = downloaded * 100 // total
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
    NLLB_DIR.mkdir(parents=True, exist_ok=True)
    print("Downloading Meta NLLB-200-distilled-600M (CTranslate2 INT8) offline model...")
    print(f"Destination: {NLLB_DIR}\n")

    for filename in REQUIRED_FILES:
        dest = NLLB_DIR / filename
        if dest.exists() and dest.stat().st_size > 0:
            print(f"  [OK] {filename} already exists ({dest.stat().st_size / (1024 * 1024):.1f} MB)")
            continue
        url = f"{HF_BASE_URL}/{filename}"
        print(f"  Fetching {filename}...")
        download_file(url, dest)

    # Clean up old lower-accuracy Argos models if present to save disk space
    for old_pair in ("en_ar", "ar_en"):
        old_dir = MODELS_DIR / old_pair
        if old_dir.exists():
            shutil.rmtree(old_dir, ignore_errors=True)
            print(f"  Cleaned up legacy model folder: {old_pair}")

    print("\nNLLB-200 offline English <-> Arabic model is ready!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
