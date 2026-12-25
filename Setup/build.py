"""Build both native targets, then prepare the default scene."""
import subprocess
from pathlib import Path
import sys
import argparse
from concurrent.futures import ThreadPoolExecutor

root=Path(__file__).resolve().parents[1]

def run(script,*args):
    subprocess.run([sys.executable,'-B',script,*args],check=True,cwd=root)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native-only',action='store_true',help='Compile the two executables without the Python agent packages.')
    parser.add_argument('--refresh',action='store_true',help='Rebuild the example and keep its previous version in Scratch.')
    args=parser.parse_args()
    if not args.native_only and (root/'Scenes/Aurora').exists() and not args.refresh:
        raise SystemExit('Use --refresh to rebuild the existing Aurora example, or --native-only to keep it.')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run,['Native/build.py','Native/build_agent.py']))
    if not args.native_only:run('Setup/prepare.py',*(['--refresh'] if args.refresh else []))
