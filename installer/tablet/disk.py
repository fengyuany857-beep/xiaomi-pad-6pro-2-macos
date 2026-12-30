# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The partition table of the tablet's storage: reading it, sharing userdata between Android and macOS, giving it back.

Only two entries ever change: the end of userdata, and the partition "macos" behind it, or in its place where macOS gets everything. The rest
of the table, both of its copies, stays byte for byte as it was, and a table this does not know is refused before anything is written."""
import fcntl
import os
import struct
import time
import uuid
import zlib
from pathlib import Path

SECTOR = 4096
GIB = 1 << 30
MIB = 1 << 20
ALIGN = 4 * MIB // SECTOR
HEADER = struct.Struct('<8sIIIIQQQQ16sQIII')
ENTRY = struct.Struct('<16s16sQQQ72s')
APFS = uuid.UUID('7C3457EF-0000-11AA-AA11-00306543ECAC').bytes_le
USERDATA = uuid.UUID('1B81E7E6-F50D-419B-A739-2AEEF8DA3335').bytes_le, 1 << 60      # the kind and the flags of the factory's userdata
LEAST_ANDROID = 16      # GiB; what Ubuntu's port of this tablet found Android to need
BLKRRPART = 0x125f
BLKFLSBUF = 0x1261
# The partitions in front of userdata, in the order of the factory table. Their sizes differ between storage sizes; the names do not.
BEFORE = ('switch ssd dbg bk01 bk02 bk03 bk04 keystore frp countrycode misc bk05 logfs ffu oops devinfo metadata bk06 bk07 bk08 persist '
          'persistbak mtdblk crash_history minidump rawdump cust super vbmeta_system_a vbmeta_system_b bk010 mem mbnconfig rescue').split()


class Refused(Exception):
    """Something is not as this program knows it. Nothing was written because of it."""


def need(condition, message):
    if not condition:
        raise Refused(message)


class Partition:
    def __init__(self, index, data):
        self.index, self.data = index, bytes(data)
        self.kind, self.guid, self.first, self.last, self.flags, name = ENTRY.unpack(self.data)
        self.name = name.decode('utf-16-le', 'replace').split('\0')[0]

    @property
    def number(self):
        return self.index + 1

    @property
    def bytes(self):
        return (self.last - self.first + 1) * SECTOR


def header_crc(header, size):
    return zlib.crc32(header[:16] + bytes(4) + header[20:size])


class Table:
    """Both copies of a GPT, read and checked."""

    def __init__(self, path):
        self.path = str(path)
        with open(self.path, 'rb') as disk:
            self.header, self.entries = self._copy(disk, 1)
            self.backup, entries = self._copy(disk, self.fields[6])
        need(entries == self.entries, 'the two copies of the partition table differ')
        self.count, self.first_usable, self.last_usable = self.fields[11], self.fields[7], self.fields[8]
        self.parts = [Partition(i, self.entries[128 * i:128 * i + 128]) for i in range(self.count) if any(self.entries[128 * i:128 * i + 16])]
        self.parts.sort(key=lambda p: p.first)
        end = self.first_usable - 1
        for part in self.parts:
            need(end < part.first <= part.last <= self.last_usable, f'partition {part.name} overlaps another one')
            end = part.last

    @property
    def fields(self):
        return HEADER.unpack_from(self.header)

    @staticmethod
    def _copy(disk, lba):
        disk.seek(lba * SECTOR)
        header = disk.read(SECTOR)
        need(len(header) == SECTOR, 'the storage has no partition table with 4096-byte sectors')
        f = HEADER.unpack_from(header)
        need(f[0] == b'EFI PART' and 92 <= f[2] <= SECTOR and f[3] == header_crc(header, f[2]) and f[5] == lba and f[12] == 128 and 1 <= f[11] <= 128,
             f'the partition table at sector {lba} is damaged')
        disk.seek(f[10] * SECTOR)
        entries = disk.read(-(-f[11] * 128 // SECTOR) * SECTOR)
        need(zlib.crc32(entries[:f[11] * 128]) == f[13], f'the partition entries of sector {lba} are damaged')
        return header, entries

    def part(self, name):
        found = [p for p in self.parts if p.name == name]
        need(len(found) < 2, f'there are {len(found)} partitions named {name}')
        return found[0] if found else None

    def write(self, entries):
        """Write new entries into both copies, the backup first, and read them back. The old table is put back if that fails."""
        need(len(entries) == len(self.entries), 'wrong size of the partition entries')
        crc = zlib.crc32(entries[:self.count * 128])

        def renewed(header):
            header = bytearray(header)
            struct.pack_into('<I', header, 88, crc)
            struct.pack_into('<I', header, 16, header_crc(bytes(header), HEADER.unpack_from(header)[2]))
            return bytes(header)

        def put(new_backup, new_primary, new_entries):
            with open(self.path, 'r+b') as disk:
                for header in (new_backup, new_primary):
                    f = HEADER.unpack_from(header)
                    disk.seek(f[10] * SECTOR)
                    disk.write(new_entries)
                    disk.flush()
                    os.fsync(disk.fileno())
                    disk.seek(f[5] * SECTOR)
                    disk.write(header)
                    disk.flush()
                    os.fsync(disk.fileno())
        try:
            put(renewed(self.backup), renewed(self.header), entries)
            again = Table(self.path)
            need(again.entries == entries, 'the partition table does not read back as it was written')
            return again
        except Exception:
            put(self.backup, self.header, self.entries)
            raise


class Storage:
    """The disk with userdata, and what of it belongs to whom."""

    def __init__(self, path):
        self.path = str(path)
        self.table = Table(path)
        names = [p.name for p in self.table.parts]
        need(names[:len(BEFORE)] == BEFORE, 'the partitions are not those of a Xiaomi Pad 6 Pro')
        self.tail = names[len(BEFORE):]
        need(self.tail in (['userdata'], ['userdata', 'macos'], ['macos']),
             'behind the system partitions there is ' + (', '.join(self.tail) or 'nothing') + '; only userdata, macos, or both, are supported. '
             'If Ubuntu is installed, give its space back with its own installer first')
        self.userdata, self.macos = self.table.part('userdata'), self.table.part('macos')
        if self.macos:
            need(self.macos.last == self.table.last_usable, 'macos does not reach the end of the storage')
        if self.userdata and not self.macos:
            need(self.userdata.last == self.table.last_usable, 'userdata does not reach the end of the storage')

    def free(self, but=()):
        index = next((i for i in range(self.table.count) if i not in {p.index for p in self.table.parts} | set(but)), None)
        need(index is not None, 'the partition table has no free entry')
        return index

    def android(self):
        """Android's part: the index of its entry, kind, unique number, first sector and flags. Where macOS has everything, userdata as it was: from
        the end of the partitions before it, with the unique number that shared(0) handed on to macos."""
        data = self.userdata
        if data:
            return data.index, data.kind, data.guid, data.first, data.flags
        kind, flags = USERDATA
        return self.free(), kind, self.macos.guid, max(p.last for p in self.table.parts if p.name != 'macos') + 1, flags

    @property
    def room(self):
        """Whole GiB that Android and macOS share, or macOS has alone."""
        return (self.table.last_usable + 1 - self.android()[3]) * SECTOR // GIB

    def shared(self, android_gib):
        """The entries with ANDROID_GIB for userdata and the rest for macos; 0 is no userdata at all, only macOS."""
        index, kind, guid, first, flags = self.android()
        start = -(-(first + android_gib * GIB // SECTOR) // ALIGN) * ALIGN
        need((android_gib == 0 or android_gib >= LEAST_ANDROID) and start + ALIGN < self.table.last_usable, 'this size for Android does not fit')
        entries = bytearray(self.table.entries)
        if android_gib:
            ENTRY.pack_into(entries, 128 * index, kind, guid, first, start - 1, flags, 'userdata'.encode('utf-16-le'))
        else:
            entries[128 * index:128 * index + 128] = bytes(128)
        ENTRY.pack_into(entries, 128 * (self.macos.index if self.macos else self.free([index])), APFS, uuid.uuid4().bytes_le if android_gib else guid, start,
                        self.table.last_usable, 0, 'macos'.encode('utf-16-le'))
        return bytes(entries)

    def whole(self):
        """The entries with everything back to userdata."""
        entries = bytearray(self.table.entries)
        index, kind, guid, first, flags = self.android()
        ENTRY.pack_into(entries, 128 * index, kind, guid, first, self.table.last_usable, flags, 'userdata'.encode('utf-16-le'))
        if self.macos:
            entries[128 * self.macos.index:128 * self.macos.index + 128] = bytes(128)
        return bytes(entries)

    def apply(self, entries):
        self.table.write(entries)
        reread(self.path)
        self.__init__(self.path)


def reread(path):
    """Have the kernel take the new table."""
    if not str(path).startswith('/dev/'):
        return
    for attempt in range(20):
        with open(path, 'rb') as disk:
            try:
                fcntl.ioctl(disk, BLKRRPART)
                return
            except OSError:
                time.sleep(0.5)
    raise OSError('the kernel did not take the new partition table; restart the tablet and start again')


# The A/B bits of a boot partition's entry, as the bootloader keeps them: byte 6 of the attributes, bit 50 active, 51-53 starts left,
# 54 started successfully, 55 not startable.
ACTIVE, SUCCESSFUL, UNBOOTABLE = 1 << 50, 1 << 54, 1 << 55


def mark_successful(path, name):
    """Android marks its slot as started; macOS does not, and without the mark the bootloader gives a slot up after a few starts.
    Returns whether anything was written."""
    table = Table(path)
    part = table.part(name)
    need(part is not None, f'there is no {name}')
    wanted = (part.flags | SUCCESSFUL) & ~UNBOOTABLE
    if wanted == part.flags:
        return False
    entries = bytearray(table.entries)
    struct.pack_into('<Q', entries, 128 * part.index + 48, wanted)
    table.write(bytes(entries))
    return True


def nodes(sysfs='/sys/class/block'):
    """{partition name: (its node, its disk's node)} for every partition the kernel has."""
    found = {}
    for entry in sorted(Path(sysfs).iterdir()):
        try:
            facts = dict(line.split('=', 1) for line in (entry / 'uevent').read_text().splitlines() if '=' in line)
        except OSError:
            continue
        if 'PARTNAME' in facts:
            found[facts['PARTNAME']] = ('/dev/' + facts['DEVNAME'], '/dev/' + entry.resolve().parent.name)
    return found
