# Download a private Python runtime into this OffGrid folder on first launch.
# It is used only by OffGrid and is never installed system-wide.
[CmdletBinding()]
param(
    [string]$Url = "",
    [string]$Sha256 = "",
    [switch]$VerifyOnly,
    [string]$RuntimePath = "",
    [string]$TreeDigest = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = Split-Path -Parent $PSScriptRoot
$Runtime = Join-Path $Root "runtime\python"
$Python = Join-Path $Runtime "python.exe"
$DownloadDir = Join-Path $Root ".downloads"
$Archive = Join-Path $DownloadDir "python-runtime.tar.gz"
$Part = "$Archive.part"
$Temporary = Join-Path $Root "runtime\python-bootstrap"
$Staging = Join-Path $Root "runtime\python-staged"
$Old = Join-Path $Root "runtime\python-old"

function Test-PrivatePython {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }
    try {
        & $Path -c "import sys;raise SystemExit(0 if sys.version_info >= (3,9) else 1)" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Get-Sha256 {
    param([string]$Path)
    # Hash directly with .NET.  Do not use Get-FileHash: when this script is
    # started from PowerShell 7, the child Windows PowerShell 5.1 inherits the
    # PowerShell 7 PSModulePath and can fail to resolve the cmdlet.  The
    # launcher must not depend on cmdlet autoloading.  Test-Checksum reports
    # that error instead of treating a valid archive as corrupt.
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $sha = [System.Security.Cryptography.SHA256]::Create()
        try {
            $bytes = $sha.ComputeHash($stream)
        } finally {
            $sha.Dispose()
        }
    } finally {
        $stream.Dispose()
    }
    return ([System.BitConverter]::ToString($bytes) -replace "-", "").ToLowerInvariant()
}

function Test-Checksum {
    param([string]$Path, [string]$Expected)
    # Callers use this to tell a read error from a real hash mismatch.
    $script:ChecksumError = ""
    if (-not $Expected -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }
    try {
        $actual = Get-Sha256 $Path
    } catch {
        $script:ChecksumError = $_.Exception.Message
        Write-Host "OffGrid: cannot compute the SHA-256 of $Path."
        Write-Host "  error: $($_.Exception.Message)"
        return $false
    }
    $wanted = $Expected.Trim().ToLowerInvariant()
    if ($actual -ne $wanted) {
        Write-Host "OffGrid: the SHA-256 of $Path does not match."
        Write-Host "  expected: $wanted"
        Write-Host "  actual:   $actual"
        return $false
    }
    return $true
}

function Get-DigestKey {
    if ($env:OS -eq "Windows_NT") {
        if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") {
            return "windows-arm64"
        }
        if ($env:PROCESSOR_ARCHITECTURE -eq "AMD64" -or
            $env:PROCESSOR_ARCHITEW6432 -eq "AMD64") {
            return "windows-x64"
        }
        return ""
    }
    # A POSIX PowerShell host is useful for tests; production uses the Windows
    # branch above.  Keep the same uname spelling as bootstrap.sh.
    try {
        $system = (& uname -s 2>$null).ToLowerInvariant()
        $machine = (& uname -m 2>$null).ToLowerInvariant()
    } catch {
        return ""
    }
    if ($machine -eq "aarch64" -or $machine -eq "arm64") {
        $machine = "arm64"
    } elseif ($machine -eq "x86_64" -or $machine -eq "amd64") {
        $machine = "x64"
    } else {
        return ""
    }
    if ($system -eq "darwin" -or $system -eq "linux") {
        return "$system-$machine"
    }
    return ""
}

