# Focused regression test for the Windows launcher hash helper.
#
# OffGrid.bat starts Windows PowerShell 5.1. When the Windows CI smoke test
# runs under PowerShell 7, the child process starts with the PowerShell 7
# environment, including its module path. The launcher must hash with .NET,
# not with a cmdlet that can fail to load in that host.
#
# This test extracts the real Get-Sha256 and Test-Checksum functions from
# launch/bootstrap.ps1, runs them in Windows PowerShell 5.1, and makes a fake
# Get-FileHash throw. A return to Get-FileHash fails the test even when the
# cmdlet happens to load on the runner.
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($PSVersionTable.PSEdition -ne "Core") {
    throw "Run this test under PowerShell 7, as the Windows CI job does."
}

$Bootstrap = Join-Path $RepoRoot "launch\bootstrap.ps1"
$PowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
foreach ($path in @($Bootstrap, $PowerShell)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "required file was not found: $path"
    }
}

$TempRoot = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$Work = Join-Path $TempRoot "offgrid-bootstrap-checksum"
Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $Work | Out-Null

try {
    $Payload = Join-Path $Work "python-runtime.tar.gz"
    $bytes = [byte[]]::new(8192)
    for ($i = 0; $i -lt $bytes.Length; $i++) {
        $bytes[$i] = [byte](($i * 31 + 7) % 251)
    }
    [IO.File]::WriteAllBytes($Payload, $bytes)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $digest = $sha.ComputeHash($bytes)
    } finally {
        $sha.Dispose()
    }
    $Expected = ([BitConverter]::ToString($digest) -replace "-", "").ToLowerInvariant()
    $Wrong = "0" * 64

    $Harness = Join-Path $Work "harness.ps1"
    $HarnessText = @'
param(
    [string]$Bootstrap,
    [string]$Payload,
    [string]$Expected,
    [string]$Wrong,
    [string]$ParentModulePath
)
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSEdition -ne "Desktop") {
    throw "the launcher host must be Windows PowerShell 5.1"
}

# Apply the module path from the PowerShell 7 parent. This is the value the
# launcher host inherits when the CI smoke test starts OffGrid.bat.
$env:PSModulePath = $ParentModulePath
if ($env:PSModulePath -ne $ParentModulePath) {
    throw "could not apply the inherited module path"
}

# When PowerShell 7 supplies PSModulePath, 5.1 can fail to load a cmdlet from
# Microsoft.PowerShell.Utility. Simulate that here so a return to Get-FileHash
# is caught even on machines where the cmdlet happens to load.
function Get-FileHash {
    throw "Get-FileHash must not be used by the launcher"
}

$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $Bootstrap,
    [ref]$tokens,
    [ref]$parseErrors
)
if ($parseErrors.Count -ne 0) {
    throw "bootstrap.ps1 did not parse"
}
$definitions = @(
    $ast.FindAll(
        { param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] },
        $true
    ) | Where-Object { $_.Name -in @("Get-Sha256", "Test-Checksum") }
)
if ($definitions.Count -ne 2) {
    throw "expected Get-Sha256 and Test-Checksum in bootstrap.ps1"
}
foreach ($definition in $definitions) {
    . ([scriptblock]::Create($definition.Extent.Text))
}

$actual = Get-Sha256 $Payload
if ($actual -ne $Expected) {
    throw "Get-Sha256 returned $actual, expected $Expected"
}

$records = @(Test-Checksum $Payload $Expected 6>&1)
$text = (($records | Out-String) -replace "\s+", " ")
if ($records -notcontains $true) {
    throw "Test-Checksum rejected a valid hash: $text"
}
if ($text -match "does not match|cannot compute") {
    throw "Test-Checksum reported a valid hash as bad: $text"
}

$records = @(Test-Checksum $Payload $Wrong 6>&1)
$text = (($records | Out-String) -replace "\s+", " ")
if ($records -notcontains $false) {
    throw "Test-Checksum accepted a wrong hash"
}
if ($text -notmatch "does not match") {
    throw "Test-Checksum did not report the mismatch: $text"
}
if ($text -notmatch [regex]::Escape($Expected)) {
    throw "Test-Checksum did not report the actual hash: $text"
}
if ($text -notmatch [regex]::Escape($Wrong)) {
    throw "Test-Checksum did not report the expected hash: $text"
}

# A file that cannot be opened must report the exception, not a false mismatch.
$lock = [System.IO.File]::Open(
    $Payload,
    [System.IO.FileMode]::Open,
    [System.IO.FileAccess]::Read,
    [System.IO.FileShare]::None
)
try {
    $records = @(Test-Checksum $Payload $Expected 6>&1)
    $text = (($records | Out-String) -replace "\s+", " ")
} finally {
    $lock.Dispose()
}
if ($records -notcontains $false) {
    throw "Test-Checksum accepted an unreadable file"
}
if ($text -notmatch "cannot compute the SHA-256") {
    throw "Test-Checksum did not report the hashing error: $text"
}
if ($text -notmatch "error:") {
    throw "Test-Checksum did not report the exception: $text"
}
if ($text -match "does not match") {
    throw "Test-Checksum called a hashing error a mismatch: $text"
}
if ([string]::IsNullOrWhiteSpace($script:ChecksumError)) {
    throw "Test-Checksum did not record the exception"
}

