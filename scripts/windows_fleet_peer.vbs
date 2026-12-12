Option Explicit
' Start the OffGrid fleet peer for the current Windows user.
'
' The installer puts a shortcut to this file in the Startup folder.  The
' wrapper reuses the token file the phone already knows.  If that file is
' missing or empty it stops instead of letting `fleet serve` make a new token,
' because a new token would break the phone's saved peer.

Dim fso, shell, scriptDir, root, launcher, tokenPath, logDir, logPath
Dim quote, command, token, once, extra, index, value

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
root = fso.GetParentFolderName(scriptDir)
launcher = fso.BuildPath(root, "OffGrid.bat")
tokenPath = fso.BuildPath(fso.BuildPath(root, ".offgrid"), "fleet-token")
logDir = fso.BuildPath(root, "logs")
logPath = fso.BuildPath(logDir, "fleet-peer.log")

Sub WriteLog(message)
    On Error Resume Next
    If fso.FileExists(logPath) Then
        If fso.GetFile(logPath).Size > 1048576 Then
            fso.DeleteFile logPath & ".old", True
            fso.MoveFile logPath, logPath & ".old"
        End If
    End If
    Dim stream
    Set stream = fso.OpenTextFile(logPath, 8, True)
    stream.WriteLine Now & "  " & message
    stream.Close
    On Error GoTo 0
End Sub

Function ReadSavedToken()
    ReadSavedToken = ""
    If Not fso.FileExists(tokenPath) Then
        WriteLog "Not starting: the shared token file is missing at " & tokenPath
        WriteLog "Start OffGrid.bat fleet serve once and pair the phone. This wrapper will not create a new token."
        Exit Function
    End If
    Dim stream, value
    On Error Resume Next
    Set stream = fso.OpenTextFile(tokenPath, 1)
    If Err.Number = 0 Then
        value = Replace(Replace(stream.ReadAll, vbCr, ""), vbLf, "")
        value = Trim(value)
        stream.Close
    End If
    If Err.Number <> 0 Then
        On Error GoTo 0
        WriteLog "Not starting: the shared token file could not be read. The phone's saved token must not change."
        Exit Function
    End If
    On Error GoTo 0
    If Len(value) = 0 Then
        WriteLog "Not starting: the shared token file is empty. The phone's saved token must not change."
        Exit Function
    End If
    ReadSavedToken = value
End Function

If Not fso.FolderExists(logDir) Then
    On Error Resume Next
    fso.CreateFolder(logDir)
    On Error GoTo 0
End If

If Not fso.FileExists(launcher) Then
    WriteLog "Not starting: OffGrid.bat is missing at " & launcher
    WScript.Quit 1
End If

token = ReadSavedToken()
If Len(token) = 0 Then
    WScript.Quit 1
End If

' Give the peer the exact token the phone saved, even if the file is removed
' before a restart.  The child process inherits this environment value and
' `fleet serve` uses it instead of creating a new token.
Dim processEnv
Set processEnv = shell.Environment("Process")
processEnv("OFFGRID_FLEET_TOKEN") = token
token = ""

extra = ""
index = 0
Do While index < WScript.Arguments.Count
    If LCase(WScript.Arguments(index)) = "--port" And index + 1 < WScript.Arguments.Count Then
        value = WScript.Arguments(index + 1)
        If IsNumeric(value) Then
            extra = " --port " & CLng(value)
        End If
        index = index + 2
    Else
        index = index + 1
    End If
Loop

quote = Chr(34)
command = "cmd.exe /d /c " & quote & quote & launcher & quote & " fleet serve --no-token-hint" & extra & " >> " & quote & logPath & quote & " 2>&1" & quote
once = (shell.ExpandEnvironmentStrings("%OFFGRID_PEER_ONCE%") = "1")
WriteLog "Starting the fleet peer with the saved token. The token and port are not changed."

Do
    shell.Run command, 0, True
    If once Then Exit Do
    WriteLog "The peer exited. Restarting it in 15 seconds."
    WScript.Sleep 15000
Loop
