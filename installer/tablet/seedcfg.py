# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Change the data seed's account and language settings when the installer asks for them.

The pack carries one seed with the default account admin (password admin) and Chinese settings. For another account or
region, the installer writes that seed's pages to a sparse image, mounts its APFS volume through the apfs module built for
this installer's Linux, changes the files there, unmounts it and packs the image again. The default settings need none of
that and keep the original seed byte for byte, unless it was made before the seeds named a language."""
import base64
import ctypes
import errno
import fcntl
import hashlib
import os
import re
import shutil
import struct
import tempfile
import uuid
from pathlib import Path

import seed

HERE = Path(__file__).resolve().parent
MODULE = HERE.parent / 'apfs.ko'
DEFAULT_USER, DEFAULT_PASSWORD, DEFAULT_REGION = 'admin', 'admin', 'zh_CN'
REGIONS = {
    'zh_CN': dict(language='zh-Hans', locale='zh_CN', zone='Asia/Shanghai', title='中国大陆（简体中文）'),
    'zh_TW': dict(language='zh-Hant', locale='zh_TW', zone='Asia/Taipei', title='台湾（繁体中文）'),
    'en_US': dict(language='en', locale='en_US', zone='America/New_York', title='美国（英语）'),
    'en_GB': dict(language='en', locale='en_GB', zone='Europe/London', title='英国（英语）'),
    'ja_JP': dict(language='ja', locale='ja_JP', zone='Asia/Tokyo', title='日本（日语）'),
    'ko_KR': dict(language='ko', locale='ko_KR', zone='Asia/Seoul', title='韩国（韩语）'),
}
# Names that cannot be a new local account: service records, and Shared which is the same folder as Shared on the
# case-insensitive Data volume (the list is the same one OnePlus's seed_settings uses).
RESERVED = (
    'root daemon nobody shared amavisd appowner appserver atsserver calendar clamav cyrusimap devdocs eppc ftp jabber lp '
    'mailman mcxalr mysql postfix qtss sandbox securityagent spotlight sshd teamsserver tokend unknown windowserver www'
).split()
DSLOCAL = 'private/var/db/dslocal/nodes/Default'
USERS = DSLOCAL + '/users'
GROUPS = DSLOCAL + '/groups'
LOGINWINDOW = 'Library/Preferences/com.apple.loginwindow.plist'
GLOBAL = 'Library/Preferences/.GlobalPreferences.plist'
HITOOLBOX = 'Library/Preferences/com.apple.HIToolbox.plist'
KCPASSWORD = 'private/etc/kcpassword'
KCPASSWORD_KEY = bytes.fromhex('7d895223d2bcddeaa3b91f')
ABC = {'InputSourceKind': 'Keyboard Layout', 'KeyboardLayout ID': 252, 'KeyboardLayout Name': 'ABC'}


def settings(user=None, password=None, region=None):
    """The settings with defaults filled in, validated; raises ValueError for an invalid account."""
    values = dict(user=user or DEFAULT_USER, password=DEFAULT_PASSWORD if password is None else password,
                  region=region or DEFAULT_REGION)
    if values['region'] not in REGIONS:
        raise ValueError('unknown region')
    fault = account_fault(values['user'], values['password'])
    if fault:
        raise ValueError(fault)
    return values


def account_fault(name, password):
    """What keeps NAME and PASSWORD from being an account: 'user', 'reserved' or 'password'; None when nothing does."""
    if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,30}', name):
        return 'user'
    if name in RESERVED:
        return 'reserved'
    return 'password' if not isinstance(password, str) or not password or '\0' in password or len(password) > 63 else None


def is_default(values):
    return (values.get('user', DEFAULT_USER) == DEFAULT_USER and values.get('password', DEFAULT_PASSWORD) == DEFAULT_PASSWORD
            and values.get('region', DEFAULT_REGION) == DEFAULT_REGION)


def localization(region):
    info = REGIONS[region]
    language, locale, zone = info['language'], info['locale'], info['zone']
    base, region_code = language.split('-')[0], locale.rsplit('_', 1)[-1]
    languages = [f'{language}-{region_code}'] + ([] if base == 'en' else [f'en-{region_code}'])
    return languages, locale, zone


def input_sources(language):
    if language != 'zh-Hans':
        return None
    bundle, mode = 'com.apple.inputmethod.SCIM', 'com.apple.inputmethod.SCIM.ITABC'
    enabled = [ABC, {'Bundle ID': bundle, 'InputSourceKind': 'Keyboard Input Method'},
               {'Bundle ID': mode, 'Input Mode': mode, 'InputSourceKind': 'Input Mode'}]
    return {'AppleEnabledInputSources': enabled, 'AppleSelectedInputSources': [ABC],
            'AppleCurrentKeyboardLayoutInputSourceID': 'com.apple.keylayout.ABC'}


def kcpassword(password):
    """The auto-login password as loginwindow's /etc/kcpassword stores it."""
    data = password.encode() + b'\0'
    data += bytes(-len(data) % 12)
    return bytes(byte ^ KCPASSWORD_KEY[i % len(KCPASSWORD_KEY)] for i, byte in enumerate(data))


