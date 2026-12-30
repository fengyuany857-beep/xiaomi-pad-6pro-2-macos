#!/usr/bin/env python3
"""Capture one foreground trial on liuqin without synthesizing any input."""
import argparse
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import tempfile

scripts = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene', choices=['idle', 'scroll', 'settings', 'resume'])
parser.add_argument('--seconds', type=int, default=30, choices=range(1, 181), metavar='1..180')
args = parser.parse_args()
out = Path(tempfile.mkdtemp(prefix=f'{args.scene}-', dir=Path.cwd()))
version = Path('/Library/Application Support/xiaomi-pad-6pro-2-macos/VERSION')
print('Version', version.read_text().strip(), 'trial', out, flush=True)

def snapshot(name):
    with (out / name).open('w') as stream:
        stream.write('version=' + version.read_text().strip() + '\n')
        for key in ('unixnu_disp_diag', 'unixnu_charger_diag'):
            data = subprocess.check_output(['/usr/sbin/sysctl', '-n', 'kern.' + key], text=True)
            for line in data.splitlines():
                if line.startswith(('[sleep', '[touch', '[gpu ', '[swap stats]', '[thermal', 'battery:', 'charger')):
                    print(line, file=stream)

snapshot('before.txt')
# Keep the first 120-frame group as a boundary sample. It may include previous work.
start = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
print('Start', args.scene, args.seconds, 'seconds', flush=True)
with (out / 'swipe.csv').open('w') as stream:
    subprocess.run([sys.executable, scripts / 'liuqin-swipe.py', str(args.seconds)], stdout=stream, check=True)
snapshot('after.txt')
print('Input complete. Reading counters.', flush=True)
predicate = ('eventMessage BEGINSWITH "liuqin-frame " OR eventMessage BEGINSWITH "liuqin-compose " OR '
             'eventMessage BEGINSWITH "liuqin-pipeline " OR eventMessage BEGINSWITH "liuqin-metal-sync " OR '
             'eventMessage CONTAINS "LIUQIN GPU: wake clock pair" OR '
             '(process == "WindowServer" AND eventMessage CONTAINS "Invalid event type: 11")')
with (out / 'render.log').open('w') as stream:
    subprocess.run(['/usr/bin/log', 'show', '--style', 'compact', '--start', start, '--predicate', predicate],
                   check=True, stdout=stream)
rows = (out / 'render.log').read_text().splitlines()
print('HID type 11 log entries', sum('Invalid event type: 11' in row for row in rows))
print('Slow synchronous main-thread render pipelines', sum('liuqin-metal-sync main=1' in row for row in rows))
if any('liuqin-frame n=' in row for row in rows):
    subprocess.run([sys.executable, scripts / 'summarize-composition.py', out / 'render.log'], check=True)
else:
    print('No frame group recorded. Check the display state and trial duration.')
print('Saved', out)
