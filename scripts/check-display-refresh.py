#!/usr/bin/env python3
"""Host check that the board asks for the panel's 120 Hz cadence instead of the old 60 Hz cap."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
board = tomllib.loads((ROOT / 'board.toml').read_text())
args = board['payload']['kernel_args']
vsync = [arg for arg in args if arg.startswith('vsync=')]
assert vsync == ['vsync=120'], f'expected vsync=120 in kernel_args, got {vsync}'
assert 'vsync-fixed=1' in args, 'vsync-fixed=1 missing from kernel_args'
assert 'vsync=60' not in args, 'old vsync=60 cap is still present'
print('display refresh: PASS (vsync=120, vsync-fixed=1)')
