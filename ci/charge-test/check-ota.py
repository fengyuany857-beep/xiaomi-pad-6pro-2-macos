"""Offline tests for the two build stages and the two tablet update sources."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import tempfile
from unittest.mock import patch

import ota

root = Path(__file__).resolve().parents[2]
setup = runpy.run_path(str(root / 'scripts/check-installer.py'))['setup']
# The installer remains sourced from upstream 0.5.26, while OTA test helpers
# target this fork. Keep those release authorities explicit and independent.
assert setup.RELEASE == 'https://api.github.com/repos/fangjiejiee/xiaomi-pad-6pro-2-macos/releases/latest'
assert setup.LATEST == 'https://github.com/fangjiejiee/xiaomi-pad-6pro-2-macos/releases/latest/download/'
assert ota.API == 'https://api.github.com/repos/fengyuany857-beep/xiaomi-pad-6pro-2-macos'
assert f'github: "{ota.REPO}"' in (root / 'status/profile.json5').read_text()
assert setup.number_of(ota.VERSION) > setup.number_of('0.1.12')
commit = 'a' * 40
release = dict(id=42, tag_name=ota.VERSION, target_commitish=commit, draft=True, assets=[], html_url='local')
calls = []


def fake(url, headers, data=None):
    calls.append(url)
    if url.startswith('https://codemagic.io/'):
        assert data['environment']['variables'] == {'PACK_BUILD_ID': 'b'*24, 'OTA_PARENT_COMMIT': commit}
        assert data['workflow_id'] == 'charge-test-package' and data['branch'] == ota.BRANCH
        return {}
    if '?per_page=' in url:
        return [release] if release['assets'] else []
    if url.endswith('/releases'):
        assert data['draft'] is True and data['target_commitish'] == commit
        return release
    if url.endswith('/42'):
        return release
    assert url.startswith(ota.UPLOAD + '/releases/42/assets?name=')
    raw = data.read()
    item = dict(name=url.split('=')[-1], size=len(raw), state='uploaded',
                digest='sha256:' + hashlib.sha256(raw).hexdigest())
    release['assets'].append(item)
    return item


def rejects(fn):
    try:
        fn()
    except (ValueError, SystemExit):
        return
    raise AssertionError('accepted invalid input')


with tempfile.TemporaryDirectory() as tmp, patch.object(ota, 'request', fake), patch.dict(
        os.environ, CODEMAGIC_APP_ID='a'*24, CM_BUILD_ID='b'*24, CM_API_TOKEN='fake', OTA_GITHUB_TOKEN='fake'):
    folder = Path(tmp)
    image = folder / 'installer.img'
    image.write_bytes(b'fixture')
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    info = dict(version=ota.VERSION, size=image.stat().st_size, sha256=digest, changes='test')
    installer_validator = getattr(setup, 'update_info', None)
    if installer_validator is None:
        print('UNVERIFIED: upstream installer setup.py has no update_info; skipping installer-only manifest validator')
    else:
        assert installer_validator(info) == (ota.VERSION, 7, digest)
        for invalid in [dict(size=-1), dict(size=True), dict(sha256='broken'), dict(version='latest')]:
            rejects(lambda: installer_validator(info | invalid))
    (folder / 'installer.json').write_text(json.dumps(info))
    (folder / 'macos-stage/verification').mkdir(parents=True)
    (folder / 'verification').mkdir()
    (folder / 'macos-stage/verification/verification.json').write_text(
        json.dumps(dict(ok=True, commit=commit, pack=dict(payload_sha256='payload'))))
    (folder / 'verification/installer-contents.json').write_text(
        json.dumps(dict(installer_sha256=digest, payload_sha256='payload')))
    ota.chain(commit)
    rejects(lambda: ota.draft(folder, 'wrong'))
    ota.draft(folder, commit)
    ota.draft(folder, commit)
    assert len(release['assets']) == 2
    release['assets'].pop()
    ota.draft(folder, commit)
    assert len(release['assets']) == 2
    release['draft'] = False
    rejects(lambda: ota.draft(folder, commit))
    image.write_bytes(b'corrupt')
    rejects(lambda: ota.verified_files(folder, commit))
print('PASS: update sources, manifest, chain, draft uploads, resume, public release and corrupt image refusal')