def _chown(path, uid, gid):
    os.chown(path, uid, gid, follow_symlinks=False)


def _write(path, data, mode, uid, gid):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)
    _chown(path, uid, gid)


def _write_plist(path, values, mode, uid, gid):
    _write(path, bplist_dumps(values), mode, uid, gid)


def _int_at(blob, at):
    marker = blob[at]
    size = 1 << (marker & 0x0F)
    value = int.from_bytes(blob[at + 1:at + 1 + size], 'big', signed=size >= 8)
    return value, at + 1 + size


def _length_at(blob, at, nibble):
    return _int_at(blob, at) if nibble == 0x0F else (nibble, at)


def _read_object(blob, offsets, ref_size, number):
    at = offsets[number]
    marker = blob[at]
    kind, low = marker >> 4, marker & 0x0F
    at += 1
    if kind == 0x0:
        if low == 0x0:
            return None
        if low == 0x8:
            return False
        if low == 0x9:
            return True
        raise ValueError('unknown binary plist object')
    if kind == 0x1:
        size = 1 << low
        return int.from_bytes(blob[at:at + size], 'big', signed=size >= 8)
    if kind == 0x2:
        if low == 0x2:
            return struct.unpack_from('>f', blob, at)[0]
        if low == 0x3:
            return struct.unpack_from('>d', blob, at)[0]
        raise ValueError('unknown binary plist real')
    if kind == 0x4:
        count, at = _length_at(blob, at, low)
        return bytes(blob[at:at + count])
    if kind == 0x5:
        count, at = _length_at(blob, at, low)
        return blob[at:at + count].decode('ascii')
    if kind == 0x6:
        count, at = _length_at(blob, at, low)
        return blob[at:at + count * 2].decode('utf-16-be')
    if kind == 0x8:
        return int.from_bytes(blob[at:at + (1 << low)], 'big')
    if kind == 0xA:
        count, at = _length_at(blob, at, low)
        return [_read_object(blob, offsets, ref_size, _ref(blob, at + i * ref_size, ref_size)) for i in range(count)]
    if kind == 0xD:
        count, at = _length_at(blob, at, low)
        keys = [_read_object(blob, offsets, ref_size, _ref(blob, at + i * ref_size, ref_size)) for i in range(count)]
        values = [_read_object(blob, offsets, ref_size, _ref(blob, at + (count + i) * ref_size, ref_size)) for i in range(count)]
        return dict(zip(keys, values))
    if kind == 0x3:
        return struct.unpack_from('>d', blob, at)[0]
    raise ValueError(f'unsupported binary plist object 0x{marker:02x}')


def _ref(blob, at, size):
    return int.from_bytes(blob[at:at + size], 'big')


def bplist_loads(blob):
    """The binary plist reader for the seed's own files: the installer's Python has no xml, which plistlib needs."""
    if not blob.startswith(b'bplist00') or len(blob) < 40:
        raise ValueError('not a binary plist')
    trailer = blob[-32:]
    offset_size, ref_size = trailer[6], trailer[7]
    count, top, table = struct.unpack_from('>QQQ', trailer, 8)
    offsets = [_ref(blob, table + i * offset_size, offset_size) for i in range(count)]
    return _read_object(blob, offsets, ref_size, top)


def _int_bytes(value):
    if value < 0:
        if value < -(1 << 63):
            raise ValueError('binary plist integer too small')
        return 8, value.to_bytes(8, 'big', signed=True)
    for size in (1, 2, 4):
        if value < 1 << (8 * size):
            return size, value.to_bytes(size, 'big')
    if value < 1 << 63:
        return 8, value.to_bytes(8, 'big')
    if value < 1 << 64:
        return 16, value.to_bytes(16, 'big', signed=True)
    raise ValueError('binary plist integer too large')


