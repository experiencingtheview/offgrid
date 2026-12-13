# Start the OffGrid fleet peer when Windows starts, or when this user signs in.
#
# -Install needs an elevated PowerShell.  It registers an at-startup scheduled
# task that runs the hidden wrapper as SYSTEM, so the peer is available before
# anyone signs in.  -SignIn is the no-admin fallback: it writes a Startup
# shortcut and starts the peer after sign-in.
#
# Both modes reuse .offgrid/fleet-token and the port the phone saved.  They
# refuse to install when the token file is missing or empty, because a new
# token would break the phone's saved peer.

[CmdletBinding()]
param(
    [switch]$Install,
    [switch]$SignIn,
    [switch]$Remove,
    [switch]$Status,
    [int]$Port = 0,
    [string]$Root = "",
    [string]$StartupFolder = "",
    [string]$TaskName = "OffGrid Fleet Peer"
)

$ErrorActionPreference = "Stop"

if ($env:OS -ne "Windows_NT") {
    throw "This installer starts a Windows fleet peer. Run it on Windows."
}

if ([string]::IsNullOrWhiteSpace($Root)) {
    $Root = Split-Path -Parent $PSScriptRoot
}
if (-not (Test-Path -LiteralPath $Root -PathType Container)) {
    throw "OffGrid folder not found: $Root"
}
$Root = (Resolve-Path -LiteralPath $Root).Path

if ([string]::IsNullOrWhiteSpace($StartupFolder)) {
    $StartupFolder = [Environment]::GetFolderPath("Startup")
}
if ([string]::IsNullOrWhiteSpace($StartupFolder)) {
    throw "Windows did not report a Startup folder for this user."
}
if ([string]::IsNullOrWhiteSpace($TaskName)) {
    throw "The scheduled task name must not be empty."
}

$ShortcutName = "OffGrid Fleet Peer.lnk"
$ShortcutPath = Join-Path $StartupFolder $ShortcutName
$Vbs = Join-Path $Root "scripts\windows_fleet_peer.vbs"
$Launcher = Join-Path $Root "OffGrid.bat"
$Token = Join-Path $Root ".offgrid\fleet-token"
$Log = Join-Path $Root "logs\fleet-peer.log"
$WScript = Join-Path $env:SystemRoot "System32\wscript.exe"
$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

$Actions = @($Install, $SignIn, $Remove, $Status) | Where-Object { $_ }
if ($Actions.Count -gt 1) {
    throw "Choose only one of -Install, -SignIn, -Status or -Remove."
}
if ($Actions.Count -eq 0) {
    $Status = $true
}

function Assert-PeerFiles {
    if (-not (Test-Path -LiteralPath $Launcher -PathType Leaf)) {
        throw "OffGrid.bat was not found at $Launcher"
    }
    if (-not (Test-Path -LiteralPath $Vbs -PathType Leaf)) {
        throw "The fleet peer wrapper was not found at $Vbs"
    }
    if (-not (Test-Path -LiteralPath $WScript -PathType Leaf)) {
        throw "Windows Script Host was not found at $WScript"
    }
    if (-not (Test-Path -LiteralPath $Token -PathType Leaf)) {
        throw "The shared token file was not found: $Token. Start the peer once with OffGrid.bat fleet serve and pair the phone. The installer will not make a new token, because the phone's saved token would stop working."
    }
    $TokenText = [string](Get-Content -LiteralPath $Token -Raw -ErrorAction Stop)
    if ([string]::IsNullOrWhiteSpace($TokenText)) {
        throw "The shared token file is empty: $Token. Start the peer once and pair the phone. The installer will not make a new token."
    }
    $TokenText = $null
    if ($Port -ne 0 -and ($Port -lt 1 -or $Port -gt 65535)) {
        throw "The port must be between 1 and 65535."
    }
}

