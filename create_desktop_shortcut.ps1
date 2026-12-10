# Creates a Windows Desktop shortcut ("Private Translator.lnk") with custom app icon
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonW = Join-Path $AppDir ".venv\Scripts\pythonw.exe"
$AppScript = Join-Path $AppDir "app.py"
$IconPath = Join-Path $AppDir "assets\icon_v2.ico"

if (-not (Test-Path $IconPath)) {
    & (Join-Path $AppDir ".venv\Scripts\python.exe") (Join-Path $AppDir "generate_icon.py")
    Copy-Item (Join-Path $AppDir "assets\icon.ico") $IconPath -Force
}

$DesktopPath = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopPath "Private Translator.lnk"

$WScriptShell = New-Object -ComObject WScript.Shell
$Shortcut = $WScriptShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = "`"$AppScript`""
$Shortcut.WorkingDirectory = $AppDir
$Shortcut.IconLocation = "$IconPath,0"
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
