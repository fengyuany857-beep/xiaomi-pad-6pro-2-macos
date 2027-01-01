#!/usr/bin/env python3
"""Host checks for board feature gates that must retain a clean fallback."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import liuqin_variant

SCHEDULER = Path(__file__).resolve().parents[1] / 'drivers' / 'LiuqinGpu' / 'core' / 'GpuScheduler.cpp'
SCHEDULER_HEADER = Path(__file__).resolve().parents[1] / 'drivers' / 'LiuqinGpu' / 'core' / 'GpuScheduler.h'
scheduler_text = SCHEDULER.read_text()
scheduler_header = SCHEDULER_HEADER.read_text()
if '"gpu-ring-depth"' not in scheduler_text or 'ringDepth_=DefaultRingDepth' not in scheduler_header:
    raise SystemExit('GPU ring-depth gate is missing its default fallback')
if 'requested>=1u && requested<=MaxRingDepth' not in scheduler_text:
    raise SystemExit('GPU ring-depth gate is missing its bounded range')
if '>=ringDepth_)return false' not in scheduler_text:
    raise SystemExit('GPU scheduler does not use the gated ring depth')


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
