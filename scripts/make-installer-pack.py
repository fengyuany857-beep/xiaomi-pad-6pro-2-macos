#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""What the installer on the tablet needs of a macOS build, without Apple's system:

  make-installer-pack.py BUILD --base FOLDER --seed FOLDER --kernelcache FILE --ipsw URL --version VERSION OUTPUT

BUILD is the liuqin_macos folder of a finished build; --kernelcache is Apple's unpacked kernel of the same build. The folder of --base has
the boot.img, payload.img and payload.json of an image that was packaged with the seed of make-installer-seed.py and with 2 as the device
number, so with nobody's account and nobody's number. The result has the system's layout and checksums, where its parts are in Apple's IPSW, and the payload as a
difference to Apple's kernel. Runs on the Mac that made the build; needs zstd.

  make-installer-pack.py --add-to PACK --base FOLDER --seed FOLDER --kernelcache FILE

The same for a tablet with another size of memory (LIUQIN_RAM_GB): the build in --base goes into PACK beside the first one, as the difference
to that. The system and the seeds are the pack's own; the installer takes the build for the memory it finds."""
import argparse
import hashlib
import io
import json
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / 'installer/tablet'), str(REPO / 'scripts')]
import liuqin_variant  # noqa: E402
import payload  # noqa: E402
import start_image  # noqa: E402

BLOCK = 4096


