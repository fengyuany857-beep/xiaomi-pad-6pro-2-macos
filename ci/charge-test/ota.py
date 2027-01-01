#!/usr/bin/env python3
"""Chain the exact pack build and prepare a manually published GitHub release."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

REPO = 'fengyuany857-beep/xiaomi-pad-6pro-2-macos'
API = 'https://api.github.com/repos/' + REPO
UPLOAD = 'https://uploads.github.com/repos/' + REPO
VERSION = os.getenv('LIUQIN_VERSION', '0.1.19')
BRANCH = os.getenv('LIUQIN_BRANCH') or 'p9/liuqin-' + VERSION
OTA_WORKFLOW_ID = os.getenv('OTA_WORKFLOW_ID', 'charge-test-package')


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def request(url, headers, data=None):
    if isinstance(data, dict):
        headers = dict(headers, **{'Content-Type': 'application/json'})
        data = json.dumps(data).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=300) as response:
        return json.load(response)


def chain(commit):
    app, parent = os.environ['CODEMAGIC_APP_ID'], os.environ['CM_BUILD_ID']
    require(all(re.fullmatch('[0-9a-f]{24}', x) for x in (app, parent)), 'Invalid Codemagic ID')
    variables = {'PACK_BUILD_ID': parent, 'OTA_PARENT_COMMIT': commit}
    request(f'https://codemagic.io/api/v3/apps/{app}/builds',
            {'x-auth-token': os.environ['CM_API_TOKEN']},
            {'workflow_id': OTA_WORKFLOW_ID, 'branch': BRANCH,
             'environment': {'variables': variables}})
    print('Queued', OTA_WORKFLOW_ID, 'for pack', parent, commit)


def verified_files(folder, commit):
    image = folder / 'installer.img'
    manifest = folder / 'installer.json'
    meta = json.loads(manifest.read_bytes())
    mac = json.loads((folder / 'macos-stage/verification/verification.json').read_bytes())
    checked = json.loads((folder / 'verification/installer-contents.json').read_bytes())
    with image.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    require(mac.get('ok') and mac['commit'] == commit, 'Pack commit mismatch')
    require(meta['version'] == VERSION and 0 < meta['size'] == image.stat().st_size <= 1 << 30,
            'Incorrect installer version or size')
    require(digest == meta['sha256'] == checked['installer_sha256'], 'Installer checksum mismatch')
    require(checked['payload_sha256'] == mac['pack']['payload_sha256'], 'Payload mismatch')
    return meta, {image.name: (image, digest), manifest.name: (manifest, hashlib.sha256(manifest.read_bytes()).hexdigest())}


def draft(folder, commit):
    meta, files = verified_files(folder, commit)
    headers = {'Authorization': 'Bearer ' + os.environ['OTA_GITHUB_TOKEN'],
               'Accept': 'application/vnd.github+json'}
    # A retry may complete a partial draft. Never replace assets or change a published release.
    matches = []
    page = 1
    while True:
        releases = request(f'{API}/releases?per_page=100&page={page}', headers)
        matches.extend(r for r in releases if r['tag_name'] == VERSION)
        if len(releases) < 100:
            break
        page += 1
    require(len(matches) <= 1, 'Ambiguous release, inspect drafts')
    if matches:
        release = matches[0]
    else:
        release = request(API + '/releases', headers, {
            'tag_name': VERSION, 'target_commitish': commit, 'draft': True, 'prerelease': False,
            'name': 'liuqin ' + VERSION,
            'body': meta['changes'] + '\n\nCommit ' + commit + '\n\nSHA-256 ' + meta['sha256']})
    require(release['draft'] and release['target_commitish'] == commit, 'Release already public or commit differs')
    rid = int(release['id'])
    existing = {a['name']: a for a in release['assets']}
    for name, (path, digest) in files.items():
        item = existing.get(name)
        if not item:
            current = request(f'{API}/releases/{rid}', headers)
            require(current['draft'] and current['target_commitish'] == commit, 'Draft changed')
            upload = dict(headers, **{'Content-Type': 'application/json' if name.endswith('.json') else 'application/octet-stream',
                                      'Content-Length': str(path.stat().st_size)})
            with path.open('rb') as data:
                item = request(f'{UPLOAD}/releases/{rid}/assets?name={name}', upload, data)
        require(item['state'] == 'uploaded' and item['size'] == path.stat().st_size and
                item.get('digest') == 'sha256:' + digest, 'Conflicting or incomplete draft asset: ' + name)
    print('Verified both files. Review draft at', release['html_url'])


if __name__ == '__main__':
    action = sys.argv[1]
    flag = {'chain': 'OTA_CHAIN', 'draft': 'OTA_DRAFT'}[action]
    if os.getenv(flag) != '1':
        print(flag, 'disabled')
        sys.exit(0)
    require(os.getenv('CM_BRANCH') == BRANCH and not os.getenv('CM_PULL_REQUEST_NUMBER'),
            'OTA requires the trusted release branch')
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    if action == 'chain':
        chain(head)
    else:
        draft(Path('cm-artifacts'), head)
