$ErrorActionPreference = "Stop"

$ProductName = "Nexus UI Web"
$RuntimeDirName = "nexus_web_ui_runtime"
$RuntimeExeName = "NexusWebUIRuntime.exe"
$IdentityFileName = "nexus_web_ui_runtime.json"
$ExpectedProtocol = __EXPECTED_PROTOCOL__
$ExpectedBridgeAbi = __EXPECTED_BRIDGE_ABI__
$ExpectedCefVersion = __EXPECTED_CEF_VERSION__
$ExpectedChromiumVersion = __EXPECTED_CHROMIUM_VERSION__
$RequiredEntries = __REQUIRED_ENTRIES__
$HashCheckEntries = __HASH_CHECK_ENTRIES__
$SchemaVersion = 1
$RollbackMarginBytes = 128 * 1024 * 1024
$ScriptPath = $env:NEXUS_RUNTIME_INSTALLER
$ScriptDir = Split-Path -Parent $ScriptPath
$RuntimeSrc = Join-Path $ScriptDir $RuntimeDirName

function Fail([string]$Message) {
    Write-Error $Message
    exit 1
}

function User-Root() {
    $override = [Environment]::GetEnvironmentVariable("NEXUS_WEB_UI_HOME")
    if (-not [string]::IsNullOrWhiteSpace($override)) {
        return [System.IO.Path]::GetFullPath($override)
    }
    $localAppData = [Environment]::GetFolderPath("LocalApplicationData")
    if ([string]::IsNullOrWhiteSpace($localAppData)) {
        Fail "无法定位 LOCALAPPDATA。"
    }
    return (Join-Path $localAppData $ProductName)
}

function Runtime-Root() {
    return (Join-Path (User-Root) "runtime\packages\windows-x64\v1")
}

function Get-IdentityValue($Payload, [string]$Field) {
    $property = $Payload.PSObject.Properties[$Field]
    if ($null -eq $property) {
        Fail "Windows 运行包身份文件缺少字段：$Field"
    }
    return $property.Value
}

function Package-EntryPath([string]$Root, [string]$RelativePath) {
    if ([System.IO.Path]::IsPathRooted($RelativePath) -or $RelativePath.Contains("..") -or $RelativePath.Contains(":")) {
        Fail "Windows 运行包身份文件包含不安全路径：$RelativePath"
    }
    return (Join-Path $Root ($RelativePath.Replace("/", [System.IO.Path]::DirectorySeparatorChar)))
}

function File-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Validate-RuntimeSource([string]$RuntimePath) {
    if ((Split-Path -Leaf $RuntimePath) -ne $RuntimeDirName -or -not (Test-Path -LiteralPath $RuntimePath -PathType Container)) {
        Fail "Windows 运行包必须是 $RuntimeDirName：$RuntimePath"
    }
    $exePath = Join-Path $RuntimePath $RuntimeExeName
    if (-not (Test-Path -LiteralPath $exePath -PathType Leaf)) {
        Fail "Windows 运行包缺少 helper：$exePath"
    }
    $identityPath = Join-Path $RuntimePath $IdentityFileName
    if (-not (Test-Path -LiteralPath $identityPath -PathType Leaf)) {
        Fail "Windows 运行包缺少身份文件：$identityPath"
    }
    try {
        $identity = Get-Content -LiteralPath $identityPath -Raw -Encoding UTF8 | ConvertFrom-Json
    } catch {
        Fail "Windows 运行包身份文件无法读取：$($_.Exception.Message)"
    }
    $expectedFields = @{
        "schema_version" = $SchemaVersion
        "status" = "ready"
        "kind" = "windows_nexus_web_ui_runtime"
        "platform" = "windows"
        "arch" = "x64"
        "web_protocol" = $ExpectedProtocol
        "bridge_abi" = $ExpectedBridgeAbi
        "cef_version" = $ExpectedCefVersion
        "chromium_version" = $ExpectedChromiumVersion
        "helper_executable" = $RuntimeExeName
    }
    foreach ($field in $expectedFields.Keys) {
        $actual = Get-IdentityValue $identity $field
        if ($actual -ne $expectedFields[$field]) {
            Fail "Windows 运行包身份文件字段不匹配：$field"
        }
    }
    $identityRequiredEntries = Get-IdentityValue $identity "required_entries"
    foreach ($entry in $RequiredEntries) {
        if ($identityRequiredEntries -notcontains $entry) {
            Fail "Windows 运行包身份文件缺少必要条目：$entry"
        }
        $entryPath = Package-EntryPath $RuntimePath $entry
        if (-not (Test-Path -LiteralPath $entryPath)) {
            Fail "Windows 运行包缺少必要条目：$entry"
        }
    }
    $fileHashes = Get-IdentityValue $identity "file_sha256"
    foreach ($entry in $HashCheckEntries) {
        $hashProperty = $fileHashes.PSObject.Properties[$entry]
        if ($null -eq $hashProperty -or -not ($hashProperty.Value -is [string])) {
            Fail "Windows 运行包身份文件缺少摘要：$entry"
        }
        $entryPath = Package-EntryPath $RuntimePath $entry
        if ((File-Sha256 $entryPath) -ne $hashProperty.Value.ToLowerInvariant()) {
            Fail "Windows 运行包摘要不匹配：$entry"
        }
    }
}

