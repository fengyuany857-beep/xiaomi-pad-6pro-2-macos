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
import zipfile
from pathlib import Path

API = 'https://api.codemagic.io'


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


def pick_build(token, app_id, commit):
    data = get_json(API + '/builds', token)
    builds = data.get('builds') or []
    candidates = []
    for build in builds:
        if build.get('appId') != app_id or build.get('status') != 'finished':
            continue
        if build.get('fileWorkflowId') not in (None, 'charge-test-macos'):
            continue
        build_commit = (build.get('commit') or {}).get('hash')
        candidates.append((build_commit == commit, build.get('createdAt') or '', build))
    if not candidates:
        raise SystemExit(f'no finished charge-test-macos build found for app {app_id} commit {commit}')
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]['_id']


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
        build_id = pick_build(token, args.app_id, commit)
    print(f'macOS build id: {build_id}', flush=True)
    build = get_json(f'{API}/builds/{build_id}', token).get('build', {})
    print(f'build status={build.get("status")} commit={(build.get("commit") or {}).get("hash")}',
          flush=True)
    if build.get('status') != 'finished':
        raise SystemExit(f'macOS build {build_id} is not finished: {build.get("status")}')
    build_commit = (build.get('commit') or {}).get('hash')
    if build_commit != commit:
        print(f'note: macOS build commit {build_commit} differs from checkout {commit}; '
              'verifying by ShengBattmgr.c and pack hashes', flush=True)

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
    recorded_sha = None
    sha_file = extracted / 'cm-artifacts' / 'charge-pack.tar.zst.sha256'
    if sha_file.is_file():
        recorded_sha = sha_file.read_text().split()[0]
        if recorded_sha != sha(found_tar):
            raise SystemExit(f'charge-pack.tar.zst sha mismatch: {sha(found_tar)} != {recorded_sha}')
    print(f'charge-pack.tar.zst sha256={sha(found_tar)} (recorded={recorded_sha})', flush=True)
    if verification is None:
        raise SystemExit('verification/verification.json not found in macOS artifact bundle')
    if not verification.get('ok'):
        raise SystemExit('macOS build verification did not pass')
    source = verification.get('source') or {}
    checkout_source_sha = sha(args.repo / 'package/ShengBattmgr.c')
    if source.get('sha256') != checkout_source_sha:
        raise SystemExit(f'verification source sha {source.get("sha256")} != checkout ShengBattmgr.c {checkout_source_sha}')
    print(f'verified ShengBattmgr.c sha256={source.get("sha256")}', flush=True)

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
    pack_json = args.repo / 'pack/0.1.7/pack.json'
    if not pack_json.is_file():
        raise SystemExit('pack/0.1.7/pack.json missing after extraction')
    info = json.loads(pack_json.read_text())
    expected = verification.get('pack') or {}
    if expected.get('pack_json_sha256') and expected['pack_json_sha256'] != sha(pack_json):
        raise SystemExit('pack.json in the transferred pack differs from the macOS build verification')
    bad = [name for name, digest in (info.get('files') or {}).items()
           if not (args.repo / 'pack/0.1.7' / name).is_file() or sha(args.repo / 'pack/0.1.7' / name) != digest]
    if bad:
        raise SystemExit(f'pack files failed hash verification: {bad}')
    edk2 = sorted((args.repo / 'UniXNU/out/feeds').glob('mu_basecore-*')) if (args.repo / 'UniXNU/out/feeds').is_dir() else []
    if not edk2:
        raise SystemExit('UniXNU/out/feeds/mu_basecore-* missing after extraction')
    print(f'pack/0.1.7 staged and verified; edk2={edk2[0]}', flush=True)


if __name__ == '__main__':
    main()
