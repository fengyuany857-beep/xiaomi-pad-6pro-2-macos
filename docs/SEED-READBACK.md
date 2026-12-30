# 从用安装程序装好的平板读回数据种子

普通用户通过安装器安装或“更新 macOS”不会遇到这个问题：安装器会为当前平板生成并使用匹配的种子，更新时也会保留当前启动分区里的种子。本文只针对平板是用安装程序装的、又要自行构建启动镜像来启动或写入 `boot_a` 的开发者。

## 为什么默认种子会不匹配

电脑上的种子 `seed-backup/data-account.dbr` 是 `build-mac.sh account` 在本机做的，密码哈希带随机 salt。安装包里的默认种子（账户 `admin`、密码 `admin`、语言和地区 `zh_CN`）是另外做的一份，所以**即使安装时用的是默认设置**，两边也对不上。

安装时改用了其他用户名、密码或语言/地区的，安装器会在平板上用 `seedcfg.py` 重新生成种子，salt 也是新的，种子内容、`seed.identity()` 和 persistent store 的 identity 都和安装包里的不同，无法在电脑上按同样设置重新算出来。更新 macOS 时不会重新生成，沿用原来的种子。

另外，安装器会按目标分区可用空间选择种子大小（例如 128 GB 单系统会选 88 GiB），也可能和 `build-mac.sh` 默认的 `seed-backup/data-account.dbr`（8 GB 变体默认 80 GiB）不一致。

## 直接用电脑上的种子构建会发生什么

如果平板是用安装程序装的，开发者却直接用自己的 `seed-backup/data-account.dbr` 构建启动镜像并 `fastboot boot` / 刷入 `boot_a`，会发生：

- 内核在数据分区对应位置读到 persistent store header，但种子大小或 identity 对不上，日志出现 `NativeRamBlock: the persistent store holds no Data of this seed (header 3)`（大小相同但内容不同）或 `(header 1)`（大小/窗口位置不同）；
- 内核不会使用或重建这个 store，Data 只能从镜像里的只读种子运行；大于 2 GiB 的种子不能写回，随后大量 `disk2s1: device is not ready`、`apfs_fsync_internal_ext: ... cluster_push() failed`，系统可能停在首次设置或登录界面，桌面起不来，触屏看起来像失效；
- 这**不是**网络、驱动或触摸问题，也不代表平板里的数据已被删除。**不要用 `data-reset=1` 去“修复”**：它会用镜像里的种子重新初始化 Data store，清空已有数据。要保留原数据，必须使用与已安装 persistent store 匹配的种子。

## 回读已安装的种子

安装器写入当前 `boot_a` 的 payload 里包含本次实际使用的种子 `EFI/UniXNU/Payloads/scratch-data.img`。如果无法从平板直接取文件，可以临时启动安装器镜像，通过它自带的 USB 串口 shell 只读地取出 `boot_a` 里的种子：

1. 在电脑上执行 `fastboot boot installer.img`，**不要**点安装或更新，也不要点任何会写分区的按钮；
2. 安装器的 USB 串口会在电脑上出现（macOS 是 `/dev/cu.usbmodem*`），连接后是 root shell；
3. 在平板的 shell 里找到 `boot_a` 对应的块设备：查看 `/sys/class/block/*/uevent`，找到 `PARTNAME=boot_a` 的 `DEVNAME`（可能是 `/dev/sde14`，以实际为准；平板当前用的是 B 槽就找 `boot_b`），然后用安装器自带的模块取出种子：

   ```sh
   python3 -c 'import sys; sys.path[:0]=["/opt/installer/scripts","/opt/installer/installer/tablet"]; import bootimage; s,n=bootimage.Present(open("/dev/sde14","rb").read(201326592)).volume(); open("/tmp/seed.dbr","wb").write(s); print(len(s), "%012x" % n)'
   ```

   输出的第二个数是这台平板的设备编号，十六进制，和 `seed-backup/chip-id` 的写法一样。再用 base64 经串口传回电脑（安装器自带 Python 3）：

   ```sh
   python3 -c 'import base64,sys; sys.stdout.buffer.write(base64.b64encode(open("/tmp/seed.dbr","rb").read()))'
   ```

4. 在电脑上把收到的 base64 解码为种子文件，先备份原来的 `seed-backup/data-account.dbr`，再用回读文件构建，例如放到 `seed-backup/data-account.dbr` 后执行 `LIUQIN_RAM_GB=8 scripts/build-mac.sh boot ...`，或直接通过 `scripts/package.sh --data-ramdisk <回读的种子文件>` 构建。种子里有密码的哈希，还有自动登录用的、只做了简单混淆的密码，不要发给别人，也不要上传。若还要保持序列号/FairPlay 等设备身份一致，也应使用上一步读出的设备编号：先备份原来的 `seed-backup/chip-id`，再把它写进去；
5. 如果平板还能在安装器里点“更新 macOS”，让安装器自己更新更安全：安装器会读取当前启动分区里的种子并继续使用，不需要手工回读。

只有确认要清空 Data、用镜像中的种子重新开始时，才使用带 `data-reset=1` 的启动镜像。
