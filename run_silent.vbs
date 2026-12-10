Set WshShell = CreateObject("WScript.Shell")
Set FSO = CreateObject("Scripting.FileSystemObject")
strPath = FSO.GetParentFolderName(WScript.ScriptFullName)

strPythonW = strPath & "\.venv\Scripts\pythonw.exe"
If Not FSO.FileExists(strPythonW) Then
    strPythonW = WshShell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\PrivateTranslator\.venv\Scripts\pythonw.exe"
End If

WshShell.Run """" & strPythonW & """ """ & strPath & "\app.py""", 0, False
