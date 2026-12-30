#!/usr/bin/env python3
"""Summarize a compact WindowServer log captured during one controlled trial."""
import argparse
import re
from collections import Counter
from pathlib import Path


def summarize(path):
    totals = {'frame': Counter(), 'compose': Counter()}
    groups = Counter()
    seen = set()
    for line in path.read_text(errors='replace').splitlines():
        match = re.search(r'liuqin-(frame|compose) n=\d+', line)
        if not match or line in seen:
            continue
        seen.add(line)
        kind = match[1]
        fields = {key: int(value) for key, value in re.findall(r'(\w+)=(\d+)', line[match.start():])}
        if not {'late', 'n'} <= fields.keys():
            continue
        groups[kind] += 1
        for key, value in fields.items():
            totals[kind][key] += value * fields['n'] if key.endswith('_us') else value
    for kind, data in totals.items():
        n = data['n']
        if not n:
            print(f"{kind} groups={groups[kind]} no valid samples invalid={data['invalid']} "
                  f"missing={data['missing']} early={data['early']} reversed={data['reversed']} future={data['future']}")
            continue
        print(f"{kind} groups={groups[kind]} n={n} late={100*data['late']/n:.2f}%")
        for key, value in sorted(data.items()):
            if key.endswith('_us'):
                print(f'  {key}={value/n:.1f}')
            elif key not in ('n', 'late'):
                print(f'  {key}={value}')
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    if not summarize(args.log)['frame']['n']:
        raise SystemExit('No valid display samples')