function Directory-SizeBytes([string]$Root) {
    $total = 0L
    Get-ChildItem -LiteralPath $Root -Recurse -Force -File | ForEach-Object {
        $total += $_.Length
    }
    return $total
}

function Nearest-ExistingParent([string]$Path) {
    $current = $Path
    while (-not (Test-Path -LiteralPath $current) -and $current -ne (Split-Path -Parent $current)) {
        $current = Split-Path -Parent $current
    }
    return $current
}

function Ensure-DiskSpace([string]$Root, [long]$PackageBytes) {
    $required = [Math]::Max($PackageBytes * 3 + $RollbackMarginBytes, $RollbackMarginBytes)
    $existing = Nearest-ExistingParent $Root
    $drive = (Get-Item -LiteralPath $existing).PSDrive
    if ($drive.Free -lt $required) {
        Fail "磁盘空间不足：需要 $required bytes，可用 $($drive.Free) bytes。"
    }
}

function Assert-SafeRuntimePath([string]$Path, [string]$Root) {
    $rootFull = [System.IO.Path]::GetFullPath($Root).TrimEnd([System.IO.Path]::DirectorySeparatorChar)
    $pathFull = [System.IO.Path]::GetFullPath($Path)
    $rootPrefix = $rootFull + [System.IO.Path]::DirectorySeparatorChar
    if (-not $pathFull.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        Fail "公共运行包路径逃逸：$Path"
    }
    $relative = $pathFull.Substring($rootPrefix.Length)
    $current = $rootFull
    foreach ($part in $relative.Split([System.IO.Path]::DirectorySeparatorChar)) {
        if ([string]::IsNullOrWhiteSpace($part)) {
            continue
        }
        $current = Join-Path $current $part
        if (Test-Path -LiteralPath $current) {
            $item = Get-Item -LiteralPath $current -Force
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                Fail "公共运行包路径包含不安全链接：$current"
            }
        }
    }
}

