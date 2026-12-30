"""Run python3 liuqin-swipe.py [seconds] > swipe.csv while scrolling.
Read-only UniXNU liuqin 0.1.10–0.1.13. No window, touch coordinates or process names.
Rates are driver counters, not optical measurements. busy is a trailing statistic.
"""
import csv
import re
import subprocess
import sys
import time

def snapshot():
    raw = subprocess.check_output(['/usr/sbin/sysctl','-n','kern.unixnu_disp_diag'], text=True)
    stamp = time.monotonic()
    def line(tag):
        return next(x for x in raw.splitlines() if x.startswith('['+tag+']'))
    def number(tag,key):
        return int(re.search(r'\b'+key+r'=(\d+)',line(tag))[1])
    rates = [number('swap stats',k) for k in ('retires','copy','in_flight','fence_waits')]
    rates += [number('touch','fr'),int(re.search(r'irq=\d+/(\d+)',line('touch'))[1]),number('touch','err')]
    rates += ([number('gpu handoff',k) for k in ('le4_17','to8_33','to16_67','over16_67','failed','unpaired')]
              if '[gpu handoff]' in raw else [None]*6)
    return stamp,rates,[number('gpu dcvs',k) for k in ('level','busy','therm_cap')]

seconds=int(sys.argv[1]) if len(sys.argv)>1 else 30
out=csv.writer(sys.stdout)
out.writerow('elapsed_s retires_per_s copy_per_s in_flight_per_s fence_waits_per_s touch_fr_per_s irq_per_s touch_err_per_s le4_17_per_s to8_33_per_s to16_67_per_s over16_67_per_s failed_per_s unpaired_per_s level_end busy_pct_end therm_cap_end'.split())
start,previous,_=snapshot()
wall_start=time.time()
last=start
for i in range(1,seconds*2+1):
    time.sleep(max(0,start+i/2-time.monotonic()))
    now,current,gpu=snapshot()
    if now-last<.25:
        continue
    rates=[round((b-a)/(now-last),2) if a is not None and b is not None and b>=a else '' for a,b in zip(previous,current)]
    out.writerow([round(now-start,3),*rates,*gpu])
    last,previous=now,current
if len(sys.argv)>2:
    with open(sys.argv[2], 'x') as stream:
        print(wall_start, wall_start + last - start, file=stream)