function Get-ExpectedTreeDigest {
    param([string]$Key)
    if ($TreeDigest) {
        $value = $TreeDigest
    } elseif ($env:OFFGRID_RUNTIME_TREE_DIGEST) {
        $value = $env:OFFGRID_RUNTIME_TREE_DIGEST
    } else {
        $path = Join-Path $PSScriptRoot "python-tree-digests.txt"
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "the Python runtime digest file is missing: $path"
        }
        $value = ""
        foreach ($line in Get-Content -LiteralPath $path) {
            if ($line -match '^\s*#') {
                continue
            }
            if ($line -match '^\s*([^\s#]+)\s+([0-9A-Fa-f]{64})\s*$') {
                if ($Matches[1] -eq $Key) {
                    if ($value) {
                        throw "the Python runtime digest file has more than one entry for $Key"
                    }
                    $value = $Matches[2]
                }
            } elseif ($line.Trim()) {
                throw "the Python runtime digest file has a malformed entry"
            }
        }
    }
    if (-not $value) {
        throw "no valid Python runtime digest is available for $Key"
    }
    $candidate = "$value".Trim().ToLowerInvariant()
    if ($candidate -notmatch '^[0-9a-f]{64}$') {
        throw "the Python runtime digest file has a malformed entry for $Key"
    }
    return $candidate
}