function Utc-Stamp() {
    return (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
}

function Unix-Milliseconds() {
    return [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())
}

function Short-Id() {
    return ([guid]::NewGuid().ToString("N").Substring(0, 8))
}

function New-PackageId() {
    return "nexus-web-ui-runtime-windows-x64-local-install-$(Utc-Stamp)-$(Short-Id)"
}

function New-InstallId() {
    return "install-windows-x64-$(Utc-Stamp)-$(Short-Id)"
}

function Write-AtomicJson([string]$Path, [hashtable]$Payload) {
    $directory = Split-Path -Parent $Path
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
    $ordered = [ordered]@{}
    foreach ($key in ($Payload.Keys | Sort-Object)) {
        $ordered[$key] = $Payload[$key]
    }
    $json = ($ordered | ConvertTo-Json -Depth 4) + "`n"
    $tempPath = Join-Path $directory (".{0}.tmp.{1}.{2}" -f (Split-Path -Leaf $Path), $PID, (Short-Id))
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    try {
        $stream = [System.IO.File]::Open($tempPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
        try {
            $writer = New-Object System.IO.StreamWriter($stream, $utf8NoBom)
            try {
                $writer.Write($json)
                $writer.Flush()
                $stream.Flush($true)
            } finally {
                $writer.Dispose()
            }
        } finally {
            $stream.Dispose()
        }
        if (Test-Path -LiteralPath $Path) {
            $backupPath = Join-Path $directory (".{0}.bak.{1}.{2}" -f (Split-Path -Leaf $Path), $PID, (Short-Id))
            [System.IO.File]::Replace($tempPath, $Path, $backupPath)
            if (Test-Path -LiteralPath $backupPath) {
                try {
                    Remove-Item -LiteralPath $backupPath -Force -ErrorAction Stop
                } catch {
                    Write-Warning "JSON 旧备份清理失败，可稍后手动删除：$backupPath"
                }
            }
        } else {
            [System.IO.File]::Move($tempPath, $Path)
        }
    } catch {
        if (Test-Path -LiteralPath $tempPath) {
            Remove-Item -LiteralPath $tempPath -Force
        }
        throw
    }
}

function Remove-InactiveRuntimeVersions([string]$VersionsDir, [string]$KeepVersionDir, [string]$Root) {
    if (-not (Test-Path -LiteralPath $VersionsDir)) {
        Fail "运行包 versions 目录不存在：$VersionsDir"
    }
    Assert-SafeRuntimePath $VersionsDir $Root
    Assert-SafeRuntimePath $KeepVersionDir $Root
    $keepFull = [System.IO.Path]::GetFullPath($KeepVersionDir).TrimEnd([System.IO.Path]::DirectorySeparatorChar)
    $keepName = Split-Path -Leaf $KeepVersionDir
    if (-not $keepName.StartsWith("nexus-web-ui-runtime-windows-x64-", [System.StringComparison]::OrdinalIgnoreCase)) {
        Fail "当前运行包版本 ID 不匹配：$keepName"
    }
    if (-not (Test-Path -LiteralPath $KeepVersionDir -PathType Container)) {
        Fail "当前运行包版本目录不存在：$KeepVersionDir"
    }
    $keepPackageRoot = Join-Path $KeepVersionDir $RuntimeDirName
    Assert-SafeRuntimePath $keepPackageRoot $Root
    if (-not (Test-Path -LiteralPath $keepPackageRoot -PathType Container)) {
        Fail "当前运行包主体不存在：$keepPackageRoot"
    }
    $readyPath = Join-Path $KeepVersionDir "ready.json"
    Assert-SafeRuntimePath $readyPath $Root
    if (-not (Test-Path -LiteralPath $readyPath -PathType Leaf)) {
        Fail "当前运行包版本缺少 ready 哨兵：$readyPath"
    }

    $inactive = @()
    $metadataFiles = @()
    foreach ($entry in (Get-ChildItem -LiteralPath $VersionsDir -Force)) {
        $candidateFull = [System.IO.Path]::GetFullPath($entry.FullName).TrimEnd([System.IO.Path]::DirectorySeparatorChar)
        if ($candidateFull.Equals($keepFull, [System.StringComparison]::OrdinalIgnoreCase)) {
            continue
        }
        if ((@(".DS_Store", "Thumbs.db", "desktop.ini") -contains $entry.Name) -and (-not $entry.PSIsContainer)) {
            Assert-SafeRuntimePath $entry.FullName $Root
            $metadataFiles += $entry
            continue
        }
        if (-not $entry.Name.StartsWith("nexus-web-ui-runtime-windows-x64-", [System.StringComparison]::OrdinalIgnoreCase)) {
            Fail "存在无法识别的条目，停止清理旧运行包：$($entry.FullName)"
        }
        if (-not $entry.PSIsContainer) {
            Fail "旧运行包不是目录，停止清理：$($entry.FullName)"
        }
        Assert-SafeRuntimePath $entry.FullName $Root
        $inactive += $entry
    }

    foreach ($entry in $metadataFiles) {
        try {
            Remove-Item -LiteralPath $entry.FullName -Force -ErrorAction Stop
        } catch {
            Fail "新运行包已激活，但版本目录元数据清理失败：$($entry.FullName)"
        }
    }
    foreach ($entry in $inactive) {
        try {
            Remove-Item -LiteralPath $entry.FullName -Recurse -Force -ErrorAction Stop
        } catch {
            Fail "新运行包已激活，但旧运行包清理失败；请关闭正在使用运行包的程序后重试：$($entry.FullName)"
        }
    }

    $remaining = @(Get-ChildItem -LiteralPath $VersionsDir -Force)
    if ($remaining.Count -ne 1) {
        Fail "新运行包已激活，但 versions 目录没有收敛为单版本。"
    }
    $remainingFull = [System.IO.Path]::GetFullPath($remaining[0].FullName).TrimEnd([System.IO.Path]::DirectorySeparatorChar)
    if (-not $remainingFull.Equals($keepFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        Fail "新运行包已激活，但 versions 目录保留的不是 current.json 指向版本。"
    }
    return $inactive.Count
}

function Install-Runtime([string]$SourceDir) {
    $root = Runtime-Root
    $versionsDir = Join-Path $root "versions"
    $stagingDir = Join-Path $root "staging"
    $lockPath = Join-Path $root "install.lock"
    $packageId = New-PackageId
    $installId = New-InstallId
    $stagingPath = Join-Path $stagingDir $installId
    $versionDir = Join-Path $versionsDir $packageId
    $stagingRuntime = Join-Path $stagingPath $RuntimeDirName
    $versionRuntime = Join-Path $versionDir $RuntimeDirName
    $packageBytes = Directory-SizeBytes $SourceDir

    New-Item -ItemType Directory -Force -Path $root | Out-Null
    Ensure-DiskSpace $root $packageBytes
    Assert-SafeRuntimePath $stagingPath $root
    Assert-SafeRuntimePath $versionDir $root

    $lockStream = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::OpenOrCreate, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    try {
        $lockStream.Lock(0, 1)
        try {
            if (Test-Path -LiteralPath $versionDir) {
                Fail "运行包版本目录已存在：$versionDir"
            }
            if (Test-Path -LiteralPath $stagingPath) {
                Remove-Item -LiteralPath $stagingPath -Recurse -Force
            }
            New-Item -ItemType Directory -Force -Path $stagingPath | Out-Null
            Copy-Item -LiteralPath $SourceDir -Destination $stagingPath -Recurse -Force
            Validate-RuntimeSource $stagingRuntime
            New-Item -ItemType Directory -Force -Path $versionsDir | Out-Null
            try {
                Move-Item -LiteralPath $stagingPath -Destination $versionDir
                & icacls.exe $versionRuntime /grant "*S-1-15-2-2:(OI)(CI)(RX)" | Out-Null
                if ($LASTEXITCODE -ne 0) {
                    throw "无法准备 Windows 运行组件沙箱读取权限。"
                }
                Write-AtomicJson (Join-Path $versionDir "ready.json") @{
                    "package_id" = $packageId
                    "schema_version" = $SchemaVersion
                    "written_at_unix_ms" = Unix-Milliseconds
                }
                Write-AtomicJson (Join-Path $root "current.json") @{
                    "package_id" = $packageId
                    "schema_version" = $SchemaVersion
                    "written_at_unix_ms" = Unix-Milliseconds
                }
            } catch {
                if (Test-Path -LiteralPath $versionDir) {
                    Remove-Item -LiteralPath $versionDir -Recurse -Force
                }
                throw
            }
            $removedVersions = Remove-InactiveRuntimeVersions $versionsDir $versionDir $root
            if ($removedVersions -gt 0) {
                Write-Host "已清理旧运行包版本：$removedVersions 个。"
            }
        } finally {
            if (Test-Path -LiteralPath $stagingPath) {
                Remove-Item -LiteralPath $stagingPath -Recurse -Force
            }
            $lockStream.Unlock(0, 1)
        }
    } finally {
        $lockStream.Dispose()
    }
    return $versionRuntime
}

Validate-RuntimeSource $RuntimeSrc
$installedRuntime = Install-Runtime $RuntimeSrc
Write-Host "运行包已安装：$installedRuntime"
Write-Host "current.json 已更新：$(Join-Path (Runtime-Root) 'current.json')"
Write-Host "运行包复制成功。"
Write-Host '安装完成。请回到 Web 面板点击“重新检测”。'