def _length_prefix(marker, count):
    if count < 0x0F:
        return bytes([marker | count])
    size, data = _int_bytes(count)
    return bytes([marker | 0x0F, 0x10 | (size.bit_length() - 1)]) + data


def bplist_dumps(value):
    """Write VALUE (strings, bytes, integers, booleans, arrays and dictionaries) as a binary plist."""
    objects = []

    def add(item):
        index = len(objects)
        objects.append(None)
        if isinstance(item, bool):
            objects[index] = b'\x09' if item else b'\x08'
        elif item is None:
            objects[index] = b'\x00'
        elif isinstance(item, int):
            size, data = _int_bytes(item)
            objects[index] = bytes([0x10 | (size.bit_length() - 1)]) + data
        elif isinstance(item, float):
            objects[index] = b'\x23' + struct.pack('>d', item)
        elif isinstance(item, (bytes, bytearray)):
            objects[index] = ('data', bytes(item))
        elif isinstance(item, str):
            try:
                raw = item.encode('ascii')
                objects[index] = ('ascii', raw)
            except UnicodeEncodeError:
                objects[index] = ('utf16', item.encode('utf-16-be'))
        elif isinstance(item, (list, tuple)):
            objects[index] = ('array', [add(one) for one in item])
        elif isinstance(item, dict):
            keys = sorted(item)
            if any(not isinstance(key, str) for key in keys):
                raise TypeError('binary plist dictionary keys must be strings')
            objects[index] = ('dict', [add(key) for key in keys], [add(item[key]) for key in keys])
        else:
            raise TypeError(f'cannot write {type(item).__name__} to a binary plist')
        return index

    top = add(value)
    ref_size = 1 if len(objects) < 1 << 8 else 2 if len(objects) < 1 << 16 else 4

    def refs(numbers):
        return b''.join(number.to_bytes(ref_size, 'big') for number in numbers)

    body = bytearray(b'bplist00')
    offsets = []
    for obj in objects:
        offsets.append(len(body))
        if isinstance(obj, bytes):
            body += obj
        elif isinstance(obj, tuple) and obj[0] in ('data', 'ascii', 'utf16'):
            kind, raw = obj
            if kind == 'data':
                body += _length_prefix(0x40, len(raw)) + raw
            elif kind == 'ascii':
                body += _length_prefix(0x50, len(raw)) + raw
            else:
                body += _length_prefix(0x60, len(raw) // 2) + raw
        elif isinstance(obj, tuple) and obj[0] == 'array':
            body += _length_prefix(0xA0, len(obj[1])) + refs(obj[1])
        elif isinstance(obj, tuple) and obj[0] == 'dict':
            body += _length_prefix(0xD0, len(obj[1])) + refs(obj[1]) + refs(obj[2])
        else:
            raise TypeError('internal binary plist error')
    table = len(body)
    offset_size = 1 if table < 1 << 8 else 2 if table < 1 << 16 else 4 if table < 1 << 32 else 8
    for offset in offsets:
        body += offset.to_bytes(offset_size, 'big')
    body += b'\x00' * 6 + bytes([offset_size, ref_size]) + struct.pack('>QQQ', len(objects), top, table)
    return bytes(body)


def xml_loads(blob):
    """The same for the property lists macOS brings as XML. What a list does not hold is refused, not left out."""
    text = re.sub(r'<\?.*?\?>|<!--.*?-->|<!DOCTYPE[^>]*>', '', blob.decode('utf-8-sig'), flags=re.S)
    parts = [part for part in re.split(r'(<[^>]*>)', text) if part.strip() or not part.startswith('<') and part]

    def next_part():
        while parts and not parts[0].strip():
            parts.pop(0)
        if not parts:
            raise ValueError('the property list is cut off')
        return parts.pop(0).strip()

    def content(name):
        text = ''
        while parts and parts[0] != f'</{name}>':
            if parts[0].startswith('<'):
                raise ValueError(f'{parts[0]} in a {name}')
            text += parts.pop(0)
        next_part()
        for code, letter in (('&lt;', '<'), ('&gt;', '>'), ('&quot;', '"'), ('&apos;', "'")):
            text = text.replace(code, letter)
        return re.sub(r'&#(x?)([0-9a-fA-F]+);', lambda m: chr(int(m[2], 16 if m[1] else 10)), text).replace('&amp;', '&')

    def value(tag):
        name = tag.strip('</> ')
        if tag.endswith('/>'):
            empty = {'true': True, 'false': False, 'string': '', 'dict': {}, 'array': [], 'data': b''}
            if name in empty:
                return empty[name]
        elif name == 'dict':
            found = {}
            while (tag := next_part()) != '</dict>':
                if tag != '<key>':
                    raise ValueError(f'{tag} in place of a key')
                key = content('key')
                found[key] = value(next_part())
            return found
        elif name == 'array':
            found = []
            while (tag := next_part()) != '</array>':
                found.append(value(tag))
            return found
        elif name in ('string', 'integer', 'real', 'data'):
            return {'string': str, 'integer': lambda text: int(text, 16 if 'x' in text.lower() else 10), 'real': float, 'data': base64.b64decode}[name](content(name))
        raise ValueError(f'unknown in a property list: {tag}')
    if not next_part().startswith('<plist'):
        raise ValueError('not a property list')
    found = value(next_part())
    if next_part() != '</plist>':
        raise ValueError('more than one value in a property list')
    return found


def plist_loads(blob):
    return bplist_loads(blob) if blob.startswith(b'bplist') else xml_loads(blob)


def _load_plist(path):
    return plist_loads(path.read_bytes()) if path.is_file() else {}


def shadow(password):
    salt, iterations = os.urandom(32), 100000
    entropy = hashlib.pbkdf2_hmac('sha512', password.encode(), salt, iterations, 128)
    return bplist_dumps({'SALTED-SHA512-PBKDF2': {'entropy': entropy, 'iterations': iterations, 'salt': salt}})


def mutate(root, values):
    """Change the files of an already mounted seed at ROOT to VALUES (settings())."""
    root = Path(root)
    user, password, region = values['user'], values['password'], values['region']
    languages, locale, zone = localization(region)
    old_home = root / 'Users' / DEFAULT_USER
    home = root / 'Users' / user
    old_record = root / USERS / (DEFAULT_USER + '.plist')
    record_path = root / USERS / (user + '.plist')
    if user != DEFAULT_USER:
        if not old_home.is_dir():
            raise ValueError('the seed has no default home')
        if home.exists() or record_path.exists():
            raise ValueError('that account already exists')
        os.rename(old_home, home)
        os.rename(old_record, record_path)
        for group in ('admin', 'staff'):
            path = root / GROUPS / (group + '.plist')
            record = _load_plist(path)
            users = [name for name in record.get('users', []) if name != DEFAULT_USER]
            if user not in users:
                users.append(user)
            record['users'] = users
            _write_plist(path, record, 0o600, 0, 0)
    elif not record_path.is_file():
        raise ValueError('the seed has no default account')
    record = _load_plist(record_path)
    guid = (record.get('generateduid') or [str(uuid.uuid4()).upper()])[0]
    record.update({
        'name': [user], 'realname': [user] if user != DEFAULT_USER else record.get('realname', [user]), 'uid': ['501'], 'gid': ['20'], 'home': ['/Users/' + user],
        'shell': ['/bin/zsh'], 'generateduid': [guid], 'passwd': ['********'],
        'authentication_authority': [';ShadowHash;HASHLIST:<SALTED-SHA512-PBKDF2>'],
        'ShadowHashData': [shadow(password)], '_writers_passwd': [user], '_writers_realname': [user],
        '_writers_hint': [user],
    })
    _write_plist(record_path, record, 0o600, 0, 0)

    # System and account language/region, as Setup Assistant writes them when it is skipped.
    prefs = _load_plist(root / GLOBAL)
    prefs.update(AppleLanguages=languages, AppleLocale=locale)
    _write_plist(root / GLOBAL, prefs, 0o644, 0, 0)
    home_prefs = _load_plist(home / GLOBAL)
    home_prefs.update(AppleLanguages=languages, AppleLocale=locale)
    _write_plist(home / GLOBAL, home_prefs, 0o600, 501, 20)
    sources = input_sources(REGIONS[region]['language'])
    if sources:
        _write_plist(home / HITOOLBOX, sources, 0o600, 501, 20)

    # The region's template's .CFUserTextEncoding, when the seed carries it (as data-template.sh copies it).
    template = root / 'Library/User Template' / f'{locale}.lproj/.CFUserTextEncoding'
    if template.is_file():
        _write(home / '.CFUserTextEncoding', template.read_bytes(), 0o644, 501, 20)

    localtime = root / 'private/etc/localtime'
    if localtime.is_symlink() or localtime.exists():
        localtime.unlink()
    localtime.parent.mkdir(parents=True, exist_ok=True)
    os.symlink('/var/db/timezone/zoneinfo/' + zone, localtime)
    _chown(localtime, 0, 0)

    login = _load_plist(root / LOGINWINDOW)
    login['autoLoginUser'] = user
    _write_plist(root / LOGINWINDOW, login, 0o644, 0, 0)
    _write(root / KCPASSWORD, kcpassword(password), 0o600, 0, 0)


def _module():
    """Load the APFS module built for this installer's Linux, once."""
    if Path('/sys/module/apfs').is_dir():
        return
    libc = ctypes.CDLL(None, use_errno=True)
    fd = os.open(MODULE, os.O_RDONLY | os.O_CLOEXEC)
    try:
        if libc.syscall(273, ctypes.c_int(fd), ctypes.c_char_p(b''), ctypes.c_int(0)) != 0:
            error = ctypes.get_errno()
            raise OSError(error, f'cannot load {MODULE.name}: {os.strerror(error)}')
    finally:
        os.close(fd)


def _attach(path):
    """A free loop device with PATH attached; returns (loop fd, loop device path)."""
    control = os.open('/dev/loop-control', os.O_RDWR | os.O_CLOEXEC)
    try:
        number = fcntl.ioctl(control, 0x4C82, 0)       # LOOP_CTL_GET_FREE
    finally:
        os.close(control)
    device = f'/dev/loop{number}'
    loop = os.open(device, os.O_RDWR | os.O_CLOEXEC)
    raw = os.open(path, os.O_RDWR | os.O_CLOEXEC)
    try:
        fcntl.ioctl(loop, 0x4C00, raw)                # LOOP_SET_FD
    except BaseException:
        os.close(loop)
        raise
    finally:
        os.close(raw)
    return loop, device


def _detach(loop):
    try:
        fcntl.ioctl(loop, 0x4C01, 0)                  # LOOP_CLR_FD
    except OSError:
        pass
    os.close(loop)


def _mount(device, target):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p]
    libc.mount.restype = ctypes.c_int
    last = None
    for volume in range(4):
        options = f'readwrite,vol={volume}'.encode()
        if libc.mount(device.encode(), str(target).encode(), b'apfs', 0, options) == 0:
            return
        last = OSError(ctypes.get_errno(), f'cannot mount {device} volume {volume}: ' + os.strerror(ctypes.get_errno()))
    raise last


