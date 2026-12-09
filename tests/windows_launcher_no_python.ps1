# Fast Windows launcher test for a machine with no system Python.
#
# This executes the public OffGrid.bat twice:
#   1. alone, to assert the missing-layout message;
#   2. with a valid launcher layout, failing Python command shims and a
#      bootstrap stub, to assert the private-runtime route.
#
# The bootstrap stub exits non-zero and writes a marker instead of downloading
# anything. This keeps the test fast and ensures it never downloads the private
# runtime or model weights. The separate windows_easy_smoke.ps1 job
# exercises the real private-runtime download and setup page.
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $false

$RepoRoot = [IO.Path]::GetFullPath($RepoRoot)
$Bat = Join-Path $RepoRoot "OffGrid.bat"
if (-not (Test-Path -LiteralPath $Bat -PathType Leaf)) {
    throw "OffGrid.bat was not found at $Bat"
}
$LaunchBat = Join-Path $RepoRoot "launch\offgrid.bat"
if (-not (Test-Path -LiteralPath $LaunchBat -PathType Leaf)) {
    throw "launch\offgrid.bat was not found at $LaunchBat"
}

$TempRoot = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$WorkRoot = Join-Path $TempRoot "offgrid-launcher-no-python"
$ShimDir = Join-Path $WorkRoot "no-python"
Remove-Item -LiteralPath $WorkRoot -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $ShimDir | Out-Null

# Hide Python and the Microsoft Store aliases before the launcher probes them.
# Failing shims sit first on PATH so a runner's preinstalled interpreter cannot
# make the private-runtime route pass accidentally.
$KeptPath = @(
    $env:PATH -split ";" |
        Where-Object { $_ -and $_ -notmatch "(?i)python|windowsapps" }
)
$SystemPowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0"
if (Test-Path -LiteralPath $SystemPowerShell -PathType Container) {
    $KeptPath += $SystemPowerShell
}
$env:PATH = $ShimDir + ";" + ($KeptPath -join ";")
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Remove-Item Env:PYTHONSTARTUP -ErrorAction SilentlyContinue
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
$env:OFFGRID_ENDPOINT = "http://127.0.0.1:1/v1"
$env:OFFGRID_NO_SERVER = "1"

$PythonShim = @'
@echo off
echo OffGrid launcher test: system Python is intentionally unavailable. 1>&2
exit /b 1
'@
foreach ($name in @("python", "python3", "py")) {
    Set-Content -LiteralPath (Join-Path $ShimDir "$name.cmd") -Value $PythonShim -Encoding Ascii
}

function Assert-Contains {
    param([string]$Text, [string]$Needle)
    if (-not $Text.Contains($Needle)) {
        throw "launcher output did not contain '$Needle'`n$Text"
    }
}