Write-Output "PowerShell 7 module path: $ParentModulePath"
Write-Output "Windows PowerShell host: $($PSVersionTable.PSVersion) $($PSVersionTable.PSEdition)"
Write-Output "Windows PowerShell module path: $env:PSModulePath"
Write-Output "actual SHA-256: $Expected"
Write-Output "mismatch and exception diagnostics: yes"
'@
    Set-Content -LiteralPath $Harness -Value $HarnessText -Encoding Ascii

    $output = & $PowerShell -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass `
        -File $Harness -Bootstrap $Bootstrap -Payload $Payload -Expected $Expected -Wrong $Wrong `
        -ParentModulePath $env:PSModulePath 2>&1
    $exit = $LASTEXITCODE
    $text = ($output | Out-String)
    if ($exit -ne 0) {
        throw "the Windows PowerShell 5.1 harness failed (exit $exit):`n$text"
    }
    Write-Host $text.Trim()

    # Run the real archive branch. A locked archive must report the exception and
    # keep the file. A wrong expected hash must report both hashes. The old code
    # returned false for both cases and called each one a mismatch.
    $Fixture = Join-Path $Work "fixture"
    $FixtureLaunch = Join-Path $Fixture "launch"
    $FixtureArchive = Join-Path $Fixture ".downloads\python-runtime.tar.gz"
    New-Item -ItemType Directory -Force -Path $FixtureLaunch, (Split-Path -Parent $FixtureArchive) | Out-Null
    Copy-Item -LiteralPath $Bootstrap -Destination (Join-Path $FixtureLaunch "bootstrap.ps1")
    $FixtureBootstrap = Join-Path $FixtureLaunch "bootstrap.ps1"
    [IO.File]::WriteAllText($FixtureArchive, "checksum fixture")
    $fixtureSha = [Security.Cryptography.SHA256]::Create()
    try {
        $fixtureStream = [IO.File]::OpenRead($FixtureArchive)
        try {
            $fixtureDigest = $fixtureSha.ComputeHash($fixtureStream)
        } finally {
            $fixtureStream.Dispose()
        }
    } finally {
        $fixtureSha.Dispose()
    }
    $FixtureExpected = ([BitConverter]::ToString($fixtureDigest) -replace "-", "").ToLowerInvariant()
    $FixtureWrong = "0" * 64
    $TreeDigest = "0" * 64

    $output = & $PowerShell -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass `
        -File $FixtureBootstrap -Url "http://127.0.0.1:1/offgrid-test.tar.gz" `
        -Sha256 $FixtureWrong -TreeDigest $TreeDigest 2>&1
    $exit = $LASTEXITCODE
    $text = ($output | Out-String)
    if ($exit -eq 0) {
        throw "a wrong archive hash did not stop the bootstrap"
    }
    if ($text -notmatch "does not match") {
        throw "the real archive branch did not report the mismatch:`n$text"
    }
    if ($text -notmatch [regex]::Escape($FixtureExpected) -or
        $text -notmatch [regex]::Escape($FixtureWrong)) {
        throw "the real archive branch did not report both hashes:`n$text"
    }

    [IO.File]::WriteAllText($FixtureArchive, "checksum fixture")
    $lock = [IO.File]::Open(
        $FixtureArchive,
        [IO.FileMode]::Open,
        [IO.FileAccess]::Read,
        [IO.FileShare]::None
    )
    try {
        $output = & $PowerShell -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass `
            -File $FixtureBootstrap -Url "http://127.0.0.1:1/offgrid-test.tar.gz" `
            -Sha256 $FixtureExpected -TreeDigest $TreeDigest 2>&1
        $exit = $LASTEXITCODE
        $text = ($output | Out-String)
    } finally {
        $lock.Dispose()
    }
    if ($exit -eq 0) {
        throw "a locked archive did not stop the bootstrap"
    }
    if ($text -notmatch "cannot compute the SHA-256") {
        throw "the real archive branch did not report the hashing error:`n$text"
    }
    if ($text -notmatch "error:") {
        throw "the real archive branch did not report the exception:`n$text"
    }
    if ($text -match "does not match") {
        throw "the real archive branch called a hashing error a mismatch:`n$text"
    }
    if ($text -notmatch "The archive is kept") {
        throw "the real archive branch did not say it kept the archive:`n$text"
    }
    if (-not (Test-Path -LiteralPath $FixtureArchive -PathType Leaf)) {
        throw "the real archive branch deleted a locked archive"
    }
    Write-Host "archive branch: mismatch and locked-archive diagnostics checked"
} finally {
    Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
}

# The last native run is expected to fail (the locked archive), so clear its
# exit code. An assertion failure throws before this point.
exit 0