def _unmount(target):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.umount.argtypes = [ctypes.c_char_p]
    libc.umount.restype = ctypes.c_int
    os.sync()
    if libc.umount(str(target).encode()) != 0:
        error = ctypes.get_errno()
        raise OSError(error, f'cannot unmount the data seed: {os.strerror(error)}')


def apply(blob, identity, config, report=lambda stage: None):
    """Return (seed blob, identity) with CONFIG; the default settings leave BLOB unchanged."""
    values = settings(**(config or {}))
    if is_default(values) and localization(values['region'])[0][0].encode() in blob:
        report('default')
        return blob, identity
    base = Path('/run' if os.access('/run', os.W_OK) else tempfile.gettempdir())
    folder = Path(tempfile.mkdtemp(prefix='seedcfg-', dir=base))
    raw, point = folder / 'seed.raw', folder / 'mnt'
    try:
        report('write')
        seed.unpack(blob, raw)
        point.mkdir()
        _module()
        loop, device = _attach(raw)
        try:
            report('mount')
            _mount(device, point)
            try:
                report('change')
                mutate(point, values)
            finally:
                _unmount(point)
        finally:
            _detach(loop)
        report('pack')
        out, new_identity = seed.pack_raw(raw)
        size, pages = seed.pages_of(out)
        if seed.identity(size, pages) != new_identity:
            raise ValueError('the changed data seed does not pack consistently')
        return out, new_identity
    finally:
        shutil.rmtree(folder, ignore_errors=True)