function Invoke-OffGrid {
    param([string]$WorkDir, [string]$Launcher)
    # A tiny runner avoids nested-quote ambiguity in cmd /c and feeds `nul` to
    # the launcher's final pause. Both streams stay in the captured output.
    $Runner = Join-Path $WorkDir "run-offgrid.cmd"
    Set-Content -LiteralPath $Runner -Encoding Ascii -Value @(
        "@echo off",
        "call `"$Launcher`" < nul",
        "exit /b %errorlevel%"
    )
    Push-Location $WorkDir
    try {
        $output = & $env:ComSpec /d /c ".\run-offgrid.cmd" 2>&1
        $exit = $LASTEXITCODE
        $text = ($output | Out-String)
    } finally {
        Pop-Location
    }
    return [pscustomobject]@{
        ExitCode = $exit
        Output = $text
    }
}

function Assert-NoSystemPython {
    foreach ($name in @("python", "python3", "py")) {
        $resolved = @(& "$env:SystemRoot\System32\where.exe" $name 2>$null)
        if ($LASTEXITCODE -eq 0 -and $resolved.Count -gt 0) {
            $first = [string]$resolved[0]
            if (-not $first.StartsWith($ShimDir, [StringComparison]::OrdinalIgnoreCase)) {
                throw "system $name is still first on PATH: $first"
            }
        }
        & $env:ComSpec /d /c "$name --version" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            throw "the test shim for $name did not fail"
        }
    }
}

# 1. The public launcher must explain a partial extraction without needing
# Python or trying to download anything.
$MissingDir = Join-Path $WorkRoot "missing-layout"
New-Item -ItemType Directory -Force -Path $MissingDir | Out-Null
Copy-Item -LiteralPath $Bat -Destination (Join-Path $MissingDir "OffGrid.bat")
Assert-NoSystemPython
$missing = Invoke-OffGrid -WorkDir $MissingDir -Launcher (Join-Path $MissingDir "OffGrid.bat")
if ($missing.ExitCode -eq 0) {
    throw "OffGrid.bat succeeded without its launch folder.`n$($missing.Output)"
}
Assert-Contains $missing.Output "launch\offgrid.bat is missing"
Assert-Contains $missing.Output "Extract the whole zip"
Assert-Contains $missing.Output "Extract the whole zip first"
if (Test-Path -LiteralPath (Join-Path $MissingDir "launch")) {
    throw "the missing-layout test unexpectedly created a launch folder"
}

# 2. A complete layout with no usable system Python must reach the
# private-runtime branch and invoke launch\bootstrap.ps1. The stub records the
# call and exits before any network access or model download.
$RuntimeDir = Join-Path $WorkRoot "runtime-route"
$RuntimeLaunch = Join-Path $RuntimeDir "launch"
New-Item -ItemType Directory -Force -Path $RuntimeLaunch | Out-Null
Copy-Item -LiteralPath $Bat -Destination (Join-Path $RuntimeDir "OffGrid.bat")
Copy-Item -LiteralPath $LaunchBat -Destination (Join-Path $RuntimeLaunch "offgrid.bat")
$BootstrapStub = @'
param()
Set-Content -LiteralPath (Join-Path $PSScriptRoot "bootstrap-ran.txt") -Value "called" -Encoding Ascii
exit 1
'@
Set-Content -LiteralPath (Join-Path $RuntimeLaunch "bootstrap.ps1") -Value $BootstrapStub -Encoding Ascii

$route = Invoke-OffGrid -WorkDir $RuntimeDir -Launcher (Join-Path $RuntimeDir "OffGrid.bat")
if ($route.ExitCode -eq 0) {
    throw "OffGrid.bat reported success after the private runtime setup was blocked.`n$($route.Output)"
}
Assert-Contains $route.Output "first run needs a private Python runtime."
Assert-Contains $route.Output "It will be downloaded into this folder"
Assert-Contains $route.Output "could not set up its private Python runtime"
Assert-Contains $route.Output "tick Unblock"

$Marker = Join-Path $RuntimeLaunch "bootstrap-ran.txt"
if (-not (Test-Path -LiteralPath $Marker -PathType Leaf)) {
    throw "the private-runtime route did not invoke launch\bootstrap.ps1`n$($route.Output)"
}
if (Test-Path -LiteralPath (Join-Path $RuntimeDir "runtime\python\python.exe")) {
    throw "the blocked route created a private Python runtime"
}
if (Test-Path -LiteralPath (Join-Path $RuntimeDir "models")) {
    throw "the blocked route created a models folder"
}
if (Test-Path -LiteralPath (Join-Path $RuntimeDir ".downloads")) {
    throw "the blocked route left a downloads folder"
}

Write-Host ""
Write-Host "Windows launcher without Python passed."
Write-Host "  missing layout exit: $($missing.ExitCode) (expected non-zero)"
Write-Host "  private-runtime route exit: $($route.ExitCode) (expected non-zero)"
Write-Host "  bootstrap marker: $Marker"
exit 0
