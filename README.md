# Private Translator (Offline English ⇄ Arabic)

A lightweight, 100% private Windows desktop translator that runs completely offline on your machine. Includes a **full desktop app interface** with a Windows Desktop icon, plus a **system-wide selection popup** (like Google Translate in the browser) that works in any app.

## Features
- **Full Desktop App Interface**: Side-by-side English ⇄ Arabic translator with auto language detection, swap button, RTL Arabic support, session history (memory-only, never saved to disk), and live auto-popup toggle.
- **100% Offline & Private (High Precision)**: Powered by Google's **MADLAD-400-3B-MT** (3-billion-parameter multilingual translator, quantized INT8 via `CTranslate2` + `SentencePiece`) running strictly on **CPU inside `.venv`** — zero external apps, zero GPU usage, zero network traffic.
- **Optional Google Translate Mode (Auto Offline Fallback)**: Toggle **Google** in the top bar (or tray menu → **Use Google Translate (when online)**) to translate via Google Translate whenever an internet connection is available, with automatic fallback to your local offline model if offline or unreachable.
- **Voice Playback (TTS)**: Click the **`🔊`** button next to the original or translated text (in both the main window and quick popup) to hear natural pronunciation via Google Translate TTS, with automatic fallback to Windows built-in SAPI voices when offline. Click **`⏹`** to stop playback anytime.
- **Auto-Popup on Selection**: Highlight or double-click any text in **any application** (PDFs, Word, Notepad, VS Code, browsers, etc.) to see a floating **`A ⇄ ع`** button near your cursor. Includes an **In Browsers** toggle (in the app bar and tray menu) so users can enable or disable translation inside web browsers.
- **Global Hotkey (`Ctrl + Alt + T`)**: Translate selected text immediately from anywhere.
- **Bottom-Right Quick Edge Bar (Optional)**: A subtle vertical thin line anchored at the bottom-right edge of the screen; clicking it opens an empty quick-translate popup ready for typing (toggleable via **Edge Bar** in the main window or **Show Bottom-Right Edge Bar** in the tray menu).
- **Clipboard Safe**: Restores your previous clipboard text after capturing a selection.
- **System Tray Mode**: Closing the main window minimizes it quietly to the system tray so selection translation keeps working in the background. Double-clicking the Desktop icon brings the main window right back.
- **Runs on Windows Startup**: Starts quietly in your system tray when Windows boots (toggleable anytime from the tray menu → **Run on Windows Startup**).
- **On-Demand GitHub Sync (Zero Background Checks)**: No automatic network checks or background jobs ever run. Click the **`↻`** button in the app (or tray → **Pull Updates from GitHub**) whenever you want to pull and apply changes from your repo locally.

## Setup (from GitHub)
1. Clone the repository and create a virtual environment:
   ```powershell
   git clone https://github.com/shefoss/private-translator.git
   cd private-translator
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
2. Download Google's offline MADLAD-400-3B-MT model (~2.8 GB, runs strictly on CPU inside `.venv`) once and generate the icon:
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
