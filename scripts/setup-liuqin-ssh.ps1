param(
    [string]$Endpoint,
    [int]$Port = 22,
    [string]$KeyPath = "$env:USERPROFILE\.ssh\liuqin_ed25519",
    [switch]$SkipCopy,
    [switch]$SkipTest
)

$ErrorActionPreference = "Stop"
$portableCandidates = @(
    (Join-Path $PSScriptRoot "portable-git\usr\bin"),
    (Join-Path $PSScriptRoot "..\portable-git\usr\bin"),
    (Join-Path $PSScriptRoot "..\..\portable-git\usr\bin")
)
$portableBin = $portableCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1

function Resolve-Tool([string]$name, [string]$fallback) {
    $found = Get-Command $name -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    if (Test-Path $fallback) { return $fallback }
    throw "找不到 $name。请确认系统已安装 OpenSSH，或便携 Git 位于当前文件夹、上一级或上两级的 portable-git 目录。"
}

$ssh = Resolve-Tool "ssh.exe" (Join-Path $portableBin "ssh.exe")
$sshKeygen = Resolve-Tool "ssh-keygen.exe" (Join-Path $portableBin "ssh-keygen.exe")
$sshCopyId = Resolve-Tool "ssh-copy-id" (Join-Path $portableBin "ssh-copy-id")
$bash = Resolve-Tool "bash.exe" (Join-Path $portableBin "bash.exe")

if ([string]::IsNullOrWhiteSpace($Endpoint)) {
    $Endpoint = Read-Host "输入平板 SSH 地址，例如 user@192.168.1.20"
}
if ($Endpoint -notmatch "^([^@]+)@(.+)$") {
    throw "地址必须是 user@host 格式。"
}
$user = $Matches[1]
$hostName = $Matches[2]
$destination = "$user@$hostName"

$keyDirectory = Split-Path -Parent $KeyPath
New-Item -ItemType Directory -Force $keyDirectory | Out-Null
if (-not (Test-Path $KeyPath)) {
    Write-Host "正在生成 Ed25519 密钥。" -ForegroundColor Cyan
    & $sshKeygen -t ed25519 -f $KeyPath -C "codex-liuqin" -N ""
    if ($LASTEXITCODE -ne 0) { throw "密钥生成失败。" }
}
$publicKey = "$KeyPath.pub"
if (-not (Test-Path $publicKey)) {
    throw "找不到公钥文件 $publicKey。"
}

$configPath = Join-Path $keyDirectory "config"
$configBlock = @"
# BEGIN codex-liuqin
Host liuqin-pad
    HostName $hostName
    User $user
    Port $Port
    IdentityFile $KeyPath
    IdentitiesOnly yes
# END codex-liuqin
"@
$existing = if (Test-Path $configPath) { Get-Content -Raw $configPath } else { "" }
$pattern = '(?ms)^# BEGIN codex-liuqin\r?\n.*?# END codex-liuqin\r?\n?'
$updated = [regex]::Replace($existing, $pattern, "")
if ($updated -and -not $updated.EndsWith("`n")) { $updated += "`r`n" }
$updated += $configBlock
Set-Content -LiteralPath $configPath -Value $updated -Encoding ascii

if (-not $SkipCopy) {
    Write-Host "首次连接会要求输入平板账户密码，ssh-copy-id 会自动安装公钥。" -ForegroundColor Yellow
    $env:LIUQIN_PUBLIC_KEY = $publicKey
    $env:LIUQIN_PORT = "$Port"
    $env:LIUQIN_DESTINATION = $destination
    & $bash -lc 'ssh-copy-id -i "$(cygpath -u "$LIUQIN_PUBLIC_KEY")" -p "$LIUQIN_PORT" "$LIUQIN_DESTINATION"'
    $copyExit = $LASTEXITCODE
    Remove-Item Env:LIUQIN_PUBLIC_KEY, Env:LIUQIN_PORT, Env:LIUQIN_DESTINATION -ErrorAction SilentlyContinue
    if ($copyExit -ne 0) {
        Write-Host "自动安装公钥失败。公钥已复制到剪贴板，请在平板终端手动执行以下命令。" -ForegroundColor Yellow
        Set-Clipboard -Path $publicKey
        Write-Host "mkdir -p ~/.ssh && chmod 700 ~/.ssh"
        Write-Host "cat >> ~/.ssh/authorized_keys    # 粘贴剪贴板中的整行公钥，保存后退出"
        Write-Host "chmod 600 ~/.ssh/authorized_keys"
        throw "公钥未安装。"
    }
}

if (-not $SkipTest) {
    Write-Host "正在测试只读 SSH 连接。" -ForegroundColor Cyan
    & $ssh -F $configPath liuqin-pad "uname -a; sw_vers 2>/dev/null || true"
    if ($LASTEXITCODE -ne 0) { throw "SSH 测试失败。" }
}

Write-Host "配置完成。后续可以直接运行 ssh liuqin-pad。" -ForegroundColor Green
Write-Host "分析入口示例：ssh liuqin-pad 'uname -a; sw_vers; sysctl -n hw.ncpu hw.memsize'"
