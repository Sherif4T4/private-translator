# Creates a Windows Desktop shortcut ("Private Translator.lnk") with custom app icon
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

# For WSL/UNC project paths, copy icon locally so Windows Explorer reliably renders it
$ShortcutIconPath = $IconPath
if ($AppDir.StartsWith("\\")) {
    $LocalAppDataDir = Join-Path $env:LOCALAPPDATA "PrivateTranslator"
    New-Item -ItemType Directory -Force -Path $LocalAppDataDir | Out-Null
    $ShortcutIconPath = Join-Path $LocalAppDataDir "icon_v2.ico"
    Copy-Item $IconPath $ShortcutIconPath -Force
}

$DesktopPath = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopPath "Private Translator.lnk"

$WScriptShell = New-Object -ComObject WScript.Shell
$Shortcut = $WScriptShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = "`"$AppScript`""
$Shortcut.WorkingDirectory = $AppDir
$Shortcut.IconLocation = "$ShortcutIconPath,0"
$Shortcut.Description = "Private Translator (100% Offline English <-> Arabic · Meta NLLB-200)"
$Shortcut.Save()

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

Write-Host "Desktop shortcut refreshed at: $ShortcutPath"
