#!/usr/bin/env python3
"""Fetch the macOS Codemagic build's installer pack artifact and stage it in the Linux build checkout.

Uses the configured Codemagic API token from the CI secret variable CM_API_TOKEN. The macOS build
must be a finished build of this app on the same commit.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import time
import zipfile
from pathlib import Path

API = 'https://api.codemagic.io'
PACK_VERSION = os.getenv('LIUQIN_VERSION', '0.1.19')
PACK_WORKFLOW_ID = os.getenv('PACK_WORKFLOW_ID', 'charge-test-macos')


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def get_json(url, token):
    request = urllib.request.Request(url, headers={'x-auth-token': token})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def download(url, token, destination):
    request = urllib.request.Request(url, headers={'x-auth-token': token})
    with urllib.request.urlopen(request, timeout=600) as response, open(destination, 'wb') as output:
        shutil.copyfileobj(response, output, 1024 * 1024)


def pick_build(token, app_id, commit, workflow_id):
    data = get_json(API + '/builds', token)
    builds = data.get('builds') or []
    candidates = []
    for build in builds:
        if build.get('appId') != app_id or build.get('status') != 'finished':
            continue
        if build.get('fileWorkflowId') != workflow_id:
            continue
        build_commit = (build.get('commit') or {}).get('hash')
        if build_commit == commit:
            candidates.append((build.get('createdAt') or '', build))
    if not candidates:
        raise SystemExit(f'no finished charge-test-macos build found for app {app_id} commit {commit}')
    return max(candidates, key=lambda item: item[0])[1]['_id']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--stage', type=Path, required=True)
    parser.add_argument('--artifacts', type=Path, required=True)
    parser.add_argument('--build-id', default=os.environ.get('PACK_BUILD_ID') or '')
    parser.add_argument('--app-id', default=os.environ.get('CODEMAGIC_APP_ID') or '')
    args = parser.parse_args()
    token = os.environ.get('CM_API_TOKEN')
    if not token:
        raise SystemExit('CM_API_TOKEN is not set (must come from the Codemagic secret variable group)')
    commit = subprocess.check_output(['git', '-C', str(args.repo), 'rev-parse', 'HEAD'], text=True).strip()
    build_id = args.build_id.strip()
    if not build_id:
        if not args.app_id:
            raise SystemExit('PACK_BUILD_ID or CODEMAGIC_APP_ID is required')
        build_id = pick_build(token, args.app_id, commit, PACK_WORKFLOW_ID)
    print(f'macOS build id: {build_id}', flush=True)
    expected = os.environ.get('OTA_PARENT_COMMIT')
    if expected and expected != commit:
        raise SystemExit('Branch moved since the parent build, refusing mixed sources')
    deadline = time.monotonic() + (900 if expected else 0)
    while True:
        build = get_json(f'{API}/builds/{build_id}', token).get('build', {})
        if build.get('status') in ('failed', 'canceled', 'cancelled', 'timeout'):
            raise SystemExit('Parent build failed or was cancelled')
        available = any(a.get('type') == 'bundle' or str(a.get('name', '')).endswith('_artifacts.zip')
                        for a in build.get('artefacts') or [])
        if build.get('status') == 'finished' and available:
            break
        if time.monotonic() >= deadline:
            raise SystemExit('Parent build or archived artifacts unavailable')
        time.sleep(15)
    print(f'build status={build.get("status")} commit={(build.get("commit") or {}).get("hash")}',
          flush=True)
    if build.get('status') != 'finished':
        raise SystemExit(f'macOS build {build_id} is not finished: {build.get("status")}')
    build_commit = (build.get('commit') or {}).get('hash')
    if build_commit != commit or build.get('fileWorkflowId') != PACK_WORKFLOW_ID:
        raise SystemExit('macOS 构建的提交或工作流与本次打包不符')
    if args.app_id and build.get('appId') != args.app_id:
        raise SystemExit('macOS 构建与已配置的应用不符')

    args.stage.mkdir(parents=True, exist_ok=True)
    args.artifacts.mkdir(parents=True, exist_ok=True)
    artefacts = build.get('artefacts') or []
    if not artefacts:
        raise SystemExit('macOS build has no artefacts')
    print('artefacts:', [(a.get('name'), a.get('type'), a.get('size')) for a in artefacts], flush=True)
    bundle = next((a for a in artefacts if str(a.get('name', '')).endswith('_artifacts.zip')), None)
    if bundle is None:
        bundle = next((a for a in artefacts if a.get('type') == 'bundle'), None)
    if bundle is None:
        raise SystemExit('no artefact bundle found in macOS build')
    bundle_path = args.stage / 'macos-artifacts.zip'
    print(f'downloading {bundle["name"]} ({bundle.get("size")} bytes) ...', flush=True)
    download(bundle['url'], token, bundle_path)
    print(f'downloaded bundle sha256={sha(bundle_path)} size={bundle_path.stat().st_size}', flush=True)

    pack_tar = args.stage / 'charge-pack.tar.zst'
    extracted = args.stage / 'extracted'
    shutil.rmtree(extracted, ignore_errors=True)
    extracted.mkdir()
    found_tar = None
    verification = None
    with zipfile.ZipFile(bundle_path) as archive:
        names = archive.namelist()
        print(f'bundle entries: {len(names)}', flush=True)
        for name in names:
            if name.endswith('/'):
                continue
            target = extracted / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, open(target, 'wb') as output:
                shutil.copyfileobj(source, output)
            if name.endswith('charge-pack.tar.zst'):
                found_tar = target
            if name.endswith('verification/verification.json'):
                verification = json.loads(target.read_text())
    if found_tar is None:
        raise SystemExit('charge-pack.tar.zst not found in macOS build artifact bundle')
    sha_file = found_tar.with_name('charge-pack.tar.zst.sha256')
    if not sha_file.is_file() or sha_file.read_text().split()[0] != sha(found_tar):
        raise SystemExit('构建归档的 SHA-256 缺失或不一致')
    if not verification or not verification.get('ok') or verification.get('commit') != commit:
        raise SystemExit('macOS 构建校验未通过或不属于本次提交')

    # Copy macOS-stage reports/logs/tests/provenance into this build's cm-artifacts.
    mac_art = extracted / 'cm-artifacts'
    if mac_art.is_dir():
        for sub in ('logs', 'test-results', 'provenance', 'verification'):
            source_dir = mac_art / sub
            if not source_dir.is_dir():
                continue
            target_dir = args.artifacts / 'macos-stage' / sub
            shutil.rmtree(target_dir, ignore_errors=True)
            shutil.copytree(source_dir, target_dir)
            print(f'copied macOS stage {sub}: {len(list(target_dir.rglob("*")))} entries', flush=True)

    shutil.copyfile(found_tar, pack_tar)
    print(f'extracting {pack_tar.name} into {args.repo} ...', flush=True)
    with subprocess.Popen(['zstd', '-d', '-c', str(pack_tar)], stdout=subprocess.PIPE) as zstd:
        subprocess.run(['tar', '-xf', '-', '-C', str(args.repo)], stdin=zstd.stdout, check=True)
        if zstd.wait() != 0:
            raise SystemExit('zstd extraction failed')
    pack_dir = args.repo / 'pack' / PACK_VERSION
    pack_json = pack_dir / 'pack.json'
    if not pack_json.is_file():
        raise SystemExit(f'{pack_dir}/pack.json missing after extraction')
    info = json.loads(pack_json.read_text())
    expected = verification.get('pack') or {}
    if expected.get('pack_json_sha256') != sha(pack_json):
        raise SystemExit('pack.json in the transferred pack differs from the macOS build verification')
    bad = [name for name, digest in (info.get('files') or {}).items()
           if not (pack_dir / name).is_file() or sha(pack_dir / name) != digest]
    if bad:
        raise SystemExit(f'pack files failed hash verification: {bad}')
    edk2 = sorted((args.repo / 'UniXNU/out/feeds').glob('mu_basecore-*')) if (args.repo / 'UniXNU/out/feeds').is_dir() else []
    if not edk2:
        raise SystemExit('UniXNU/out/feeds/mu_basecore-* missing after extraction')
    print(f'{pack_dir} staged and verified; edk2={edk2[0]}', flush=True)


if __name__ == '__main__':
    main()
