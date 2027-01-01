"""Rebuild the optional stock Direct3D shader bundle from the installed sources."""
import sys,tempfile,subprocess,shutil
from pathlib import Path
import json,hashlib,os
ROOT=Path(__file__).resolve().parents[1]
LIB=ROOT/'Player/Studio'
files={'quad studioVS':'studioVS.cso','pixel studioPS':'studioPS.cso','pixel developPS':'developPS.cso'}
def main():
    with tempfile.TemporaryDirectory() as tmp:
        scene=Path(tmp)/'compile.scene'
        scene.write_text(''.join(f'program {k} {v}\n' for k,v in files.items()))
        subprocess.run([sys.executable,'-B',ROOT/'Player/compile.py',scene,LIB/'Studio.hlsl'],check=True,env={**os.environ,'SHOW_SHADER_WARNINGS':'1'})
        cache=LIB/'Compiled'
        cache.mkdir(exist_ok=True)
        for v in files.values():shutil.copyfile(Path(tmp)/v,cache/v)
        sources=[LIB/name for name in ('Studio.hlsl','Rays.hlsl','Surface.hlsl')]+[cache/v for v in files.values()]
        (cache/'sources.json').write_text(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},indent=2))
if __name__=='__main__':main()
