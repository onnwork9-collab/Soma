"""Install only the pinned agent dependencies into a project-local Python environment."""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import sys
import venv

ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheels',type=Path,help='Use a local directory of Windows wheels instead of PyPI.')
    args=parser.parse_args()
    if os.name!='nt' or sys.version_info[:2]!=(3,11) or struct.calcsize('P')!=8:
        raise SystemExit('Use Windows x64 with the 64-bit CPython 3.11 interpreter.')
    folder=ROOT/'.venv'
    if folder.resolve()!=folder or (folder.exists() and not (folder/'pyvenv.cfg').is_file()):
        raise SystemExit('The .venv path is in use. Extract Soma into a new folder.')
    python=folder/'Scripts/python.exe'
    if not python.exists():
        venv.EnvBuilder(with_pip=True).create(folder)
    options=['--index-url','https://pypi.org/simple']
    if args.wheels:
        options=['--no-index','--find-links',str(args.wheels.resolve(strict=True))]
    pip=[python,'-I','-m','pip','--isolated','--disable-pip-version-check']
    subprocess.run([*pip,'install','--only-binary=:all:','--require-hashes',*options,'-r',ROOT/'requirements.lock'],check=True)
    subprocess.run([*pip,'check'],check=True)
    subprocess.run([python,'-B','-c','import numpy, scipy, cv2'],cwd=ROOT,check=True)
    print('Agent dependencies installed in .venv. Use .venv\\Scripts\\python.exe for agent commands.')

if __name__=='__main__':
    main()
