#!/usr/bin/env python3
"""Summarize a compact WindowServer log captured during one controlled trial."""
import argparse
import re
from collections import Counter
from pathlib import Path


def summarize(path):
    totals = {kind: Counter() for kind in ('frame', 'wall', 'compose', 'draw')}
    groups = Counter()
    seen = set()
    for line in path.read_text(errors='replace').splitlines():
        match = re.search(r'liuqin-(frame|wall|compose|draw) n=\d+', line)
        if not match or line in seen:
            continue
        seen.add(line)
        kind = match[1]
        fields = {key: int(value) for key, value in re.findall(r'(\w+)=(\d+)', line[match.start():])}
        if 'late' not in fields and kind != 'draw':
            continue
        if kind == 'frame' and 'invalid' in fields and 'missing' not in fields:
            fields['unclassified'] = fields['invalid']
        groups[kind] += 1
        for key, value in fields.items():
            totals[kind][key] += value * fields['n'] if key.endswith('_us') else value
    for kind, data in totals.items():
        n = data['n']
        if not groups[kind]:
            continue
        if kind == 'draw':
            print('draw', ' '.join(f'{key}={value}' for key, value in data.items()))
            continue
        if not n:
            reasons = ' '.join(f'{k}={data[k]}' for k in ('missing','early','reversed','future','unclassified') if k in data)
            print(f"{kind} groups={groups[kind]} no valid samples invalid={data['invalid']} {reasons}")
            continue
        print(f"{kind} groups={groups[kind]} n={n} late={100*data['late']/n:.2f}%")
        if kind == 'wall' and data['gpu_n']:
            print(f"  raw_turn_us={data['turn_total_ns']/data['gpu_n']/1000:.1f}")
        for key, value in sorted(data.items()):
            if key.endswith('_us'):
                print(f'  {key}={value/n:.1f}')
            elif key not in ('n', 'late'):
                print(f'  {key}={value}')
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    parser.add_argument('--allow-unpaired', action='store_true')
    args = parser.parse_args()
    if not summarize(args.log)['frame']['n']:
        if not args.allow_unpaired:
            raise SystemExit('No valid display samples')
        print('WARNING: no valid frame pairs. Queue latency is unknown. Ignore zero timing fields.')