function Get-WrapperArguments {
    $value = "`"$Vbs`""
    if ($Port -ne 0) {
        $value += " --port $Port"
    }
    return $value
}

function Get-TaskMatchesWrapper {
    param([object]$Task)
    if (-not $Task) {
        return $false
    }
    $Action = @($Task.Actions) | Select-Object -First 1
    if (-not $Action) {
        return $false
    }
    return ([string]$Action.Arguments).Contains($Vbs)
}

function Get-ShortcutMatchesWrapper {
    if (-not (Test-Path -LiteralPath $ShortcutPath -PathType Leaf)) {
        return $false
    }
    $Shell = New-Object -ComObject WScript.Shell
    try {
        $Shortcut = $Shell.CreateShortcut($ShortcutPath)
        return ([string]$Shortcut.Arguments).Contains($Vbs)
    }
    finally {
        if ($Shortcut) {
            [void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shortcut)
        }
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shell)
    }
}

function Test-TokenFile {
    if (-not (Test-Path -LiteralPath $Token -PathType Leaf)) {
        return $false
    }
    $value = Get-Content -LiteralPath $Token -Raw -ErrorAction Stop
    if ($null -eq $value) {
        return $false
    }
    return [bool]("$value".Trim())
}

function Test-AccessDenied {
    param([object]$ErrorRecord)
    if (-not $ErrorRecord) {
        return $false
    }
    $Exception = $ErrorRecord.Exception
    if ($Exception -is [System.UnauthorizedAccessException] -or $Exception -is [System.Security.SecurityException]) {
        return $true
    }
    if ([string]$ErrorRecord.CategoryInfo.Category -in @("PermissionDenied", "SecurityError", "AuthorizationError")) {
        return $true
    }
    return [bool](([string]$Exception.Message) -match "(?i)access is denied|access denied|unauthorized")
}

if ($Install) {
    if (-not $IsAdmin) {
        throw "Start-at-boot needs an elevated PowerShell. Right-click PowerShell, choose Run as administrator, and run this command again. Use -SignIn to start the peer when you sign in without admin rights."
    }
    Assert-PeerFiles

    $WrapperArguments = Get-WrapperArguments
    $Action = New-ScheduledTaskAction -Execute $WScript -Argument $WrapperArguments -WorkingDirectory $Root
    $Trigger = New-ScheduledTaskTrigger -AtStartup
    $Settings = New-ScheduledTaskSettingsSet `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries
    $Principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $Action `
        -Trigger $Trigger `
        -Settings $Settings `
        -Principal $Principal `
        -Description "Start the OffGrid fleet peer when Windows starts" `
        -Force | Out-Null

    if (Test-Path -LiteralPath $ShortcutPath -PathType Leaf) {
        Remove-Item -LiteralPath $ShortcutPath -Force
    }

    Write-Host "Installed the OffGrid fleet peer at Windows startup."
    Write-Host "It runs as SYSTEM before sign-in, and starts again if it exits."
    Write-Host "Warning: SYSTEM has full control of this PC. Use -SignIn if you do not need the peer before sign-in."
    Write-Host "Peer folder: $Root"
    Write-Host "Token: $Token (kept; the phone's saved token is not changed)"
    if ($Port -ne 0) {
        Write-Host "Port: $Port (the port the phone's saved peer uses)"
    }
    else {
        Write-Host "Port: 8776 (default; pass -Port if the phone's saved peer uses another port)"
    }
    Write-Host "Log: $Log"
    return
}

if ($SignIn) {
    Assert-PeerFiles

    $Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($Task -and (Get-TaskMatchesWrapper $Task)) {
        throw "The start-at-boot task is already installed. Run -Remove in an elevated PowerShell first, or a second peer will start when you sign in."
    }

    if (-not (Test-Path -LiteralPath $StartupFolder -PathType Container)) {
        New-Item -ItemType Directory -Force -Path $StartupFolder | Out-Null
    }
    $WrapperArguments = Get-WrapperArguments
    $Shell = New-Object -ComObject WScript.Shell
    try {
        $Shortcut = $Shell.CreateShortcut($ShortcutPath)
        $Shortcut.TargetPath = $WScript
        $Shortcut.Arguments = $WrapperArguments
        $Shortcut.WorkingDirectory = $Root
        $Shortcut.WindowStyle = 7
        $Shortcut.Description = "Start the OffGrid fleet peer when you sign in"
        $Shortcut.Save()
    }
    finally {
        if ($Shortcut) {
            [void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shortcut)
        }
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shell)
    }

    Write-Host "Installed the OffGrid fleet peer for sign-in."
    Write-Host "It starts when you sign in. For startup before sign-in, run -Install in an elevated PowerShell."
    Write-Host "Peer folder: $Root"
    Write-Host "Token: $Token (kept; the phone's saved token is not changed)"
    if ($Port -ne 0) {
        Write-Host "Port: $Port (the port the phone's saved peer uses)"
    }
    Write-Host "Log: $Log"
    return
}

if ($Remove) {
    $Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($Task) {
        if (Get-TaskMatchesWrapper $Task) {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
            Write-Host "Removed the startup scheduled task: $TaskName"
        }
        else {
            Write-Host "A scheduled task named '$TaskName' exists, but it does not start this wrapper. It was not removed."
        }
    }
    else {
        Write-Host "No startup scheduled task was installed."
    }
    if (Test-Path -LiteralPath $ShortcutPath -PathType Leaf) {
        Remove-Item -LiteralPath $ShortcutPath -Force
        Write-Host "Removed the sign-in shortcut: $ShortcutPath"
    }
    else {
        Write-Host "No sign-in shortcut was installed."
    }
    Write-Host "The peer folder and token were not changed."
    Write-Host "A peer that is running now keeps running until you sign out or end it."
    return
}

if ($Status) {
    $Task = $null
    $TaskBlocked = $false
    $TaskErrors = @()
    try {
        $Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue -ErrorVariable TaskErrors
    }
    catch {
        if (Test-AccessDenied $_) {
            $TaskBlocked = $true
        }
        else {
            throw
        }
    }
    foreach ($TaskError in $TaskErrors) {
        if (Test-AccessDenied $TaskError) {
            $TaskBlocked = $true
        }
        elseif ([string]$TaskError.CategoryInfo.Category -ne "ObjectNotFound") {
            # A missing task is normal. Any other failure must not be hidden.
            throw $TaskError
        }
    }
    if ($TaskBlocked) {
        $Task = $null
    }

    $Installed = $false
    if ($Task) {
        if (Get-TaskMatchesWrapper $Task) {
            Write-Host "Installed at startup: scheduled task '$TaskName' (runs as SYSTEM)"
            $Installed = $true
        }
        else {
            Write-Host "A scheduled task named '$TaskName' exists, but it does not start this wrapper."
        }
    }

    $ShortcutExists = $false
    $ShortcutBlocked = $false
    try {
        $null = Get-ChildItem -LiteralPath $StartupFolder -Force -ErrorAction Stop
        $null = Get-Item -LiteralPath $ShortcutPath -ErrorAction Stop
        $ShortcutExists = $true
    }
    catch {
        if (Test-AccessDenied $_) {
            $ShortcutBlocked = $true
        }
        elseif ([string]$_.CategoryInfo.Category -eq "ObjectNotFound") {
            $ShortcutExists = $false
        }
        else {
            throw
        }
    }
    if ($ShortcutExists) {
        try {
            if (Get-ShortcutMatchesWrapper) {
                Write-Host "Installed at sign-in: $ShortcutPath"
                $Installed = $true
            }
            else {
                Write-Host "A sign-in shortcut exists at $ShortcutPath, but it does not start this wrapper."
            }
        }
        catch {
            if (Test-AccessDenied $_) {
                $ShortcutBlocked = $true
            }
            else {
                throw
            }
        }
    }

    $Blocked = $TaskBlocked -or $ShortcutBlocked
    if (-not $Installed -and -not $Blocked) {
        Write-Host "Not installed. Run -Install in an elevated PowerShell, or -SignIn without admin rights."
    }
    if ($Blocked) {
        Write-Host "Windows blocked the check. Run this command as administrator to see the startup task."
    }
    Write-Host "Peer folder: $Root"
    if (Test-TokenFile) {
        Write-Host "Token file: $Token (present; this script does not change it)"
    }
    else {
        Write-Host "Token file: $Token (missing or empty; installing will refuse to make a new token)"
    }
    Write-Host "Log: $Log"
}
