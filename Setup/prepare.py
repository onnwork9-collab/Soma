"""Build the editable Aurora example for the current shader compiler."""
from pathlib import Path
import argparse
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh',action='store_true',help='Keep the previous compiled example in Scratch.')
    args=parser.parse_args()
    from Tools import rig
    out=root/'Scenes/Aurora'
    if out.exists() and not args.refresh:
        raise SystemExit('Aurora already exists. Use --refresh to keep a backup and rebuild it.')
    scratch=root/'Scratch'
    scratch.mkdir(exist_ok=True)
    out.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        scene=Path(tmp)/'Aurora'
        meta=rig.prepare(root/'Examples/Aurora.glb',scene)
        if meta.get('warnings') or meta['frames']!=96:
            raise RuntimeError('Unexpected import result: '+str(meta.get('warnings')))
        subprocess.run([sys.executable,'-B',root/'Tests/register.py'],cwd=root,check=True)
        backup=None
        if out.exists():
            backup=Path(tempfile.mkdtemp(dir=scratch,prefix='previous-'))/'Aurora'
            out.rename(backup)
            print('Saved the previous example in',backup)
        try:scene.rename(out)
        except OSError:
            if backup and not out.exists():backup.rename(out)
            raise
    subprocess.run([sys.executable,'-B',root/'Tests/register.py','--check'],cwd=root,check=True)
    print('Built Aurora from the included GLB.',meta['detail'][1],'triangles and',meta['frames'],'frames.')

if __name__=='__main__':main()
