"""Run regression tests in fresh Python processes on Windows."""
import argparse
import subprocess as sp
import sys
import time
from pathlib import Path

root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--video',action='store_true',help='Also require FFmpeg, ffprobe and libx264.')
args=parser.parse_args()
for name in ('register','native_checks','optics','expression_native','expression_agent','import_materials','camera_import','acceptance'):
    options=['--check'] if name=='register' else ['--video'] if name=='acceptance' and args.video else []
    start=time.perf_counter()
    p=sp.run([sys.executable,'-B','Tests/'+name+'.py',*options],cwd=root,capture_output=True,timeout=480)
    if p.returncode:
        sys.stderr.buffer.write(p.stdout+p.stderr)
        raise SystemExit('Failed '+name)
    print('PASS',name,round(time.perf_counter()-start,2),'s',flush=True)
print('All eight checks passed. Optional video test', 'included.' if args.video else 'skipped.')
