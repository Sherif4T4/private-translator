# Creates Windows Desktop and Startup shortcuts ("Private Translator.lnk") with custom app icon
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$LocalVenvDir = Join-Path $AppDir ".venv"
$FallbackVenvDir = Join-Path $env:LOCALAPPDATA "PrivateTranslator\.venv"

if (Test-Path (Join-Path $LocalVenvDir "Scripts\pythonw.exe")) {
    $VenvDir = $LocalVenvDir
} else {
    $VenvDir = $FallbackVenvDir
}

$Python = Join-Path $VenvDir "Scripts\python.exe"
$PythonW = Join-Path $VenvDir "Scripts\pythonw.exe"
$AppScript = Join-Path $AppDir "app.py"
$IconPath = Join-Path $AppDir "assets\icon_v2.ico"

if (-not (Test-Path $IconPath)) {
    & $Python (Join-Path $AppDir "generate_icon.py")
    Copy-Item (Join-Path $AppDir "assets\icon.ico") $IconPath -Force
}

# Copy icon locally with a content-hash filename so Windows Explorer immediately busts its icon cache
$LocalAppDataDir = Join-Path $env:LOCALAPPDATA "PrivateTranslator"
New-Item -ItemType Directory -Force -Path $LocalAppDataDir | Out-Null
$IconHash = (Get-FileHash $IconPath -Algorithm SHA256).Hash.Substring(0, 8).ToLowerInvariant()
$ShortcutIconPath = Join-Path $LocalAppDataDir "icon_$IconHash.ico"
Get-ChildItem $LocalAppDataDir -Filter "icon_*.ico" -ErrorAction SilentlyContinue | Where-Object { $_.FullName -ne $ShortcutIconPath } | Remove-Item -Force -ErrorAction SilentlyContinue
Copy-Item $IconPath $ShortcutIconPath -Force

$WScriptShell = New-Object -ComObject WScript.Shell

# 1. Desktop shortcut (opens main app window)
$DesktopPath = [Environment]::GetFolderPath("Desktop")
$DesktopShortcutPath = Join-Path $DesktopPath "Private Translator.lnk"
$Shortcut = $WScriptShell.CreateShortcut($DesktopShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = "`"$AppScript`""
$Shortcut.WorkingDirectory = $AppDir
$Shortcut.IconLocation = "$ShortcutIconPath,0"
$Shortcut.Description = "Private Translator (100% Offline English <-> Arabic · Google MADLAD-400 3B)"
$Shortcut.Save()

# 2. Windows Startup shortcut (launches quietly in system tray at Windows login)
$StartupPath = [Environment]::GetFolderPath("Startup")
$StartupShortcutPath = Join-Path $StartupPath "Private Translator.lnk"
$StartupShortcut = $WScriptShell.CreateShortcut($StartupShortcutPath)
$StartupShortcut.TargetPath = $PythonW
$StartupShortcut.Arguments = "`"$AppScript`" --minimized"
$StartupShortcut.WorkingDirectory = $AppDir
$StartupShortcut.IconLocation = "$ShortcutIconPath,0"
$StartupShortcut.Description = "Private Translator (Auto-start in System Tray)"
$StartupShortcut.Save()

# Notify Windows Explorer to refresh Desktop shortcut icon cache immediately
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class ShellRefresh {
    [DllImport("shell32.dll")]
    public static extern void SHChangeNotify(int eventId, int flags, IntPtr item1, IntPtr item2);
}
"@
[ShellRefresh]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)

Write-Host "Desktop shortcut refreshed at: $DesktopShortcutPath"
Write-Host "Windows Startup shortcut created at: $StartupShortcutPath"