function Test-Link {
    param([object]$Item)
    # Hard links are regular files; only reparse-point links are symlinks.
    return (($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)
}

# Compute offgrid-tree-v1 without starting the runtime.  Keep this in sync with
# offgrid/runtime_identity.py:tree_digest().
function Get-TreeDigest {
    param([string]$Root)

    $RootItem = Get-Item -LiteralPath $Root -Force -ErrorAction Stop
    if (Test-Link $RootItem) {
        throw "root must not be a symlink: $Root"
    }
    if (-not $RootItem.PSIsContainer) {
        throw "root is not a directory: $Root"
    }
    $RootPath = [IO.Path]::GetFullPath($RootItem.FullName)

    $Utf8 = [Text.UTF8Encoding]::new($false)
    $Body = [IO.MemoryStream]::new()
    $Sha256 = [Security.Cryptography.SHA256]::Create()
    try {
        function Add-Text {
            param([string]$Text)
            $Bytes = $Utf8.GetBytes($Text)
            $Body.Write($Bytes, 0, $Bytes.Length)
        }

        function Get-SortedItems {
            param([object[]]$Items)
            if ($Items.Count -eq 0) {
                return @()
            }
            return @(
                $Items | Sort-Object -Property @{
                    Expression = { [BitConverter]::ToString($Utf8.GetBytes([string]$_.Name)) }
                }
            )
        }

        function Join-Relative {
            param([string]$Prefix, [string]$Name)
            if ($Prefix.Length -eq 0) {
                return $Name
            }
            return "$Prefix/$Name"
        }

        function Test-ExcludedPath {
            param([string]$Relative)
            return (($Relative -split "/") -ccontains "__pycache__")
        }

        function Test-ExcludedFile {
            param([string]$Name, [string]$Relative)
            if ($Name -ceq ".offgrid-runtime.json") {
                return $true
            }
            if ($Name.EndsWith(".pyc", [StringComparison]::Ordinal) -or
                $Name.EndsWith(".pyo", [StringComparison]::Ordinal)) {
                return $true
            }
            return Test-ExcludedPath $Relative
        }

        function Test-Executable {
            param([string]$Path)
            if ($env:OS -eq "Windows_NT") {
                # CPython's win32_stat marks these extensions S_IEXEC even
                # though Windows has no POSIX mode bits.
                $extension = [IO.Path]::GetExtension($Path).ToLowerInvariant()
                return @(".exe", ".bat", ".cmd", ".com") -contains $extension
            }
            try {
                $Mode = [IO.File]::GetUnixFileMode($Path)
                return (([int]$Mode -band 0x49) -ne 0)
            } catch {
                throw "cannot read Unix mode for: $Path"
            }
        }

        function Test-LinkDirectory {
            param([object]$Item)
            if (-not (Test-Link $Item)) {
                return $false
            }
            if ($Item.PSIsContainer) {
                return $true
            }
            # Windows PowerShell 5.1 can report a directory symlink without
            # PSIsContainer.  Directory.Exists follows the link, so it
            # distinguishes that case from a broken link.
            try {
                return [IO.Directory]::Exists($Item.FullName)
            } catch {
                return $false
            }
        }

        function Get-LinkTarget {
            param([object]$Item)
            $Target = $null
            if ($Item.PSObject.Properties["LinkTarget"] -and
                $null -ne $Item.LinkTarget) {
                $Target = $Item.LinkTarget
            } elseif ($Item.PSObject.Properties["Target"] -and
                $null -ne $Item.Target) {
                $Target = $Item.Target
            }
            if ($null -eq $Target) {
                throw "cannot read symlink target: $($Item.FullName)"
            }
            $Targets = @($Target)
            if ($Targets.Count -ne 1) {
                throw "symlink has multiple targets: $($Item.FullName)"
            }
            return [string]$Targets[0]
        }

        function Add-FileRecord {
            param([string]$Path, [string]$Relative, [string]$Executable)
            $Info = [IO.FileInfo]::new($Path)
            $Size = $Info.Length
            $Stream = [IO.File]::OpenRead($Path)
            try {
                $DigestBytes = $Sha256.ComputeHash($Stream)
            } finally {
                $Stream.Dispose()
            }
            $FileDigest = ([BitConverter]::ToString($DigestBytes)).Replace("-", "").ToLowerInvariant()
            $Line = [string]::Format(
                [Globalization.CultureInfo]::InvariantCulture,
                "f`t{0}`t{1}`t{2}`t{3}`n",
                $Relative,
                $Executable,
                $Size,
                $FileDigest
            )
            Add-Text $Line
        }

        function Add-SymlinkRecord {
            param([object]$Item, [string]$Relative)
            $Target = Get-LinkTarget $Item
            if ($Target.Length -eq 0) {
                throw "symlink has an empty target: $Relative"
            }
            if ($Target.StartsWith("/") -or $Target -match "^[A-Za-z]:") {
                throw "symlink has an absolute target: $Relative"
            }
            if ($Target.Contains("`t") -or $Target.Contains("`n")) {
                throw "symlink target contains a tab or newline: $Relative"
            }
            Add-Text $Target
        }

        function Walk-Tree {
            param([string]$Directory, [string]$Prefix)
            $Children = @(Get-ChildItem -LiteralPath $Directory -Force -ErrorAction Stop)
            $Files = @()
            $Directories = @()
            foreach ($Item in $Children) {
                $Name = [string]$Item.Name
                if ($Name.Contains("`t") -or $Name.Contains("`n")) {
                    throw "path contains a tab or newline: $Name"
                }
                $Relative = Join-Relative $Prefix $Name
                if (Test-Link $Item) {
                    if (Test-LinkDirectory $Item) {
                        throw "tree contains a symlinked directory: $Relative"
                    }
                    $Files += $Item
                } elseif ($Item.PSIsContainer) {
                    if ($Name -ceq "__pycache__") {
                        continue
                    }
                    $Directories += $Item
                } elseif ($Item -is [IO.FileInfo]) {
                    $Files += $Item
                } else {
                    throw "tree contains a non-regular entry: $Relative"
                }
            }

            foreach ($Item in (Get-SortedItems $Files)) {
                $Name = [string]$Item.Name
                $Relative = Join-Relative $Prefix $Name
                if (Test-ExcludedFile $Name $Relative) {
                    continue
                }
                if (Test-Link $Item) {
                    Add-SymlinkRecord $Item $Relative
                } else {
                    $Executable = if (Test-Executable $Item.FullName) { "x" } else { "-" }
                    Add-FileRecord $Item.FullName $Relative $Executable
                }
            }

            foreach ($Item in (Get-SortedItems $Directories)) {
                Walk-Tree $Item.FullName (Join-Relative $Prefix ([string]$Item.Name))
            }
        }

        Add-Text "offgrid-tree-v1`n"
        Walk-Tree $RootPath ""
        $Body.Position = 0
        $FinalDigestBytes = $Sha256.ComputeHash($Body)
        return ([BitConverter]::ToString($FinalDigestBytes)).Replace("-", "").ToLowerInvariant()
    } finally {
        $Body.Dispose()
        $Sha256.Dispose()
    }
}

function Test-RuntimeTree {
    param([string]$Path, [string]$Expected)
    try {
        $actual = Get-TreeDigest $Path
    } catch {
        Write-Host "OffGrid: the private Python runtime could not be read: $($_.Exception.Message)"
        return $false
    }
    if ($actual -ne $Expected) {
        Write-Host "OffGrid: the private Python runtime tree failed its integrity check."
        Write-Host "  expected: $Expected"
        Write-Host "  actual:   $actual"
        return $false
    }
    return $true
}

function Test-DiskSpace {
    try {
        $resolved = (Resolve-Path -LiteralPath $Root).Path
        $driveRoot = [System.IO.Path]::GetPathRoot($resolved)
        if (-not $driveRoot) {
            return
        }
        $drive = New-Object System.IO.DriveInfo -ArgumentList $driveRoot
        if ($drive.AvailableFreeSpace -lt 536870912) {
            Write-Host "OffGrid: not enough free disk space for the Python runtime."
            Write-Host "Free at least 512 MB and run OffGrid again. A partial download is kept."
            exit 1
        }
    } catch {
        # Unknown filesystem (for example a UNC path): let the download itself
        # report a disk-full error rather than refusing a valid location.
    }
}

function Get-ContentRangeStart {
    param([string]$Value)
    if ($Value -match "^\s*bytes\s+(\d+)-") {
        return [int64]$Matches[1]
    }
    throw "the server sent a malformed resume range"
}

function Invoke-CurlDownload {
    $WindowsCurl = Join-Path $env:SystemRoot "System32\curl.exe"
    if (Test-Path -LiteralPath $WindowsCurl -PathType Leaf) {
        $CurlPath = $WindowsCurl
    } else {
        $curl = Get-Command curl.exe -CommandType Application -ErrorAction SilentlyContinue
        if (-not $curl) {
            return $false
        }
        $CurlPath = $curl.Source
    }
    $attempt = 1
    while ($attempt -le 3) {
        $resume = 0
        if (Test-Path -LiteralPath $Part -PathType Leaf) {
            $resume = (Get-Item -LiteralPath $Part).Length
        }
        $arguments = @(
            "--fail",
            "--location",
            "--silent",
            "--show-error",
            "--retry", "2",
            "--retry-delay", "2",
            "--connect-timeout", "30",
            "--output", $Part
        )
        if ($resume -gt 0) {
            $arguments = @("--continue-at", "-") + $arguments
        }
        $arguments += $Url
        $previous = $ErrorActionPreference
        try {
            $ErrorActionPreference = "Continue"
            & $CurlPath @arguments 2>&1 | ForEach-Object { Write-Host $_ }
            $curlExit = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $previous
        }
        if (Test-Checksum $Part $ExpectedSha256) {
            Move-Item -LiteralPath $Part -Destination $Archive -Force
            return $true
        }
        if ($script:ChecksumError) {
            throw "cannot compute the SHA-256 of the downloaded Python runtime: $script:ChecksumError"
        }
        Remove-Item -LiteralPath $Part -Force -ErrorAction SilentlyContinue
        if ($attempt -ge 3) {
            if ($curlExit -eq 0) {
                throw "the SHA-256 checksum did not match"
            }
            throw "the download failed (curl exit $curlExit)"
        }
        Start-Sleep -Seconds $attempt
        $attempt += 1
    }
    return $false
}

function Invoke-Download {
    if (Invoke-CurlDownload) {
        return
    }
    $attempt = 1
    while ($attempt -le 3) {
        $resume = 0
        if (Test-Path -LiteralPath $Part -PathType Leaf) {
            $resume = (Get-Item -LiteralPath $Part).Length
        }
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.UserAgent = "offgrid-bootstrap/1"
        $request.Timeout = 120000
        $request.ReadWriteTimeout = 120000
        $request.AllowAutoRedirect = $true
        if ($resume -gt 0) {
            $request.AddRange($resume)
        }
        $response = $null
        try {
            $response = $request.GetResponse()
            $status = [int]$response.StatusCode
            $base = 0
            $mode = [System.IO.FileMode]::Create
            if ($resume -gt 0) {
                if ($status -eq 206) {
                    $contentRange = $response.Headers["Content-Range"]
                    $start = Get-ContentRangeStart $contentRange
                    if ($start -ne $resume) {
                        throw "the server sent a mismatched resume range"
                    }
                    $base = $resume
                    $mode = [System.IO.FileMode]::Append
                } elseif ($status -eq 200) {
                    # The server ignored Range. Do not append a second copy.
                    $base = 0
                    $mode = [System.IO.FileMode]::Create
                } else {
                    throw "the server returned HTTP $status"
                }
            }
            $length = [int64]$response.ContentLength
            $rangeTotal = 0
            if ($response.Headers["Content-Range"] -match "/(\d+)\s*$") {
                $rangeTotal = [int64]$Matches[1]
            }
            $total = 0
            if ($rangeTotal -gt 0) {
                $total = $rangeTotal
            } elseif ($length -ge 0) {
                $total = $base + $length
            }
            $done = [int64]$base
            $stream = $response.GetResponseStream()
            $output = $null
            try {
                $output = [System.IO.File]::Open(
                    $Part,
                    $mode,
                    [System.IO.FileAccess]::Write,
                    [System.IO.FileShare]::None
                )
                $buffer = New-Object byte[] 262144
                while (($read = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                    $output.Write($buffer, 0, $read)
                    $done += $read
                }
                $output.Flush($true)
            } finally {
                if ($output) { $output.Dispose() }
                if ($stream) { $stream.Dispose() }
            }
            if ($total -gt 0 -and $done -lt $total) {
                throw "the connection closed after $done of $total bytes"
            }
            if (-not (Test-Checksum $Part $ExpectedSha256)) {
                if ($script:ChecksumError) {
                    throw "cannot compute the SHA-256 of the downloaded Python runtime: $script:ChecksumError"
                }
                Remove-Item -LiteralPath $Part -Force -ErrorAction SilentlyContinue
                throw "the SHA-256 checksum did not match"
            }
            Move-Item -LiteralPath $Part -Destination $Archive -Force
            return
        } catch {
            $errorMessage = $_.Exception.Message
            if (Test-Checksum $Part $ExpectedSha256) {
                Move-Item -LiteralPath $Part -Destination $Archive -Force
                return
            }
            if ($script:ChecksumError) {
                throw "cannot compute the SHA-256 of the downloaded Python runtime: $script:ChecksumError"
            }
            $statusCode = 0
            if ($_.Exception.Response) {
                try { $statusCode = [int]$_.Exception.Response.StatusCode } catch { $statusCode = 0 }
            }
            if ($statusCode -eq 416 -or $errorMessage -match "(mismatched|malformed) resume range") {
                Remove-Item -LiteralPath $Part -Force -ErrorAction SilentlyContinue
            }
            if ($errorMessage -match "disk|space") {
                throw "There is not enough free disk space. Free some space and run OffGrid again; the partial download is kept."
            }
            if ($attempt -ge 3) {
                throw $errorMessage
            }
            Start-Sleep -Seconds $attempt
            $attempt += 1
        } finally {
            if ($response) { $response.Dispose() }
        }
    }
}

# The launcher uses this mode before it starts the private interpreter.  It is
# read-only and never executes code from the runtime tree.
if ($VerifyOnly) {
    $target = if ($RuntimePath) { $RuntimePath } else { $Runtime }
    $key = if ($TreeDigest -or $env:OFFGRID_RUNTIME_TREE_DIGEST) {
        ""
    } else {
        Get-DigestKey
    }
    try {
        $expected = Get-ExpectedTreeDigest $key
    } catch {
        Write-Host "OffGrid: $($_.Exception.Message)"
        exit 1
    }
    if (Test-RuntimeTree $target $expected) {
        exit 0
    }
    exit 1
}

if (-not [Environment]::Is64BitOperatingSystem) {
    Write-Host "OffGrid: automatic Python setup needs 64-bit Windows."
    exit 1
}

$Machine = $env:PROCESSOR_ARCHITECTURE
if ($Machine -eq "ARM64") {
    $Triple = "aarch64-pc-windows-msvc"
    $PinnedSha256 = "7122bf62a0cf601527ba62e19ca715d64db86b269765da23937e9ac7f968f39c"
} elseif ($Machine -eq "AMD64" -or $env:PROCESSOR_ARCHITEW6432 -eq "AMD64") {
    $Triple = "x86_64-pc-windows-msvc"
    $PinnedSha256 = "e23fe5b16926de1d81661b1a97352e89fb167549c55a6825796ccd0f32ec7f1b"
} else {
    Write-Host "OffGrid: this Windows architecture is not supported by automatic setup."
    exit 1
}

$DigestKey = Get-DigestKey
try {
    $ExpectedTreeDigest = Get-ExpectedTreeDigest $DigestKey
} catch {
    Write-Host "OffGrid: $($_.Exception.Message)"
    exit 1
}

# Existing runtimes are verified before even a version probe.  A damaged tree
# is replaced by the verified download instead of being executed.
if (Test-Path -LiteralPath $Runtime) {
    if (Test-RuntimeTree $Runtime $ExpectedTreeDigest) {
        if (Test-PrivatePython $Python) {
            exit 0
        }
    } else {
        Write-Host "OffGrid: the existing private Python runtime failed verification; replacing it."
    }
}

# A stable, immutable python-build-standalone release. Pinning it avoids the
# anonymous GitHub API limits and keeps setup deterministic. The optional URL
# is used by the CI error-path check; normal launches use the pinned default.
$PinnedUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16%2B20261110-$Triple-install_only.tar.gz"
if (-not $Url) {
    $Url = $PinnedUrl
}
if (-not $Sha256) {
    $ExpectedSha256 = $PinnedSha256
} else {
    $ExpectedSha256 = $Sha256
}

Write-Host "  OffGrid: first run needs a small Python runtime."
Write-Host "  It is stored inside this folder, not installed on the computer."

try {
    New-Item -ItemType Directory -Force -Path $DownloadDir, (Split-Path -Parent $Temporary) | Out-Null
} catch {
    Write-Host ""
    Write-Host "OffGrid: the folder for the Python runtime could not be created."
    Write-Host "Check that this OffGrid folder is writable, then run OffGrid again."
    exit 1
}

Test-DiskSpace

try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {
    # Older PowerShell already uses a usable default.
}

# Reuse an archive that was verified before an unpack failed.
Write-Host "  Python runtime folder: $Root"
Write-Host "  Python archive: $Archive"
if (Test-Path -LiteralPath $Archive -PathType Leaf) {
    Write-Host "  Python archive found; checking its SHA-256."
    if (Test-Checksum $Archive $ExpectedSha256) {
        Write-Host "  Using the verified Python archive already downloaded."
    } elseif ($script:ChecksumError) {
        Write-Host ""
        Write-Host "OffGrid: cannot check the SHA-256 of the existing Python archive."
        Write-Host "The archive is kept. Run OffGrid again after you fix the error above."
        exit 1
    } else {
        Write-Host "  Python archive SHA-256 does not match; downloading it again."
        Remove-Item -LiteralPath $Archive -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "  Python archive not found; downloading it."
}

if (-not (Test-Path -LiteralPath $Archive -PathType Leaf)) {
    Write-Host "  Downloading a private Python runtime (about 65 MB, one time)..."
    try {
        Invoke-Download
    } catch {
        Write-Host ""
        if ($_.Exception.Message -match "cannot compute the SHA-256") {
            Write-Host "OffGrid: cannot check the downloaded Python runtime."
            Write-Host "Run OffGrid again. If the problem continues, check that this folder is readable."
        } else {
            Write-Host "OffGrid: the Python download failed. Check the internet connection and try again."
            if (Test-Path -LiteralPath $Part -PathType Leaf) {
                Write-Host "A partial download is kept at $Part; run OffGrid again to resume."
            }
            if ($_.Exception.Message -match "space|disk") {
                Write-Host $_.Exception.Message
            } elseif ($_.Exception.Message -match "SHA-256") {
                Write-Host "The downloaded Python runtime did not match its expected SHA-256 checksum."
            }
        }
        exit 1
    }
}

$WindowsTar = Join-Path $env:SystemRoot "System32\tar.exe"
if (Test-Path -LiteralPath $WindowsTar -PathType Leaf) {
    $TarPath = $WindowsTar
} else {
    $Tar = Get-Command tar.exe -ErrorAction SilentlyContinue
    if (-not $Tar) {
        Remove-Item -LiteralPath $Archive -Force -ErrorAction SilentlyContinue
        Write-Host ""
        Write-Host "OffGrid: Windows could not unpack the Python runtime."
        Write-Host "Open Microsoft Store and update Windows, then run OffGrid again."
        exit 1
    }
    $TarPath = $Tar.Source
}

try {
    Remove-Item -LiteralPath $Temporary -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $Old -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $Temporary | Out-Null
} catch {
    Write-Host ""
    Write-Host "OffGrid: the Python download could not be unpacked."
    Write-Host "Free some disk space, then run OffGrid again; the verified archive is kept."
    exit 1
}

$Failed = $false
try {
    & $TarPath -xzf $Archive -C $Temporary
    if ($LASTEXITCODE -ne 0) {
        throw "the tar extraction failed"
    }
    $Extracted = Join-Path $Temporary "python\python.exe"
    if (-not (Test-Path -LiteralPath $Extracted -PathType Leaf)) {
        throw "unexpected archive layout"
    }
    Move-Item -LiteralPath (Join-Path $Temporary "python") -Destination $Staging

    # The extracted tree is untrusted until its canonical digest matches the
    # shipped per-platform value.  Do not move or execute it before this check.
    if (-not (Test-RuntimeTree $Staging $ExpectedTreeDigest)) {
        throw "the extracted runtime did not match its shipped digest"
    }

    # Replace the runtime only after the staged tree is complete.
    if (Test-Path -LiteralPath $Runtime) {
        Move-Item -LiteralPath $Runtime -Destination $Old
    }
    try {
        Move-Item -LiteralPath $Staging -Destination $Runtime
    } catch {
        if ((Test-Path -LiteralPath $Old) -and -not (Test-Path -LiteralPath $Runtime)) {
            Move-Item -LiteralPath $Old -Destination $Runtime -ErrorAction SilentlyContinue
        }
        throw
    }
    Remove-Item -LiteralPath $Old -Recurse -Force -ErrorAction SilentlyContinue

    if (-not (Test-RuntimeTree $Runtime $ExpectedTreeDigest)) {
        throw "the installed runtime failed its integrity check"
    }
    if (-not (Test-PrivatePython $Python)) {
        throw "runtime did not start"
    }
} catch {
    if ($_.Exception.Message -match "unexpected archive layout") {
        Remove-Item -LiteralPath $Archive -Force -ErrorAction SilentlyContinue
    }
    Write-Host ""
    Write-Host "OffGrid: the Python runtime could not be unpacked, started, or is older than 3.9."
    if ($_.Exception.Message -match "space|disk") {
        Write-Host "Free some disk space, then run OffGrid again; the verified archive is kept."
    } else {
        Write-Host "Free some disk space if the drive is full, then run OffGrid again."
    }
    Remove-Item -LiteralPath $Runtime -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
    $Failed = $true
} finally {
    Remove-Item -LiteralPath $Temporary -Recurse -Force -ErrorAction SilentlyContinue
}

if ($Failed) {
    exit 1
}

Remove-Item -LiteralPath $Archive -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $Part -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $Temporary, $Staging, $Old -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "  Python is ready. Starting OffGrid..."
exit 0
