#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Package,
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{64}$')][string]$ExpectedSha256,
    [string]$TestParent = [IO.Path]::GetTempPath()
)
$ErrorActionPreference = 'Stop'
$archivePath = (Resolve-Path -LiteralPath $Package).Path
if ((Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash -ne $ExpectedSha256) {
    throw '安装包 SHA-256 不一致。请核对版本和下载文件。'
}
$pythonCommand = $null
foreach ($candidate in 'python3.14','python3.12','python','python3','py') {
    $application = Get-Command $candidate -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $application -or $application.Source -match '[\\/]Microsoft[\\/]WindowsApps[\\/]') { continue }
    $prefix = if ($candidate -eq 'py') { @('-3') } else { @() }
    & $application.Source @prefix -I -c 'import sys, sqlite3; sys.exit(0 if sys.version_info >= (3,10) else 1)'
    if ($LASTEXITCODE -eq 0) { $pythonCommand = $application.Source; break }
}
if (!$pythonCommand) { throw '需要可通过 PATH 调用的 Python 3.10+，建议安装 Python 3.12。' }
$testProject = Join-Path $TestParent ('am-' + [guid]::NewGuid().ToString('N').Substring(0,8))
$releasePath = Join-Path $testProject 'release'
$skillParent = Join-Path $testProject '.agents/skills'
$driver = Join-Path $skillParent 'auto-maker/scripts/project.py'
$projectPath = Join-Path $testProject 'agent'
Expand-Archive -LiteralPath $archivePath -DestinationPath $releasePath
$installer = Join-Path $releasePath 'install.ps1'
& pwsh -NoProfile -File $installer -InstallDir $skillParent
if ($LASTEXITCODE) { throw "安装失败。退出码 $LASTEXITCODE" }
& pwsh -NoProfile -File $installer -InstallDir $skillParent -Verify
if ($LASTEXITCODE) { throw "安装校验失败。退出码 $LASTEXITCODE" }
& $pythonCommand @prefix -I -B -X utf8 $driver verify
if ($LASTEXITCODE) { throw '基线校验失败' }
& $pythonCommand @prefix -I -B -X utf8 $driver init $projectPath
if ($LASTEXITCODE) { throw '工程展开失败' }
$sheet = Join-Path $testProject '50项产品定义.csv'
Copy-Item -LiteralPath (Join-Path $releasePath '50项产品定义.csv') -Destination $sheet
Write-Host "测试通过。请在 Codex 中打开 $testProject"
Write-Host "填写 $sheet 后调用 `$auto-maker，指定先对照 OpenHarness 提交差异计划，确认后开发。"
