Option Explicit
' 画师收集器 · 无控制台窗口启动器（双击即可打开独立桌面窗口）
Dim fso, shell, root, env, candidates, pyw, i
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
Set env = shell.Environment("PROCESS")
candidates = Array( _
    env("LOCALAPPDATA") & "\Programs\Python\Python310\pythonw.exe", _
    "C:\Users\mimsd\AppData\Local\Programs\Python\Python310\pythonw.exe", _
    "pythonw.exe" _
)
pyw = ""
For i = 0 To UBound(candidates)
    If pyw = "" Then
        If InStr(candidates(i), "\") = 0 Then
            pyw = candidates(i)
        ElseIf fso.FileExists(candidates(i)) Then
            pyw = candidates(i)
        End If
    End If
Next
shell.CurrentDirectory = root
shell.Run """" & pyw & """ """ & root & "\app\desktop.py""", 0, False
