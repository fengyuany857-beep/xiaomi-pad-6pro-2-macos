#!/usr/bin/env python3
"""解包核对启动产物中的充电代码和显示参数。"""
import argparse
import hashlib
import importlib.util
import json
import os
import plistlib
import struct
import subprocess
import sys
import tempfile
import tomllib
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'installer/tablet')]
import payload
import start_image

KERNEL = 'EFI/UniXNU/Payloads/kernel.macho'
DISPLAY_OPTIONS = ('vsync', 'vsync-fixed', 'dpu-scanout', 'offline-legacy-unit-scale', 'charge-auth', 'fb-gpu', 'mem-speed')
VERSION = os.getenv('LIUQIN_VERSION', '0.1.19')
SOURCES = {
    'ShengBattmgr': ('ShengBattmgr.c', 'ShengBattmgr.h'),
    'ShengChargeAuth': ('ShengChargeAuth.c', 'ShengChargeAuth.h'),
    'ShengBattery': ('ShengBattery.cpp', 'ShengBattmgr.h', 'ShengChargeAuth.h', 'BatteryReserve.h', 'ConnectorTemp.h', 'LiuqinStatus.h'),
}
MEMBERS = {'ShengBattmgr': 'ShengBattmgr.o', 'ShengChargeAuth': 'ShengChargeAuth.o', 'ShengBattery': 'ShengBattery.late.o'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def require(condition, message):
    if not condition:
        raise SystemExit(f'FAIL {message}')


def display_options(arguments, source):
    tokens = arguments.split() if isinstance(arguments, str) else arguments
    options = {}
    for token in tokens:
        name, _, value = token.partition('=')
        if name in DISPLAY_OPTIONS:
            require(name not in options and value.isdecimal(), f'{source} 中的 {name} 重复或无效')
            options[name] = value
    require(all(name in options for name in DISPLAY_OPTIONS), f'{source} 缺少显示启动参数')
    return options


def verify_boot_display(fat, expected):
    config = tomllib.loads(fat.read('EFI/UniXNU/unixnu.toml').decode('utf-8'))
    entries = [entry for entry in config['entry'] if entry['type'] == 'xnu']
    require(sum(entry['id'] == config['boot']['default'] for entry in entries) == 1,
            '启动负载缺少唯一的默认 XNU 启动项')
    for entry in entries:
        name = f'unixnu.toml 启动项 {entry["id"]}'
        require(display_options(entry.get('args', ''), name) == expected, f'{name} 的显示参数与 board.toml 不符')


def ar_members(path):
    """读取 BSD 扩展成员名和普通短名。"""
    data = path.read_bytes()
    require(data.startswith(b'!<arch>\n'), '静态归档头无效')
    members, at = {}, 8
    while at < len(data):
        header = data[at:at + 60]
        require(header[58:60] == b'`\n', '静态归档成员头无效')
        name = header[:16].decode().strip()
        size = int(header[48:58])
        body = data[at + 60:at + 60 + size]
        require(size == len(body), '静态归档成员截断')
        at += 60 + size + (size & 1)
        if name.startswith('#1/'):
            n = int(name[3:])
            name, body = body[:n].rstrip(b'\0').decode(), body[n:]
        members[name.rstrip('/')] = body
    return members


def check_kernel(image, revisions):
    require(image[:4] == b'\xcf\xfa\xed\xfe', '缺少 Mach-O 内核头')
    for stem, revision in revisions.items():
        require(revision.encode() + b'\0' in image, f'内核缺少 {stem} 的源码标识')
    return digest(image)


def check_volume(image, revisions, expected_display):
    fat = payload.Fat(image)
    verify_boot_display(fat, expected_display)
    kernel = check_kernel(fat.read(KERNEL), revisions)
    addon = fat.read(KERNEL + '.gpuaddon')
    require(addon[:8] == b'NGPUADD2', '启动负载缺少 MiPadTools 所在的附加包')
    count, _, end = struct.unpack_from('<IIQ', addon, 8)
    at = 24
    verified = {'kernel': kernel}
    for _ in range(count):
        n, _, size, compressed = struct.unpack_from('<IIQQ', addon, at)
        at += 24
        name = addon[at:at + n].rstrip(b'\0')
        at += (n + 7) & ~7
        if name.startswith(b'Applications/MiPadTools.app/Contents/MacOS/'):
            executable = zlib.decompress(addon[at:at + compressed])
            require(len(executable) == size and b'LiuqinBatterySOCValid\0' in executable
                    and b'panel.power.val.adapter\0' in executable, '启动负载内的 MiPadTools 缺少遥测修订')
            verified['MiPadTools'] = digest(executable)
        elif name == b'Library/LaunchDaemons/org.unixnu.liuqin.bootlog.plist':
            raw = zlib.decompress(addon[at:at + compressed])
            job = plistlib.loads(raw)
            require(job.get('RunAtLoad') and job['ProgramArguments'] ==
                    ['/bin/sh', '-c', (ROOT / 'scripts/archive-prev-log.sh').read_text()], '启动日志归档任务不匹配')
            verified['bootlog'] = digest(raw)
        elif name == b'GPUBundles/TurnipMetal.bundle/Contents/MacOS/TurnipMetal':
            driver = zlib.decompress(addon[at:at + compressed])
            markers = [b'liuqin-compose n=120', b'saved_kib=', b'after_submit_us=', b'trimmed_px=',
                       b'liuqin-wall n=120', b'liuqin-draw n=120', b'liuqin-buckets n=120',
                       b'liuqin-pass task_us=', b'links=%{public}s', b'modes=%{public}s', b'org.unixnu.liuqin.metal',
                       b'liuqin-pipeline', b'liuqin-metal-sync', b'future=']
            if VERSION != '0.2.0':
                markers.append(b'liuqin-turn ubwc_stage=')
            require(len(driver) == size and all(marker in driver for marker in markers),
                    '启动负载缺少候选版本图形驱动标记')
            if VERSION == '0.2.0':
                # The 0.2.0 candidate uses the upstream linear Conversion::Turn ABI.
                # UBWC/TurnTxf remains unsupported or unverified and must not be claimed by the image.
                require(b'liuqin-turn ubwc_stage=' not in driver,
                        '候选图形驱动不得宣称 UBWC/TurnTxf 支持')
            verified['TurnipMetal'] = digest(driver)
        at += (compressed + 7) & ~7
        require(at <= end == len(addon), '附加包成员超出范围')
    require({'MiPadTools', 'bootlog', 'TurnipMetal'} <= verified.keys(), f'启动负载缺少组件，已找到 {list(verified)}')
    return verified


def read_installer_pack(image, folder):
    """仅读取安装器 initrd 中打包的文件。"""
    spec = importlib.util.spec_from_file_location('build_installer', ROOT / 'scripts/build-installer.py')
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    ramdisk = start_image.boot_parts(image.read_bytes())[2]
    result = subprocess.run(['zstd', '-qdc'], input=ramdisk, capture_output=True, check=True)
    setup_path = 'opt/installer/installer/tablet/setup.py'
    installer.unpack_cpio(result.stdout, folder, lambda name: name == setup_path or name.startswith('pack/'))
    require((folder / setup_path).read_bytes() == (ROOT / 'installer/tablet/setup.py').read_bytes(),
            '安装器内的在线更新程序与当前提交不一致')
    return folder / 'pack'


def verify_installer(image, expected, version=VERSION):
    with tempfile.TemporaryDirectory(dir=image.parent) as folder:
        pack = read_installer_pack(image, Path(folder))
        info = json.loads((pack / 'pack.json').read_text())
        require(info['version'] == version, '安装器内版本与候选版本不符')
        installed_display = display_options(info.get('kernel_args', ''), '安装器 pack.json')
        require(installed_display == expected.get('display_options'), '安装器的显示参数与 macOS 阶段报告不符')
        require(info['payload_sha256'] == expected['payload_sha256'], '安装器内的负载哈希有变化')
        require(info['files'] and all(sha(pack / name) == value for name, value in info['files'].items()),
                '安装器内的文件与其清单不符')
        require(all(info['files'].get(name) == value for name, value in expected['files'].items()),
                '安装器内的文件与已解包验证的 macOS 阶段不符')
        require(all(sha(pack / name) == value for name, value in expected['seed'].items()), '安装器内的种子哈希异动')
    return {'installer_sha256': sha(image), 'bytes': image.stat().st_size,
            'payload_sha256': info['payload_sha256'], 'display_options': installed_display}


def verify_build(args):
    board = tomllib.loads((args.source / 'board.toml').read_text())
    expected_display = display_options(board['payload']['kernel_args'], 'board.toml')
    work = args.mipad / 'UniXNU/out/liuqin/macos-27.3-26C5035r/liuqin_macos'
    tree = work / 'tree'
    build = tree / 'build/native-legacy-display'
    source_hashes = {name: sha(args.source / 'package' / name)
                     for names in SOURCES.values() for name in names}
    revisions = {stem: f'liuqin-{stem}-' + digest(b''.join(bytes.fromhex(source_hashes[name]) for name in names))
                 for stem, names in SOURCES.items()}
    report = json.loads((build / 'build-report.json').read_text())
    require(report['battery_revisions'] == revisions, '构建报告的源码标识不一致')
    for name, value in source_hashes.items():
        key = f'kits/sheng/{name}'
        require(sha(tree / key) == value == report['source_sha256'][key], f'生成树或构建报告的 {name} 不一致')
    archive = build / 'libNativeLegacyDisplay.late.a'
    require(sha(archive) == report['archive_sha256'], '链接归档和构建报告不符')
    members = ar_members(archive)
    for stem, name in MEMBERS.items():
        obj = build / 'board' / name
        require(obj.stat().st_mtime >= args.started - 5, f'{name} 编译时间早于本次构建')
        require(members.get(name) == obj.read_bytes() and revisions[stem].encode() + b'\0' in members[name],
                f'链接归档缺少本轮编译的 {name}')

    linked, volume, boot = [work / p for p in ('kernel/kernel.macho', 'payload/payload.img', 'boot/boot.img')]
    require(all(p.stat().st_mtime >= args.started - 5 for p in (linked, volume, boot)), '启动文件早于本次构建')
    linked_sha = check_kernel(linked.read_bytes(), revisions)
    about = json.loads(volume.with_suffix('.json').read_text())
    require(about['kernel_sha256'] == linked_sha and about['payload_sha256'] == sha(volume), '负载清单与实际文件不符')
    require(display_options(about.get('kernel_args', ''), 'payload.json') == expected_display,
            '负载清单的显示参数与 board.toml 不符')
    fat = volume.read_bytes()
    status = check_volume(fat, revisions, expected_display)
    require(status['kernel'] == about['payload_kernel_sha256'], '负载内核与清单不符')
    build_tools = args.mipad / 'tools'
    os.environ['PATH'] = os.pathsep.join(str(build_tools / p) for p in ('env/bin', 'bin')) + os.pathsep + os.environ['PATH']
    core = args.mipad / 'UniXNU'
    spec = importlib.util.spec_from_file_location('ramdisk', core / 'scripts/unixnu/ramdisk.py')
    ramdisk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ramdisk)
    raw, tail, page = start_image.macos_kernel(boot.read_bytes())
    front, packed = payload.split(raw)
    with tempfile.TemporaryDirectory(dir=args.out) as folder:
        compressed, decoded = Path(folder, 'compressed'), Path(folder, 'decoded')
        compressed.write_bytes(packed)
        ramdisk.decode(compressed, decoded, core)
        require(sha(decoded) == about['payload_sha256'], '启动镜像内的 FAT 负载与验证过的负载镜像不符')

    pack = args.mipad / 'pack' / VERSION
    manifest = pack / 'pack.json'
    info = json.loads(manifest.read_text())
    require(info['version'] == VERSION, '安装包版本不符')
    require(display_options(info.get('kernel_args', ''), 'pack.json') == expected_display,
            '安装包的显示参数与 board.toml 不符')
    require(all(sha(pack / name) == value for name, value in info['files'].items()), '安装包成员与清单不符')
    require(all((pack / name).read_bytes() == data for name, data in
                [('front.bin', front), ('tail.dtb', tail), ('page.bin', page)]), '安装包引导部分与启动镜像不符')
    reference = args.mipad / 'UniXNU/out/ipsw/26C5035r/kernelcache.decompressed'
    decoded = subprocess.run(['zstd', '-qdc', '--long=31', f'--patch-from={reference}', pack / 'payload.zst'],
                             capture_output=True, check=True).stdout
    require(digest(decoded) == info['payload_sha256'], '安装包解压后的负载与清单不符')
    unseeded = payload.Fat(fat)
    unseeded.write(payload.SEED, b'')
    require(digest(unseeded.v) == info['payload_sha256'], '安装包负载与去除种子的启动负载不符')
    require(check_volume(decoded, revisions, expected_display) == status, '安装包的内核或 MiPadTools 内容有变化')
    seed = {p.relative_to(pack).as_posix(): sha(p) for p in sorted((pack / 'seed').rglob('*')) if p.is_file()}
    require(bool(seed), '安装包缺少种子')
    return dict(
        ok=True, status='PASS', commit=subprocess.check_output(['git', '-C', args.source, 'rev-parse', 'HEAD'], text=True).strip(),
        source_hashes=source_hashes, revisions=revisions, archive_sha256=sha(archive),
        final_files={'kernel_sha256': linked_sha, 'payload_sha256': about['payload_sha256'], 'boot_sha256': sha(boot),
                     'payload_contents_sha256': status},
        pack={'pack_json_sha256': sha(manifest), 'files': info['files'], 'payload_sha256': info['payload_sha256'],
              'seed': seed, 'display_options': expected_display},
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mipad', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--started', type=int)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--installer', type=Path)
    parser.add_argument('--stage-report', type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.installer:
        expected = json.loads(args.stage_report.read_text())
        require(expected.get('ok'), 'macOS 阶段未通过')
        result = verify_installer(args.installer, expected['pack'])
        output = 'installer-contents.json'
    else:
        result = verify_build(args)
        output = 'verification.json'
    (args.out / output).write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    print('PASS 已解包并校验', output)


if __name__ == '__main__':
    main()
