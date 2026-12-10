@echo off
cd /d "%~dp0"
if not exist "models\en_ar\ct2_model\model.bin" (
    echo Downloading offline English ^<^> Arabic models...
    ".venv\Scripts\python.exe" download_models.py
)
start "" ".venv\Scripts\pythonw.exe" app.py
