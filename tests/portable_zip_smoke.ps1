# Portable release smoke test (Windows).
#
# Expand the actual offgrid-portable.zip, verify the expected layout and the
# Unix execute bits recorded in the archive, then run the existing first-run
# Windows smoke test against the extracted folder. That test hides Python,
# launches OffGrid.bat, and stops at needs-model without downloading weights.

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Zip,
    [int]$TimeoutSeconds = 900,
    [string]$RuntimeArchive = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $Zip -PathType Leaf)) {
    throw "Portable zip not found: $Zip"
}
$Zip = (Resolve-Path -LiteralPath $Zip).Path
$TempRoot = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$Work = Join-Path $TempRoot "offgrid-portable-smoke"

Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Work | Out-Null
Expand-Archive -LiteralPath $Zip -DestinationPath $Work -Force

$TopLevel = @(Get-ChildItem -LiteralPath $Work -Force)
if ($TopLevel.Count -ne 1 -or -not $TopLevel[0].PSIsContainer) {
    throw "expected exactly one top-level folder in the zip, found $($TopLevel.Count) entries"
}
$Root = $TopLevel[0].FullName
if ($TopLevel[0].Name -notlike "offgrid-*") {
    throw "unexpected top-level folder in the zip: $($TopLevel[0].Name)"
}

$Required = @(
    "README-FIRST.txt",
    "README.md",
    "CHANGELOG.md",
    "LICENSE",
    "pyproject.toml",
    "OffGrid.bat",
    "offgrid.pyz",
    "offgrid\cli.py",
    "offgrid\preflight.py",
    "offgrid\web\setup.html",
    "launch\offgrid.bat",
    "launch\bootstrap.ps1",
    "launch\bootstrap.sh",
    "scripts\setup_usb.py",
    "scripts\termux_setup.sh",
    "scripts\termux_hub.sh",
    "scripts\termux_battery.py",
    "scripts\termux_charge.py",
    "docs\TERMUX_HUB.md",
    "docs\RUNTIME_UPDATE.md",
    "docs\CODING_BENCHMARK.md",
    "docs\WHATS_NEW.md",
    "scripts\windows_diagnostics.bat",
    "scripts\windows_diagnostics.ps1",
    "scripts\windows_fleet_peer.vbs",
    "scripts\windows_fleet_startup.ps1"
)
foreach ($relative in $Required) {
    $path = Join-Path $Root $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "missing from extracted zip: $relative"
    }
}

# Windows has no POSIX execute bit on extracted files. Check the mode metadata
# inside the ZIP itself, so a release built without executable launchers still
# fails this Windows job rather than only the macOS/Linux jobs.
if (-not ("System.IO.Compression.ZipFile" -as [type])) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
}
$Archive = [System.IO.Compression.ZipFile]::OpenRead($Zip)
try {
    foreach ($relative in @(
        "OffGrid.sh",
        "OffGrid.command",
        "launch/offgrid.sh",
        "launch/offgrid.command",
        "scripts/termux_setup.sh",
        "scripts/termux_hub.sh",
        "scripts/termux_battery.py",
        "scripts/termux_charge.py",
        "offgrid.pyz"
    )) {
        $entryName = "$($TopLevel[0].Name)/$relative"
        $Entry = $Archive.GetEntry($entryName)
        if ($null -eq $Entry) {
            throw "missing from zip: $relative"
        }
        $Mode = ($Entry.ExternalAttributes -shr 16) -band 0x1FF
        if (($Mode -band 0x49) -ne 0x49) {
            throw "portable zip lost the executable bit for $relative (mode $Mode)"
        }
    }
} finally {
    $Archive.Dispose()
}

$Weights = @(
    Get-ChildItem -LiteralPath $Root -Filter "*.gguf" -Recurse -File -ErrorAction SilentlyContinue
)
if ($Weights.Count -gt 0) {
    throw "portable zip unexpectedly contains model weights"
}
if (Test-Path -LiteralPath (Join-Path $Root "runtime\python") -PathType Container) {
    throw "portable zip unexpectedly contains a Python runtime"
}

# The hosted Windows runner corrupts the GitHub release asset download. CI
# supplies the pinned archive from a Linux job; the bootstrap still verifies
# its checksum and tree digest before using it.
if ($RuntimeArchive) {
    if (-not (Test-Path -LiteralPath $RuntimeArchive -PathType Leaf)) {
        throw "Runtime archive not found: $RuntimeArchive"
    }
    $RuntimeDownloadDir = Join-Path $Root ".downloads"
    New-Item -ItemType Directory -Force -Path $RuntimeDownloadDir | Out-Null
    Copy-Item -LiteralPath (Resolve-Path -LiteralPath $RuntimeArchive).Path -Destination (Join-Path $RuntimeDownloadDir "python-runtime.tar.gz") -Force
}

# The batch files are the Windows entry points. They do not need POSIX mode
# bits, but an empty or truncated launcher is still a broken release.
foreach ($relative in @("OffGrid.bat", "launch\offgrid.bat", "launch\bootstrap.ps1")) {
    $item = Get-Item -LiteralPath (Join-Path $Root $relative)
    if ($item.Length -eq 0) {
        throw "empty launcher after extraction: $relative"
    }
}

Write-Host "Extracted portable release: $Root"
Write-Host "Layout and archive executable bits verified."
& (Join-Path $PSScriptRoot "windows_easy_smoke.ps1") `
    -RepoRoot $Root `
    -TimeoutSeconds $TimeoutSeconds
