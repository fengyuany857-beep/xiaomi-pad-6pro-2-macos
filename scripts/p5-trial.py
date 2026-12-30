#!/usr/bin/env python3
"""Capture one foreground trial on liuqin without synthesizing any input."""
import argparse
import csv
import re
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import tempfile

scripts = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--replay', type=Path, help='summarize a saved trial without reading the device')
parser.add_argument('scene', nargs='?', choices=['idle', 'scroll', 'settings', 'resume'])
parser.add_argument('--seconds', type=int, default=30, choices=range(1, 181), metavar='1..180')
parser.add_argument('--expect-flags', type=lambda text: int(text, 0), choices=range(32))
args = parser.parse_args()
version = Path('/Library/Application Support/xiaomi-pad-6pro-2-macos/VERSION')


def snapshot(name):
    with (out / name).open('w') as stream:
        stream.write('version=' + version.read_text().strip() + '\n')
        for key in ('unixnu_disp_diag', 'unixnu_charger_diag'):
            data = subprocess.check_output(['/usr/sbin/sysctl', '-n', 'kern.' + key], text=True)
            for line in data.splitlines():
                if line.startswith(('[sleep', '[touch', '[gpu ', '[swap stats]', '[thermal', 'battery:', 'charger')):
                    print(line, file=stream)


def capture():
    snapshot('before.txt')
    print('Start', args.scene, args.seconds, 'seconds', flush=True)
    with (out / 'swipe.csv').open('w') as stream:
        subprocess.run([sys.executable, scripts / 'liuqin-swipe.py', str(args.seconds), out / 'window.txt'],
                       stdout=stream, check=True)
    snapshot('after.txt')
    print('Input complete. Reading counters.', flush=True)
    predicate = ('eventMessage BEGINSWITH "liuqin-turn " OR eventMessage BEGINSWITH "liuqin-frame " OR eventMessage BEGINSWITH "liuqin-compose " OR '
                 'eventMessage BEGINSWITH "liuqin-wall " OR eventMessage BEGINSWITH "liuqin-draw " OR '
                 'eventMessage BEGINSWITH "liuqin-buckets " OR eventMessage BEGINSWITH "liuqin-pass " OR '
                 'eventMessage BEGINSWITH "liuqin-pipeline " OR eventMessage BEGINSWITH "liuqin-metal-sync " OR '
                 'eventMessage CONTAINS "LIUQIN GPU: wake clock pair" OR '
                 '(process == "WindowServer" AND (eventMessage CONTAINS "Invalid event type: 11" OR '
                 'eventMessage CONTAINS "synchronize timed out" OR eventMessage CONTAINS "timed out fence")) OR '
                 '(process == "System Settings" AND eventMessage CONTAINS "deferral block timed out")')
    lo, hi = map(float, (out / 'window.txt').read_text().split())
    start = datetime.fromtimestamp(lo).strftime('%Y-%m-%d %H:%M:%S')
    result = subprocess.check_output(['/usr/bin/log', 'show', '--style', 'compact', '--start', start,
                                      '--predicate', predicate], text=True, errors='replace')
    with (out / 'render.log').open('w') as stream:
        for line in result.splitlines():
            if not re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}', line):
                continue
            if lo <= datetime.fromisoformat(line[:23]).timestamp() < hi:
                print(line, file=stream)


def counters():
    with (out / 'swipe.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    prev = 0
    bins = ('le4_17_per_s','to8_33_per_s','to16_67_per_s','over16_67_per_s')
    counts = [0.0]*4
    paired_window = 0
    sums, duration = {}, {}
    for row in rows:
        now = float(row['elapsed_s'])
        dt = now - prev
        if dt <= 0:
            raise ValueError('nonmonotonic CSV timestamps')
        prev = now
        for key in ('retires_per_s','touch_fr_per_s','busy_pct_end','failed_per_s','unpaired_per_s'):
            if row.get(key):
                sums[key] = sums.get(key, 0) + float(row[key])*dt
                duration[key] = duration.get(key, 0) + dt
        if all(row.get(k) for k in bins):
            paired_window += dt
            for i, key in enumerate(bins):
                counts[i] += float(row[key])*dt
    print(f'CSV duration={prev:.3f}s rows={len(rows)}')
    for key in sums:
        print(f'{key}={sums[key]/duration[key]:.2f} coverage={duration[key]:.3f}s')
    counts = list(map(round, counts))
    if sum(counts):
        print(f'handoff bins={counts} coverage={paired_window:.3f}s <=8.33ms={100*sum(counts[:2])/sum(counts):.2f}% '
              f'>16.67ms={100*counts[3]/sum(counts):.2f}%')
    else:
        print('No paired handoffs')
    def hid(name):
        m = re.search(r'^\[touch hid\] sent=(\d+) stationary=(\d+) failed=(\d+)',
                      (out / name).read_text(), re.M)
        return list(map(int, m.groups())) if m else []
    before, after = hid('before.txt'), hid('after.txt')
    if before and after:
        print('HID snapshot delta sent/stationary/failed',
              [b-a if b>=a else 'reset' for a,b in zip(before,after)])
    lines = (out / 'render.log').read_text(errors='replace').splitlines()
    if not (out / 'window.txt').exists():
        print('Legacy log may extend beyond CSV. Event counts cover the whole saved log.')
    for marker in ('Invalid event type: 11', 'liuqin-metal-sync main=1', 'synchronize timed out',
                   'timed out fence', 'deferral block timed out', 'wake clock pair'):
        print(marker, sum(marker in line for line in lines))
    if not any('liuqin-frame n=' in line for line in lines):
        print('No complete frame group recorded. Check display state and trial duration.')
    sys.stdout.flush()
    command = [sys.executable, scripts / 'summarize-composition.py', out / 'render.log']
    if args.expect_flags is None:
        command.append('--allow-unpaired')
    else:
        command.extend(['--expect-flags', str(args.expect_flags)])
    subprocess.run(command, check=True)

if bool(args.scene) == bool(args.replay):
    parser.error('choose a scene or --replay DIRECTORY')
if args.replay:
    out = args.replay
else:
    out = Path(tempfile.mkdtemp(prefix=f'{args.scene}-', dir=Path.cwd()))
    print('Version', version.read_text().strip(), 'trial', out, flush=True)
    capture()
counters()
print('Trial', out)
