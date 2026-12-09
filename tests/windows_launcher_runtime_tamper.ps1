# Real Windows launcher integrity test for a tampered private runtime.
#
# This builds a genuine python.exe whose only job is to write a marker, records
# the tree digest of an untampered runtime, and proves bootstrap.ps1 accepts
# that tree. It then changes a runtime file and executes the public
# OffGrid.bat. The launcher must fail its integrity check and the marker must
# never appear. A final direct run of python.exe proves the marker check is
# meaningful rather than an artifact of a broken fixture.
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false

$RepoRoot = [IO.Path]::GetFullPath($RepoRoot)
$Bat = Join-Path $RepoRoot "OffGrid.bat"
$LaunchBat = Join-Path $RepoRoot "launch\offgrid.bat"
$Bootstrap = Join-Path $RepoRoot "launch\bootstrap.ps1"
foreach ($path in @($Bat, $LaunchBat, $Bootstrap)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "required repository file was not found: $path"
    }
}
$Python = (Get-Command python -CommandType Application -ErrorAction Stop |
    Select-Object -First 1).Source

$PowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
if (-not (Test-Path -LiteralPath $PowerShell -PathType Leaf)) {
    throw "Windows PowerShell 5.1 was not found at $PowerShell"
}
$Csc = @(
    (Join-Path $env:SystemRoot "Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    (Join-Path $env:SystemRoot "Microsoft.NET\Framework\v4.0.30319\csc.exe")
) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $Csc) {
    throw "the .NET Framework C# compiler was not found"
}

$TempRoot = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$Work = Join-Path $TempRoot "offgrid-runtime-tamper"
$Launch = Join-Path $Work "launch"
$Runtime = Join-Path $Work "runtime\python"
$RuntimeLib = Join-Path $Runtime "lib"
$PythonExe = Join-Path $Runtime "python.exe"
$SourcePath = Join-Path $Work "marker-python.cs"
$Marker = Join-Path $Work "private-python-ran.txt"
$OutputPath = Join-Path $Work "launcher-output.txt"
$Runner = Join-Path $Work "run-offgrid.cmd"

Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Launch, $RuntimeLib | Out-Null
Copy-Item -LiteralPath $Bat -Destination (Join-Path $Work "OffGrid.bat")
Copy-Item -LiteralPath $LaunchBat -Destination (Join-Path $Launch "offgrid.bat")
Copy-Item -LiteralPath $Bootstrap -Destination (Join-Path $Launch "bootstrap.ps1")
$FixtureBat = Join-Path $Work "OffGrid.bat"
$FixtureBootstrap = Join-Path $Launch "bootstrap.ps1"

# This is a real executable, not a text file named python.exe. It writes the
# marker only if the launcher actually starts the private runtime.
$SourceText = @'
using System;
using System.IO;

public static class MarkerPython
{
    public static int Main(string[] args)
    {
        string marker = Environment.GetEnvironmentVariable("OFFGRID_TEST_MARKER");
        if (!String.IsNullOrEmpty(marker))
        {
            File.WriteAllText(marker, "private runtime executed\n");
        }
        return 0;
    }
}
'@
Set-Content -LiteralPath $SourcePath -Value $SourceText -Encoding Ascii
Set-Content -LiteralPath (Join-Path $RuntimeLib "os.py") -Value "value = 1`n" -Encoding Ascii

