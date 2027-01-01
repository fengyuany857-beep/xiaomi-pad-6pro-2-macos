#!/usr/bin/env python3
"""Host checks for board feature gates that must retain a clean fallback."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import liuqin_variant


def args_for(value):
    old = os.environ.get('LIUQIN_GPU_PRIME')
    try:
        if value is None:
            os.environ.pop('LIUQIN_GPU_PRIME', None)
        else:
            os.environ['LIUQIN_GPU_PRIME'] = value
        return liuqin_variant.board_for()['payload']['kernel_args']
    finally:
        if old is None:
            os.environ.pop('LIUQIN_GPU_PRIME', None)
        else:
            os.environ['LIUQIN_GPU_PRIME'] = old


baseline = args_for(None)
if any(item.startswith('gpu-prime=') for item in baseline):
    raise SystemExit('feature gate fallback changed the baseline board')
for value in ('0', '1'):
    arguments = args_for(value)
    matches = [item for item in arguments if item.startswith('gpu-prime=')]
    if matches != [f'gpu-prime={value}']:
        raise SystemExit(f'feature gate {value} did not produce one deterministic kernel argument: {matches!r}')
try:
    args_for('invalid')
except SystemExit:
    pass
else:
    raise SystemExit('invalid LIUQIN_GPU_PRIME was accepted')
print('feature gate host checks: PASS')
