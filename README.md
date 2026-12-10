# Private Translator (Offline English ⇄ Arabic)

A lightweight, 100% private Windows desktop translator that runs completely offline on your machine. Includes a **full desktop app interface** with a Windows Desktop icon, plus a **system-wide selection popup** (like Google Translate in the browser) that works in any app.

## Features
- **Full Desktop App Interface**: Side-by-side English ⇄ Arabic translator with auto language detection, swap button, RTL Arabic support, session history (memory-only, never saved to disk), and live auto-popup toggle.
- **100% Offline & Private**: Powered by Meta's high-precision **NLLB-200-distilled-600M** neural model quantized to INT8 via `CTranslate2` + `SentencePiece`. No text ever leaves your PC.
- **Auto-Popup on Selection**: Highlight or double-click any text in **any application** (browser, PDFs, Word, Notepad, VS Code, etc.) to see a floating **`A ⇄ ع`** button near your cursor.
- **Global Hotkey (`Ctrl + Alt + T`)**: Translate selected text immediately from anywhere.
- **Clipboard Safe**: Restores your previous clipboard text after capturing a selection.
- **System Tray Mode**: Closing the main window minimizes it quietly to the system tray so selection translation keeps working in the background. Double-clicking the Desktop icon brings the main window right back.
- **Auto-Sync with GitHub Repo**: Automatically pulls any new commits pushed to the project repository (on startup and every 2 minutes in the background, plus a manual **`↻`** / tray **Sync Updates Now** button), installs updated dependencies or icon changes if needed, and restarts seamlessly into the new version. Translation itself remains 100% offline.

## Setup (from GitHub)
1. Clone the repository and create a virtual environment:
   ```powershell
   git clone https://github.com/shefoss/private-translator.git
   cd private-translator
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Download the offline Meta NLLB-200 English ↔ Arabic model once (~600 MB) and generate the icon:
   ```powershell
   .venv\Scripts\python download_models.py
   .venv\Scripts\python generate_icon.py
   ```
3. Create the Windows Desktop icon shortcut:
   ```powershell
   powershell -ExecutionPolicy Bypass -File create_desktop_shortcut.ps1
   ```
4. Launch the app from your **Private Translator** Desktop icon (or double-click `run_silent.vbs` / `run.bat`).

## Start Automatically with Windows (Optional)
1. Press `Win + R`, type `shell:startup`, and press Enter.
2. Create a shortcut to `.venv\Scripts\pythonw.exe` with arguments `"app.py" --minimized` (and working directory set to the project folder) so it starts quietly in the system tray.
