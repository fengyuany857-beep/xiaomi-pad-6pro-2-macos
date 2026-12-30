# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The seed of the data disk: what a new macOS data volume holds before its first start. The installer carries one small seed and, for each size,
the few pages that differ in it (scripts/make-installer-seed.py)."""
import errno
import hashlib
import json
import os
import struct

from disk import need

PAGE = 4096


def pages_of(blob):
    """(bytes of the disk, {page number: page}) of a packed seed (DBRDISK1)."""
    magic, version, page, size, count = struct.unpack_from('<8sIIQQ', blob)
    need(magic == b'DBRDISK1' and version == 1 and page == PAGE and count <= 65536, 'not a data seed')
    pages, at, end = {}, 32 + 16 * count, 0
    for index in range(count):
        offset, length = struct.unpack_from('<QQ', blob, 32 + 16 * index)
        need(length and not (offset | length) % PAGE and end <= offset <= size - length and at + length <= len(blob), 'the data seed is damaged')
        for step in range(0, length, PAGE):
            data = bytes(blob[at + step:at + step + PAGE])
            if any(data):
                pages[(offset + step) // PAGE] = data
        at, end = at + length, offset + length
    need(at == len(blob), 'the data seed is damaged')
    return size, pages


def pack(size, pages):
    runs = []
    for number in sorted(pages):
        if runs and runs[-1][0] + runs[-1][1] == number:
            runs[-1][1] += 1
        else:
            runs.append([number, 1])
    return struct.pack('<8sIIQQ', b'DBRDISK1', 1, PAGE, size, len(runs)) + b''.join(struct.pack('<QQ', a * PAGE, n * PAGE) for a, n in runs) + \
        b''.join(pages[number] for number in sorted(pages))


def identity(size, pages):
    """As the kernel computes it for a disk above 2 GiB (drivers/RamBlock/SeedDisk.h)."""
    digest = hashlib.sha256(b'SHNGSEED2' + struct.pack('<Q', size))
    for number in sorted(pages):
        digest.update(struct.pack('<Q', number) + pages[number])
    return digest.hexdigest()


def for_size(folder, most):
    """The seed with the largest known size of at most MOST GiB: (its bytes, size of the disk, identity)."""
    small = (folder / 'seed.dbr').read_bytes()
    known = json.loads((folder / 'sizes.json').read_text())
    need(hashlib.sha256(small).hexdigest() == known['seed'], 'the data seed is damaged')
    fitting = [int(gib) for gib in known['sizes'] if int(gib) <= most]
    need(fitting, 'there is too little room for the data of macOS')
    entry, blob = known['sizes'][str(max(fitting))], (folder / 'sizes.bin').read_bytes()
    _, pages = pages_of(small)
    for number, index in entry['pages']:
        pages[number] = blob[index * PAGE:index * PAGE + PAGE]
    for number in entry['gone']:
        pages.pop(number, None)
    need(identity(entry['bytes'], pages) == entry['identity'], 'the data seed of this size is damaged')
    return pack(entry['bytes'], pages), entry['bytes'], entry['identity']


def unpack(blob, path):
    """Write a packed seed's nonzero pages into a sparse raw image at LOGICAL size."""
    size, pages = pages_of(blob)
    with open(path, 'wb') as out:
        out.truncate(size)
        for number in sorted(pages):
            out.seek(number * PAGE)
            out.write(pages[number])
    return size


def _data_ranges(stream, logical):
    """(start, end) of the data regions of a sparse raw image; holes are not read."""
    fd = stream.fileno()
    position = 0
    while position < logical:
        try:
            start = os.lseek(fd, position, os.SEEK_DATA)
        except OSError as error:
            if error.errno == errno.ENXIO:
                return
            # A file system without SEEK_DATA: read the whole image.
            yield 0, logical
            return
        end = min(os.lseek(fd, start, os.SEEK_HOLE), logical)
        yield start, end
        position = end


def pack_raw(path):
    """Pack a sparse raw data image as DBRDISK1 and return (blob, identity), as the kernel hashes it above 2 GiB."""
    logical = path.stat().st_size
    need(0 < logical and logical % PAGE == 0, 'the data seed is damaged')
    chunk = 1 << 20
    extents, total = [], 32
    digest = hashlib.sha256(b'SHNGSEED2' + struct.pack('<Q', logical))
    with open(path, 'rb') as stream:
        last = -1
        for start, end in _data_ranges(stream, logical):
            first = start // chunk * chunk
            for base in range(first, end, chunk):
                if base <= last:
                    continue
                last = base
                stream.seek(base)
                length = min(chunk, logical - base)
                data = stream.read(length)
                need(len(data) == length, 'the data seed changed during packing')
                for at in range(0, length, PAGE):
                    page = data[at:at + PAGE]
                    if not any(page):
                        continue
                    offset = base + at
                    digest.update(struct.pack('<Q', offset // PAGE) + page)
                    if extents and extents[-1][0] + len(extents[-1][1]) == offset:
                        extents[-1][1] += page
                    else:
                        extents.append([offset, bytearray(page)])
                        total += 16
                    total += PAGE
                    need(total <= 256 * 1024 ** 2 and len(extents) <= 65536, 'the data seed is too large')
    out = bytearray(struct.pack('<8sIIQQ', b'DBRDISK1', 1, PAGE, logical, len(extents)))
    for offset, data in extents:
        out += struct.pack('<QQ', offset, len(data))
    for _, data in extents:
        out += data
    return bytes(out), digest.hexdigest()
