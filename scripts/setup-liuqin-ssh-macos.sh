#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    sudo -v
fi

if command -v systemsetup >/dev/null 2>&1; then
    sudo systemsetup -setremotelogin on
fi

if ! sudo launchctl print system/com.openssh.sshd >/dev/null 2>&1; then
    if [ -f /System/Library/LaunchDaemons/ssh.plist ]; then
        sudo launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist 2>/dev/null || true
        sudo launchctl enable system/com.openssh.sshd 2>/dev/null || true
        sudo launchctl kickstart -k system/com.openssh.sshd 2>/dev/null || true
    fi
fi

echo "SSH 服务状态："
sudo launchctl print system/com.openssh.sshd 2>/dev/null | head -n 12 || true
echo "可用地址："
for interface in en0 en1; do
    address=$(ipconfig getifaddr "$interface" 2>/dev/null || true)
    [ -n "$address" ] && echo "$interface $address"
done
echo "当前用户：$(id -un)"
echo "现在可以在 Windows 运行 scripts/setup-liuqin-ssh.ps1。"
