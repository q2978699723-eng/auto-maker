# PowerShell 7. Shared by Auto Maker and its generated releases.
[CmdletBinding(DefaultParameterSetName='Install')]
param(
    [string]$InstallDir = (Join-Path $HOME '.agents/skills'),
    [Parameter(ParameterSetName='Upgrade',Mandatory)][switch]$Upgrade,
    [Parameter(ParameterSetName='Remove',Mandatory)][switch]$Uninstall,
    [Parameter(ParameterSetName='Restore',Mandatory)][switch]$Rollback,
    [Parameter(ParameterSetName='Restore')][string]$BackupId,
    [Parameter(ParameterSetName='Check',Mandatory)][switch]$Verify
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$code = 2
$lock = $null
$stage = $null
$utf = [Text.UTF8Encoding]::new($false,$true)

function Assert-Plain([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "拒绝符号链接或联接点 $Path" }
}
function Get-Tree([string]$Path) {
    Assert-Plain $Path
    $map = @{}
    foreach ($item in Get-ChildItem -LiteralPath $Path -Force) {
        Assert-Plain $item.FullName
        if ($item.PSIsContainer) {
            $children = Get-Tree $item.FullName
            foreach ($k in $children.Keys) { $map.Add(($item.Name + '/' + $k),$children[$k]) }
        } else {
            $map.Add($item.Name,(Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash)
        }
    }
    return $map
}
function Test-Tree([string]$Path, $Expected) {
    $actual = Get-Tree $Path
    if ($actual.Count -ne $Expected.Count) { return $false }
    foreach ($k in $actual.Keys) {
        if (!$Expected.ContainsKey($k) -or $actual[$k] -ine $Expected[$k]) { return $false }
    }
    return $true
}
function Read-Version([string]$Path) {
    Assert-Plain $Path
    $file = Join-Path $Path 'SKILL.md'
    if (![IO.File]::Exists($file)) { throw "同名目录缺少 SKILL.md，保留原目录 $Path" }
    Assert-Plain $file
    $header = ([IO.File]::ReadAllText($file,$utf) -split '(?m)^---\r?$',3)
    if ($header.Count -ne 3 -or $header[0] -ne '' -or
        $header[1] -cnotmatch "(?m)^name: $name\r?$" -or
        $header[1] -cnotmatch '(?m)^  managed-by: "auto-maker"\r?$' -or
        $header[1] -cnotmatch '(?m)^  version: "([0-9]+\.[0-9]+\.[0-9]+)"\r?$') {
        throw "非本安装器管理的同名 Skill，保留原目录 $Path"
    }
    return [version]$Matches[1]
}
function New-Snapshot([string]$Path) {
    $id = [DateTime]::UtcNow.ToString('yyyyMMddHHmmssfffffff') + '-' + [Guid]::NewGuid().ToString('N')
    $slot = Join-Path $history $id
    [void][IO.Directory]::CreateDirectory($slot)
    $hashes = Get-Tree $Path
    [IO.File]::WriteAllText((Join-Path $slot 'hashes.json'),(ConvertTo-Json -InputObject $hashes),$utf)
    $payload = Join-Path $slot 'payload'
    [IO.Directory]::Move($Path,$payload)
    return $payload
}

try {
    if ($PSVersionTable.PSVersion.Major -lt 7) { throw '请使用 pwsh 7 或更新版本' }
    if ([string]::IsNullOrWhiteSpace($InstallDir)) { throw 'InstallDir 应为 skills 父目录' }
    $root = [IO.Path]::GetFullPath($InstallDir, $PWD.ProviderPath)
    $root = [IO.Path]::TrimEndingDirectorySeparator($root)
    if (![IO.Directory]::GetParent($root)) { throw '不能以磁盘根目录作为安装目录' }
    $cli = Get-Command codex -CommandType Application,ExternalScript -ErrorAction SilentlyContinue | Select-Object -First 1
    if (!$cli) {
        Write-Warning '未在 PATH 检测到 Codex CLI。可离线安装，调用前需有能使用本地 Skill 的 Codex 客户端并登录。'
    } else { Write-Host "检测到 Codex $($cli.Source)" }
    $code = 3
    $info = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'manifest.json'),$utf) | ConvertFrom-Json -AsHashtable
    $name = $info.name
    if ($name -isnot [string] -or $name.Length -gt 63 -or $name -cnotmatch '\A[a-z0-9]+(-[a-z0-9]+)*\z' -or
        $name -match '^(con|prn|aux|nul|com[0-9]|lpt[0-9])$' -or
        $info.version -notmatch '^\d+\.\d+\.\d+$' -or !$info.files.ContainsKey('SKILL.md') -or
        !$info.files.ContainsKey('agents/openai.yaml')) { throw '安装清单无效' }
    if (!$Uninstall -and !$Rollback -and ($info.files.ContainsKey('scripts/project.py') -or ($info.files.ContainsKey('scripts/core.py') -or $info.files.ContainsKey('scripts/chat.py')))) {
        if ($info.files.ContainsKey('scripts/project.py')) {
            Write-Host '包含完整源码。工程管理用 Python 3.10+，OpenHarness 原生终端建议 Node.js 22 和 npm。'
        }
        $pythonReady = $false
        foreach ($bin in 'python3.14','python3.12','python3','python','py') {
            $exe = Get-Command $bin -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            if (!$exe -or $exe.Source -like '*WindowsApps*') { continue }
            try {
                $flags = if ($bin -eq 'py') { @('-3') } else { @() }
                $probe = & $exe.Source @flags -I -B -c 'import sqlite3,sys;print(sys.version.split()[0]);sys.exit(sys.version_info < (3,10))' 2>$null
                if ($LASTEXITCODE -eq 0) {
                    Write-Host "检测到 $bin $probe 和 sqlite3"
                    $pythonReady = $true
                    break
                }
            } catch { continue }
        }
        if (!$pythonReady) {
            if (($info.files.ContainsKey('scripts/core.py') -or $info.files.ContainsKey('scripts/chat.py'))) {
                $code = 2
                throw '业务运行需要 Python 3.10+ 和 sqlite3。建议安装 Python 3.12 并添加到 PATH'
            }
            Write-Warning '工程模式需要 Python 3.10+ 和 sqlite3。建议安装 Python 3.12 并添加到 PATH。轻量构建可用。'
        }
    }
    $source = Join-Path $PSScriptRoot $name
    $dest = Join-Path $root $name
    if ($dest -eq $source -or $root.StartsWith($source + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase) -or
        $source.StartsWith($dest + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) {
        throw '安装目录与发布源重叠，请另选位置'
    }
    $history = Join-Path ([IO.Directory]::GetParent($root).FullName) ('.auto-maker-history/' + [IO.Path]::GetFileName($root) + '/' + $name)
    if (!$Rollback -and !$Uninstall) {
        if (!(Test-Tree $source $info.files) -or (Read-Version $source) -ne [version]$info.version) {
            throw '安装源校验失败，请重新解压可信 ZIP 并核对 SHA-256'
        }
    }
    $code = 4
    if (Test-Path -LiteralPath $root) { Assert-Plain $root }
    if ($Verify) {
        if (!(Test-Path -LiteralPath $dest) -or !(Test-Tree $dest $info.files)) { throw "未安装或文件不一致 $dest" }
        Write-Host "校验通过 $name $($info.version) $dest"
        exit 0
    }
    if ($Uninstall -and !(Test-Path -LiteralPath $dest)) { Write-Host '尚未安装'; exit 0 }
    [void][IO.Directory]::CreateDirectory($root)
    [void][IO.Directory]::CreateDirectory($history)
    Assert-Plain $history
    $lock = [IO.File]::Open((Join-Path $history 'install.lock'),'OpenOrCreate','ReadWrite','None')
    $exists = Test-Path -LiteralPath $dest
    if ($exists) { $current = Read-Version $dest }
    if ($Uninstall) {
        $code = 5
        $saved = New-Snapshot $dest
        Write-Host "卸载完成，备份在 $saved。可用 -Rollback 恢复。"
        exit 0
    }
    foreach ($dir in Get-ChildItem -LiteralPath $root -Directory -Force) {
        if ($dir.Name -eq $name) { continue }
        $md = Join-Path $dir.FullName 'SKILL.md'
        if ([IO.File]::Exists($md)) {
            $parts = [IO.File]::ReadAllText($md) -split '(?m)^---\r?$',3
            if ($parts.Count -eq 3 -and $parts[1] -match ('(?m)^name:\s*["'']?' + $name + '["'']?\s*(#.*)?$')) {
                throw "其他目录已声明同名 Skill $md"
            }
        }
    }
    $expected = $info.files
    if ($Rollback) {
        $slots = @(Get-ChildItem -LiteralPath $history -Directory | Where-Object {
            $_.Name -cmatch '^\d{21}-[a-f0-9]{32}$' -and (!$BackupId -or $_.Name -eq $BackupId) -and
            [IO.Directory]::Exists((Join-Path $_.FullName 'payload'))
        } | Sort-Object Name -Descending)
        if (!$slots.Count) { throw "找不到可恢复备份 $history" }
        Assert-Plain $slots[0].FullName
        $source = Join-Path $slots[0].FullName 'payload'
        $expected = [IO.File]::ReadAllText((Join-Path $slots[0].FullName 'hashes.json'),$utf) | ConvertFrom-Json -AsHashtable
        if (!(Test-Tree $source $expected)) { throw '备份已改变，取消回退' }
        $null = Read-Version $source
    } elseif ($exists) {
        if (Test-Tree $dest $expected) { Write-Host "已安装相同版本且校验一致 $dest"; exit 0 }
        if (!$Upgrade) { throw "已安装或有本地修改，请检查后显式使用 -Upgrade。位置 $dest" }
        if ([version]$info.version -le $current) { throw "仅允许升级到更高版本，当前 $current。回退请用 -Rollback" }
    }
    $code = 5
    $stage = Join-Path $history ('stage-' + [Guid]::NewGuid().ToString('N'))
    Copy-Item -LiteralPath $source -Destination $stage -Recurse -Force
    if (!(Test-Tree $stage $expected)) { throw '暂存校验失败，原安装未变更' }
    $old = $null
    $placed = $false
    try {
        if ($exists) { $old = New-Snapshot $dest }
        [IO.Directory]::Move($stage,$dest)
        $placed = $true
        if (!(Test-Tree $dest $expected)) { throw '最终校验失败' }
        $version = Read-Version $dest
    } catch {
        $failure = $_.Exception.Message
        $code = 6
        if ($placed) { [IO.Directory]::Move($dest,$stage) }
        if ($old) { [IO.Directory]::Move($old,$dest) }
        $code = 5
        throw "切换失败，已恢复安装前状态。$failure"
    }
    if ($old) { Write-Host "上一份安装备份 $old" }
    Write-Host ('安装完成 {0} {1} → {2}。在 Codex 新会话输入 ${0}，未出现时重启并检查发现路径。' -f $name,$version,$dest)
} catch {
    [Console]::Error.WriteLine("[$code] $($_.Exception.Message)")
    if ($code -eq 6) { [Console]::Error.WriteLine("自动恢复失败，保留备份，请检查 $history") }
    exit $code
} finally {
    if ($stage -and [IO.Directory]::Exists($stage) -and $code -ne 6) {
        Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($lock) { $lock.Dispose() }
}
exit 0
