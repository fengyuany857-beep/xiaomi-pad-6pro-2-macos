#!/usr/bin/env python3
"""Verify that the patched package/ShengBattmgr.c was compiled into the final macOS boot payload.

Checks the build reports, the fresh ShengBattmgr.o object, the link archive containing it, the
final boot/payload images, and the installer pack derived from the same build.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import time
import tomllib
from pathlib import Path


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def iso(seconds):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(seconds))


def contains(path, needle):
    with open(path, 'rb') as stream:
        tail = b''
        while True:
            block = stream.read(4 * 1024 * 1024)
            if not block:
                return False
            if needle in tail + block:
                return True
            tail = block[-len(needle):]


def describe(path):
    stat = path.stat()
    return dict(path=str(path), size=stat.st_size, sha256=sha(path), mtime=iso(stat.st_mtime), mtime_epoch=int(stat.st_mtime))


def ar_members(path):
    """Read an ar archive without relying on the host ar tool (GNU and BSD member names)."""
    data = path.read_bytes()
    if not data.startswith(b'!<arch>' + bytes([10])):
        return {}
    result, at = {}, 8
    while at + 60 <= len(data):
        header = data[at:at + 60]
        if header[58:60] != bytes([96, 10]):
            break
        name = header[0:16].decode('utf-8', 'replace').strip()
        size_text = header[48:58].decode('ascii', 'replace').strip()
        size = int(size_text or 0)
        body = data[at + 60:at + 60 + size]
        at += 60 + size + (size & 1)
        if name.startswith('#1/'):
            length = int(name[3:])
            name = body[:length].decode('utf-8', 'replace').rstrip('\x00')
            body = body[length:]
        else:
            name = name.rstrip('/')
        result[Path(name).name] = body
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mipad', type=Path, required=True)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--started', type=int, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out
    (out / 'verification').mkdir(parents=True, exist_ok=True)
    checks = []

    def check(name, ok, detail='', required=True):
        ok = bool(ok)
        checks.append(dict(name=name, ok=ok, required=required, detail=str(detail)))
        print(f'{"PASS" if ok else ("WARN" if not required else "FAIL")}: {name}: {detail}', flush=True)
        return ok

    source = args.source / 'package/ShengBattmgr.c'
    check('patched source exists', source.is_file(), source)
    source_sha = sha(source)
    print(f'ShengBattmgr.c sha256 = {source_sha}', flush=True)

    # 1. The generated build tree must expose the patched package directory as kits/sheng.
    tree_candidates = sorted((args.mipad / 'UniXNU/out').glob('**/tree/kits/sheng'))
    tree_matches = []
    for tree_pkg in tree_candidates:
        candidate = tree_pkg / 'ShengBattmgr.c'
        if candidate.is_file() and sha(candidate) == source_sha:
            resolved = candidate.resolve()
            tree_matches.append((tree_pkg, str(resolved)))
    check('build tree kits/sheng/ShengBattmgr.c is the patched source', bool(tree_matches),
          tree_matches or [str(p) for p in tree_candidates])

    # 2. The freshly compiled object must exist and be newer than the build start.
    objects = sorted((args.mipad / 'UniXNU/out').glob('**/ShengBattmgr.o'))
    check('ShengBattmgr.o object exists', bool(objects), [str(p) for p in objects])
    fresh_objects = [p for p in objects if p.stat().st_mtime >= args.started - 5]
    check('ShengBattmgr.o was compiled during this build', bool(fresh_objects),
          [f'{describe(p)} (build started {iso(args.started)})' for p in objects])
    object_info = [describe(p) for p in objects]
    object_sha = sha(fresh_objects[0]) if fresh_objects else ''

    # 3. Build report and link archive must carry the freshly built object.
    report_files = sorted((args.mipad / 'UniXNU/out').glob('**/build-report.json'))
    reports = []
    for report_path in report_files:
        try:
            report = json.loads(report_path.read_text())
        except Exception:
            continue
        reports.append((report_path, report))
    check('build-report.json exists', bool(reports), [str(p) for p, _ in reports])
    archives = sorted((args.mipad / 'UniXNU/out').glob('**/libNativeLegacyDisplay.late.a'))
    check('libNativeLegacyDisplay.late.a exists', bool(archives), [str(p) for p in archives])
    archive_members = []
    archive_member_sha = ''
    if archives:
        members = ar_members(archives[0])
        archive_members = sorted(members)
        if 'ShengBattmgr.o' in members:
            archive_member_sha = hashlib.sha256(members['ShengBattmgr.o']).hexdigest()
    check('link archive contains ShengBattmgr.o', any(Path(m).name == 'ShengBattmgr.o' for m in archive_members),
          archive_members)
    check('archive member ShengBattmgr.o equals freshly compiled object', bool(object_sha) and archive_member_sha == object_sha,
          f'member={archive_member_sha} object={object_sha}')
    archive_sha = sha(archives[0]) if archives else ''
    if reports:
        check('build-report archive_sha256 matches link archive', reports[0][1].get('archive_sha256') == archive_sha,
              f'report={reports[0][1].get("archive_sha256")} actual={archive_sha}')

    # 4. Final kernel, payload and boot image are newer than the build start and carry the board driver.
    work = args.mipad / 'UniXNU/out/liuqin/macos-27.3-26C5035r/liuqin_macos'
    final_files = {}
    for label, relative in (('kernel', 'kernel/kernel.macho'), ('payload', 'payload/payload.img'), ('boot', 'boot/boot.img')):
        path = work / relative
        check(f'final {label} exists', path.is_file(), path)
        if not path.is_file():
            continue
        info = describe(path)
        info['contains_sheng_battmgr_receive'] = contains(path, b'sheng_battmgr_receive')
        info['contains_check_limit'] = contains(path, b'check_limit')
        final_files[label] = info
        check(f'final {label} was produced during this build', path.stat().st_mtime >= args.started - 5,
              f'{path} mtime={info["mtime"]} build_start={iso(args.started)}')
    check('final payload carries sheng_battmgr_receive symbol', bool(final_files.get('payload', {}).get('contains_sheng_battmgr_receive')
          or final_files.get('kernel', {}).get('contains_sheng_battmgr_receive')),
          {k: {kk: vv for kk, vv in v.items() if kk.startswith('contains')} for k, v in final_files.items()}, required=False)

    # 5. Installer pack: all files listed in pack.json match their hashes.
    pack = args.mipad / 'pack/0.1.7'
    pack_json = pack / 'pack.json'
    check('pack/0.1.7/pack.json exists', pack_json.is_file(), pack_json)
    pack_info = {}
    parent_info = {}
    if pack_json.is_file():
        info = json.loads(pack_json.read_text())
        bad = []
        for name, digest in (info.get('files') or {}).items():
            target = pack / name
            if not target.is_file() or sha(target) != digest:
                bad.append(name)
        check('all pack.json file hashes match pack/0.1.7', not bad, bad or f'{len(info.get("files") or {})} files')
        pack_info = dict(pack_json=str(pack_json), pack_json_sha256=sha(pack_json),
                         version=info.get('version'), files=info.get('files'),
                         payload_sha256=info.get('payload_sha256'))
        board = tomllib.loads((args.source / 'board.toml').read_text())
        expected_args = board.get('payload', {}).get('kernel_args', [])
        raw_args = info.get('kernel_args', '')
        actual_args = set(raw_args if isinstance(raw_args, list) else str(raw_args).split())
        # build-mac.sh package() prepends --kernel-arg usb=4 exec-log=1 build-tag=a and
        # add gpu-turnip=1; unixnu payload.py drops board args whose key is overridden.
        override_keys = {'usb', 'exec-log', 'build-tag', 'gpu-turnip'}
        expected_args = [item for item in expected_args if item.split('=', 1)[0] not in override_keys]
        missing_args = [item for item in expected_args if item not in actual_args]
        check('pack.json kernel_args include board.toml arguments', not missing_args, missing_args or f'{len(expected_args)} args')
        check('pack.json carries vsync=120 and charge-auth=1',
              {'vsync=120', 'vsync-fixed=1', 'charge-auth=1'} <= actual_args,
              sorted({'vsync=120', 'vsync-fixed=1', 'charge-auth=1'} & actual_args))
    parent_json = pack.parent / '0.1.7.json'
    if parent_json.is_file():
        parent_info = describe(parent_json)

    result = dict(
        title='基于 0.1.7 的充电测试版',
        started_utc=iso(args.started),
        source=describe(source),
        build_reports=[dict(path=str(rp), archive_sha256=report.get('archive_sha256'),
                            compiled_object_sha256=report.get('compiled_object_sha256'))
                       for rp, report in reports],
        objects=object_info,
        archive=describe(archives[0]) if archives else None,
        archive_contains_shengbattmgr_o=any(Path(m).name == 'ShengBattmgr.o' for m in archive_members),
        final_files=final_files,
        pack=pack_info,
        pack_record=parent_info,
        checks=checks,
        ok=all(item['ok'] for item in checks if item.get('required', True)),
    )
    (out / 'verification' / 'verification.json').write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n')
    lines = ['# 基于 0.1.7 的充电测试版 — ShengBattmgr.c 编译进入启动负载核对', '',
             f'- build start (UTC): {iso(args.started)}',
             f'- patched package/ShengBattmgr.c sha256: `{source_sha}`',
             f'- result: **{"PASS" if result["ok"] else "FAIL"}**', '']
    for item in checks:
        lines.append(f'- [{"x" if item["ok"] else " "}] {item["name"]}: {item["detail"]}')
    lines += ['', '## 最终启动负载与 pack', '', '```json', json.dumps(dict(final_files=final_files, pack=pack_info), indent=2, ensure_ascii=False), '```', '']
    (out / 'verification' / 'verification.md').write_text('\n'.join(lines))
    if not result['ok']:
        sys.exit(1)


if __name__ == '__main__':
    main()
