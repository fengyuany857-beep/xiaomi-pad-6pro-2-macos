#!/usr/bin/env python3
"""One attended P8 scroll trial. No synthetic input. Always begin with both controls off."""
import argparse
import signal
import subprocess
import sys
import time
from pathlib import Path

key = 'org.unixnu.liuqin.metal'
priority = 'kern.unixnu_ws_priority'
hits = 'kern.unixnu_ws_bypasses'
version = Path('/Library/Application Support/xiaomi-pad-6pro-2-macos/VERSION')

def output(*cmd):
    return subprocess.check_output(cmd, text=True).strip()

def controls():
    return output('notifyutil','-g',key), output('sysctl','-n',priority)

def apply(scene, mask, enable):
    if scene == 'priority':
        subprocess.run(['sudo','-n','sysctl','-w',priority+'='+str(int(enable))],check=True)
    elif mask:
        subprocess.run(['notifyutil','-s',key,str(mask if enable else 0)],check=True)
        subprocess.run(['notifyutil','-p',key],check=True)

def stop(*_):
    raise KeyboardInterrupt

def main():
    masks = {'base':0,'bins':8,'txf':16,'priority':0,'trace':4,'trace-bins':12}
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',choices=masks)
    args=parser.parse_args()
    if version.read_text().strip() != '0.1.16':
        raise SystemExit('P8 required')
    initial=(key+' 0','0')
    if controls()!=initial:
        raise SystemExit('Another experiment is active. Inspect both controls.')
    if args.scene=='priority':
        subprocess.run(['sudo','-n','-v'],check=True)
    mask=masks[args.scene]
    for sig in (signal.SIGHUP,signal.SIGTERM):
        signal.signal(sig,stop)
    try:
        apply(args.scene,mask,True)
        if controls()!=(f'{key} {mask}',str(int(args.scene=='priority'))):
            raise RuntimeError('Unexpected controls')
        print('Begin scrolling now. Warm up for 5 seconds, then continue for 30 seconds.',flush=True)
        time.sleep(5)
        before=int(output('sysctl','-n',hits))
        subprocess.run([sys.executable,Path(__file__).with_name('p5-trial.py'),'scroll',
                        '--seconds','30','--expect-flags',str(mask)],check=True)
        print('Priority bypass delta including log processing:',int(output('sysctl','-n',hits))-before)
    finally:
        apply(args.scene,mask,False)
        current=controls()
        print('Final controls',current)
        if current!=initial:
            raise RuntimeError('Restore both controls immediately')

if __name__=='__main__':
    main()
