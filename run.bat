@echo off
setlocal
pushd "%~dp0"

set "VENV_DIR=.venv"
if not exist "%VENV_DIR%\Scripts\pythonw.exe" (
    set "VENV_DIR=%LOCALAPPDATA%\PrivateTranslator\.venv"
)

if not exist "%VENV_DIR%\Scripts\python.exe" (
    echo Creating local Windows virtual environment at %VENV_DIR%...
    python -m venv "%VENV_DIR%"
    "%VENV_DIR%\Scripts\python.exe" -m pip install -r requirements.txt
)

if not exist "models\nllb-200-600M-int8\model.bin" (
    echo Downloading Meta NLLB-200 offline English ^<^> Arabic model...
    "%VENV_DIR%\Scripts\python.exe" download_models.py
)
if not exist "assets\icon.ico" (
    "%VENV_DIR%\Scripts\python.exe" generate_icon.py
)

start "" "%VENV_DIR%\Scripts\pythonw.exe" "%~dp0app.py"
popd
endlocal
