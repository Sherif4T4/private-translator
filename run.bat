@echo off
cd /d "%~dp0"
if not exist "models\nllb-200-600M-int8\model.bin" (
    echo Downloading Meta NLLB-200 offline English ^<^> Arabic model...
    ".venv\Scripts\python.exe" download_models.py
)
if not exist "assets\icon.ico" (
    ".venv\Scripts\python.exe" generate_icon.py
)
start "" ".venv\Scripts\pythonw.exe" app.py
