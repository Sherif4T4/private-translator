# Creates a Windows Desktop shortcut ("Private Translator.lnk") with custom app icon
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonW = Join-Path $AppDir ".venv\Scripts\pythonw.exe"
$AppScript = Join-Path $AppDir "app.py"
$IconPath = Join-Path $AppDir "assets\icon.ico"

if (-not (Test-Path $IconPath)) {
    & (Join-Path $AppDir ".venv\Scripts\python.exe") (Join-Path $AppDir "generate_icon.py")
}

$DesktopPath = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopPath "Private Translator.lnk"

$WScriptShell = New-Object -ComObject WScript.Shell
$Shortcut = $WScriptShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = "`"$AppScript`""
$Shortcut.WorkingDirectory = $AppDir
$Shortcut.IconLocation = "$IconPath,0"
$Shortcut.Description = "Private Translator (100% Offline English <-> Arabic)"
$Shortcut.Save()

Write-Host "Desktop shortcut created at: $ShortcutPath"
