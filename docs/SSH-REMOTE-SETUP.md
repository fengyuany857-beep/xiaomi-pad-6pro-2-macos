# 平板 SSH 一键配置

这套脚本用于把当前 Windows 工作区连接到正在运行 macOS 的平板。它只安装用户级 Ed25519 公钥，不开启 root 登录，也不把私钥写入仓库。

## 平板端第一次操作

在平板本地终端执行：

```sh
sh scripts/setup-liuqin-ssh-macos.sh
```

也可以在系统设置中打开“通用 → 共享 → 远程登录”。SSH 未开启前，电脑无法远程执行这一步。

## Windows 端一键操作

在仓库根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-liuqin-ssh.ps1
```

脚本会生成 `%USERPROFILE%\.ssh\liuqin_ed25519`，提示输入平板账户密码一次，自动调用 `ssh-copy-id` 安装公钥，并写入 `liuqin-pad` 主机别名。之后直接运行：

```powershell
ssh liuqin-pad
```

如果希望手动指定地址：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-liuqin-ssh.ps1 -Endpoint user@192.168.1.20 -Port 22
```

## 连接后的只读检查

```powershell
ssh liuqin-pad "uname -a; sw_vers; sysctl -n hw.ncpu hw.memsize"
```

不要把私钥或密码发送到聊天中。局域网直连优先，公网暴露 SSH 端口前应配置防火墙和密钥登录限制。