class Web(io.RawIOBase):
    """A file on a server, read in ranges."""

    def __init__(self, url):
        self.url, self.at = url, 0
        with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=60) as reply:
            self.size = int(reply.headers['Content-Length'])

    def seekable(self):
        return True

    def readable(self):
        return True

    def seek(self, at, whence=0):
        self.at = at + (0, self.at, self.size)[whence]
        return self.at

    def readinto(self, out):
        count = min(len(out), self.size - self.at)
        if count <= 0:
            return 0
        request = urllib.request.Request(self.url, headers={'Range': f'bytes={self.at}-{self.at + count - 1}'})
        with urllib.request.urlopen(request, timeout=60) as reply:
            data = reply.read()
        out[:len(data)] = data
        self.at += len(data)
        return len(data)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sha_of(path):
    with open(path, 'rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def kernel_member(archive, record, url, wanted, size):
    """The IPSW has a packed kernel of 33 MB for every family of Macs, and only unpacking one tells whether it is the build's. The answer is
    kept beside the kernel, so that a later pack of the same IPSW and kernel downloads none of them."""
    known = json.loads(record.read_text()) if record.is_file() else {}
    if (known.get('url'), known.get('sha256')) == (url, wanted) and known.get('member') in archive.namelist():
        return known['member']
    for name in archive.namelist():
        if Path(name).name.startswith('kernelcache.release'):
            plain = kernelcache_of(archive.read(name))
            if len(plain) == size and sha(plain) == wanted:
                record.write_text(json.dumps(dict(url=url, sha256=wanted, member=name), indent=2) + '\n')
                return name
    return None


def build_of(base, seed):
    """What the installer needs of an image: (its record, the payload's volume without the seed, {name: data} of the parts around it)."""
    about = json.loads((base / 'payload.json').read_text())
    volume = (base / 'payload.img').read_bytes()
    raw, tail, page = start_image.macos_kernel((base / 'boot.img').read_bytes())
    front, _ = payload.split(raw)
    if sha(volume) != about['payload_sha256']:
        raise SystemExit('the payload differs from its record')
    fat = payload.Fat(volume)
    sizes = json.loads((seed / 'sizes.json').read_text())
    if sha(fat.read(payload.SEED)) != sizes['seed'] or payload.number_of(fat.read(payload.TREE)) != 2:
        raise SystemExit("the image is not one for the installer: it has somebody's data seed or device number")
    fat.write(payload.SEED, b'')
    return about, bytes(fat.v), {'front.bin': front, 'tail.dtb': tail, 'page.bin': page}


def difference(volume, source, output):
    """VOLUME as what has to be changed in SOURCE."""
    with tempfile.TemporaryDirectory() as folder:
        blank = Path(folder, 'volume')
        blank.write_bytes(volume)
        subprocess.run(['zstd', '-q', '-f', '-19', '-T0', '--long=31', f'--patch-from={source}', blank, '-o', output], check=True)


def add(pack, base, seed, kernelcache, memory):
    info = json.loads((pack / 'pack.json').read_text())
    if memory == info['memory']:
        raise SystemExit(f'the pack is itself one for {memory} GB')
    if sha_of(seed / 'sizes.json') != sha_of(pack / 'seed/sizes.json'):
        raise SystemExit("the seeds are not the pack's")
    about, volume, parts = build_of(base, seed)
    folder = pack / f'memory-{memory}'
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    with tempfile.TemporaryDirectory() as scratch:
        first = Path(scratch, 'first')
        subprocess.run(['zstd', '-d', '-q', '--long=31', f'--patch-from={kernelcache}', pack / 'payload.zst', '-o', first], check=True)
        if sha_of(first) != info['payload_sha256']:
            raise SystemExit("the pack's own payload does not come out of it")
        difference(volume, first, folder / 'payload.zst')
    for name, data in parts.items():
        (folder / name).write_bytes(data)
    info.setdefault('variants', {})[str(memory)] = dict(board=board_of(memory).get('board', {}).get('description', ''), kernel_args=about['kernel_args'], payload_sha256=sha(volume))
    info['files'].update({f'{folder.name}/{path.name}': sha_of(path) for path in sorted(folder.iterdir())})
    (pack / 'pack.json').write_text(json.dumps(info, indent=1, sort_keys=True) + '\n')
    for path in sorted(folder.iterdir()):
        print(f'{path.stat().st_size:>10} {path.relative_to(pack)}')


def board_of(memory):
    return liuqin_variant.board_for(REPO, str(memory))


def main():
    if any(word.startswith('--add-to') for word in sys.argv):
        parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
        for name in ('add-to', 'base', 'seed', 'kernelcache'):
            parser.add_argument('--' + name, type=Path, required=True)
        args = parser.parse_args()
        return add(args.add_to, args.base, args.seed, args.kernelcache, int(liuqin_variant.ram()))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('build', type=Path)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--seed', type=Path, required=True)
    parser.add_argument('--kernelcache', type=Path, required=True, help='kernelcache.decompressed of the build')
    parser.add_argument('--ipsw', required=True, help="the IPSW's address on Apple's server")
    parser.add_argument('--version', required=True)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    memory = int(liuqin_variant.ram())
    # The IPSW as the build's record names it.
    root = json.loads((args.build / 'userdata/userdata-root.json').read_text())
    url = args.ipsw
    if not url.startswith('https://updates.cdn-apple.com/'):
        raise SystemExit(f'not an address of Apple: {url}')
    other = Web(url)     # the archive's reader keeps its own place
    archive = zipfile.ZipFile(io.BufferedReader(Web(url), 1 << 20))

    def member(name):
        info = archive.getinfo(name)
        other.seek(info.header_offset)
        head = other.read(30)
        return dict(member=name, start=info.header_offset + 30 + sum(struct.unpack_from('<HH', head, 26)), size=info.compress_size, method=info.compress_type)

    names = archive.namelist()
    identities = plistlib.loads(archive.read('BuildManifest.plist'))['BuildIdentities']
    paths = set()
    for identity in identities:
        manifest = identity['Manifest']
        found = {key: manifest[key]['Info']['Path'] for key in ('OS', 'Cryptex1,SystemOS', 'Cryptex1,AppOS') if key in manifest}
        if len(found) == 3:
            paths.add(tuple(found.values()))
    layout = {w['name']: w for w in root['windows']}
    tables = {o['name'].removesuffix('.vroot'): o for o in root['objects']}
    windows = []
    with open(args.build / 'userdata/userdata-root.img', 'rb') as image:
        manifest = image.read(BLOCK)
    chosen = None
    for files in paths:
        parts = dict(zip(('OS', 'SystemOS', 'App'), files))
        if all((args.kernelcache.parent / Path(file).name).exists() for file in files):
            chosen = parts
    if not chosen:
        raise SystemExit(f'none of the {len(paths)} sets of system images in the IPSW is the one of this build')
    for name in ('OS', 'SystemOS', 'App'):
        window, table, source = layout[name], tables[name], member(chosen[name])
        archived, packed = chosen[name].endswith('.aea'), source.pop('method')
        if packed not in ((0,) if archived else (0, 8)):
            raise SystemExit(f'{name} is packed in the IPSW in a way the installer does not know')
        source['kind'] = 'aea' if archived else 'deflate' if packed else 'raw'
        windows.append(dict(name=name, offset=window['offset'], size=window['size'], source=source,
                            table=dict(offset=table['offset'], size=table['size'], sha256=table['sha256'])))
    if sha(manifest) != root['manifest_sha256']:
        raise SystemExit('the manifest differs from its record')

    kernel = args.kernelcache.read_bytes()
    wanted = sha(kernel)
    name = kernel_member(archive, args.kernelcache.with_suffix('.member.json'), url, wanted, len(kernel))
    cache = dict(member(name), sha256=wanted, plain=len(kernel)) if name else None
    if not cache:
        raise SystemExit("the build's kernel is not in the IPSW")

    shutil.rmtree(args.output, ignore_errors=True)
    args.output.mkdir(parents=True)
    about, volume, parts = build_of(args.base, args.seed)
    difference(volume, args.kernelcache, args.output / 'payload.zst')
    for name, data in (*parts.items(), ('manifest.bin', manifest)):
        (args.output / name).write_bytes(data)
    shutil.copytree(args.seed, args.output / 'seed')
    info = dict(version=args.version, name='macOS 27.3 (26C5035r)', memory=memory, board=board_of(memory).get('board', {}).get('description', ''), kernel_args=about['kernel_args'],
                system=dict(url=url, image_bytes=root['image_bytes'], manifest_sha256=root['manifest_sha256'], windows=windows), kernelcache=cache,
                payload_sha256=sha(volume), files={p.name: sha_of(p) for p in sorted(args.output.iterdir()) if p.is_file()})
    (args.output / 'pack.json').write_text(json.dumps(info, indent=1, sort_keys=True) + '\n')
    for path in sorted(args.output.rglob('*')):
        if path.is_file():
            print(f'{path.stat().st_size:>10} {path.relative_to(args.output)}')
    print('download on the tablet:', sum(w['source']['size'] for w in windows) + cache['size'], 'bytes')


def kernelcache_of(im4p):
    """The kernel inside an IM4P, with Apple's own library on the Mac or liblzfse elsewhere."""
    import ctypes
    at, end = im4p.find(b'bvx2'), im4p.rfind(b'bvx$')
    data = im4p[at:end + 4]
    out = ctypes.create_string_buffer(256 << 20)
    if sys.platform == 'darwin':
        lib = ctypes.CDLL('/usr/lib/libcompression.dylib')
        lib.compression_decode_buffer.restype = ctypes.c_size_t
        size = lib.compression_decode_buffer(out, ctypes.c_size_t(len(out)), data, ctypes.c_size_t(len(data)), None, 0x801)
    else:
        lib = ctypes.CDLL('liblzfse.so.1')
        lib.lzfse_decode_buffer.restype = ctypes.c_size_t
        size = lib.lzfse_decode_buffer(out, ctypes.c_size_t(len(out)), data, ctypes.c_size_t(len(data)), None)
    return ctypes.string_at(out, size)


if __name__ == '__main__':
    main()