Push-Location -LiteralPath $Runtime
try {
    $CompileOutput = & $Csc /nologo /target:exe /out:python.exe $SourcePath 2>&1
    $CompileExit = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($CompileExit -ne 0 -or -not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
    throw "could not compile the marker python.exe:`n$($CompileOutput | Out-String)"
}
Remove-Item -LiteralPath $Marker -Force -ErrorAction SilentlyContinue

$DigestCode = @'
import sys
from offgrid import runtime_identity
print(runtime_identity.tree_digest(sys.argv[1]).digest)
'@
Push-Location -LiteralPath $RepoRoot
try {
    $DigestOutput = (& $Python -c $DigestCode $Runtime 2>&1 | Out-String).Trim()
    $DigestExit = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($DigestExit -ne 0 -or $DigestOutput -notmatch "^[0-9a-f]{64}$") {
    throw "could not compute the runtime tree digest:`n$DigestOutput"
}
$Expected = $DigestOutput
# The copied bootstrap reads the fixture digest table next to it. Remove
# inherited overrides so this fixture exercises the same file route as a real
# install without touching the repository launcher.
$DigestKey = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") {
    "windows-arm64"
} else {
    "windows-x64"
}
Set-Content -LiteralPath (Join-Path $Launch "python-tree-digests.txt") -Value @(
    "$DigestKey $Expected"
) -Encoding Ascii

Remove-Item Env:OFFGRID_RUNTIME_TREE_DIGEST -ErrorAction SilentlyContinue
$env:OFFGRID_TEST_MARKER = $Marker
$env:OFFGRID_ENDPOINT = "http://127.0.0.1:1/v1"
$env:OFFGRID_NO_SERVER = "1"

# Prove the expected digest matches before the tamper, and that verification
# itself never starts the marker binary.
$Before = & $PowerShell -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $FixtureBootstrap -VerifyOnly -RuntimePath $Runtime 2>&1
$BeforeExit = $LASTEXITCODE
if ($BeforeExit -ne 0) {
    throw "the untampered private runtime did not verify:`n$($Before | Out-String)"
}
if (Test-Path -LiteralPath $Marker) {
    throw "runtime verification executed the private python.exe"
}

# Change a file after recording the digest. The canonical tree digest must
# change, while the private binary remains the executable that writes the marker.
Add-Content -LiteralPath (Join-Path $RuntimeLib "os.py") -Value "# tampered after fingerprinting" -Encoding Ascii

# Hide system Python so a broken private-runtime path cannot accidentally
# succeed through the runner's installed interpreter. Keep Windows PowerShell
# available because the batch launcher invokes it for verification.
$ShimDir = Join-Path $Work "no-python"
New-Item -ItemType Directory -Force -Path $ShimDir | Out-Null
$PythonShim = @'
@echo off
exit /b 1
'@
foreach ($name in @("python", "python3", "py")) {
    Set-Content -LiteralPath (Join-Path $ShimDir "$name.cmd") -Value $PythonShim -Encoding Ascii
}
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Remove-Item Env:PYTHONSTARTUP -ErrorAction SilentlyContinue
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
$KeptPath = @(
    $env:PATH -split ";" |
        Where-Object { $_ -and $_ -notmatch "(?i)python|windowsapps" }
)
$SystemPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0"
if (Test-Path -LiteralPath $SystemPowerShell -PathType Container) {
    $KeptPath += $SystemPowerShell
}
$env:PATH = $ShimDir + ";" + ($KeptPath -join ";")
$LauncherPowerShell = Get-Command powershell -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $LauncherPowerShell) {
    throw "the launcher cannot find powershell on PATH"
}

Set-Content -LiteralPath $Runner -Encoding Ascii -Value @(
    "@echo off",
    "call `"$FixtureBat`" --version < nul",
    "exit /b %errorlevel%"
)
Push-Location -LiteralPath $Work
try {
    $Output = & $env:ComSpec /d /c ".\run-offgrid.cmd" 2>&1
    $LauncherExit = $LASTEXITCODE
    $Text = ($Output | Out-String)
} finally {
    Pop-Location
}
Set-Content -LiteralPath $OutputPath -Value $Text -Encoding Ascii

if (Test-Path -LiteralPath $Marker) {
    throw "the launcher executed the tampered private python.exe and wrote $Marker`n$Text"
}
if ($LauncherExit -eq 0) {
    throw "OffGrid.bat succeeded after the private runtime tree was tampered`n$Text"
}
if ($Text -notmatch "private Python runtime failed its integrity check") {
    throw "OffGrid.bat did not report the integrity failure:`n$Text"
}

# Positive control: the binary really does write the marker when it is run
# directly. The launcher's failure above was therefore caused by verification,
# not by a no-op fixture.
Remove-Item -LiteralPath $Marker -Force -ErrorAction SilentlyContinue
& $PythonExe
$DirectExit = $LASTEXITCODE
if ($DirectExit -ne 0 -or -not (Test-Path -LiteralPath $Marker -PathType Leaf)) {
    throw "the marker python.exe did not write its marker when run directly"
}
Remove-Item -LiteralPath $Marker -Force -ErrorAction SilentlyContinue

Write-Host "Windows private-runtime tamper test passed."
Write-Host "  expected tree digest: $Expected"
Write-Host "  tampered launcher exit: $LauncherExit (expected non-zero)"
Write-Host "  marker absent before verification failed: yes"
Write-Host "  marker written by a direct run: yes"
