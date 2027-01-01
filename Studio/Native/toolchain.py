"""Build an x64 executable with the release manifest and its own version information."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import tempfile
import time

HERE=Path(__file__).resolve().parent

def build(agent=False):
    compiler=shutil.which(os.environ.get('SOMA_CXX') or 'g++.exe')
    if not compiler:
        raise SystemExit('Add 64-bit MinGW-w64 g++ to PATH or set SOMA_CXX to the executable.')
    env=os.environ.copy()
    env['PATH']=str(Path(compiler).parent)+os.pathsep+env['PATH']
    env['SOURCE_DATE_EPOCH']='0'
    res=Path(compiler).with_name('windres.exe')
    if not res.is_file() or not subprocess.check_output([compiler,'-dumpmachine'],env=env).startswith(b'x86_64-w64-mingw32'):
        raise SystemExit('Use x86_64-w64-mingw32 and windres.exe from the same installation.')
    binary=HERE/('SomaAgent.exe' if agent else 'Soma.exe')
    flags=['-DSOMA_AGENT'] if agent else []
    with tempfile.TemporaryDirectory(dir=HERE) as folder:
        # Use relative paths for Windows installations that contain spaces.
        tmp=Path(folder).relative_to(HERE)
        resource=tmp/'metadata.o'
        subprocess.run([res,*flags,'-i','soma.rc','-O','coff','-o',resource],cwd=HERE,env=env,check=True)
        # Our resource already supplies the application manifest.
        spec=tmp/'end.spec'
        (HERE/spec).write_text('*endfile:\ncrtend.o%s\n\n',encoding='ascii')
        exe=tmp/binary.name
        args=[compiler,*flags,'-std=c++17','-O3','-static','-s','-Wl,--no-insert-timestamp',
              '-specs='+str(spec),'entry.cpp',resource,'-o',exe]
        args+=['-l'+lib for lib in 'd3d11 d3dcompiler dxgi windowscodecs ole32 uuid gdi32 user32 shell32'.split()]
        subprocess.run(args,cwd=HERE,env=env,check=True)
        for attempt in range(20):
            try:
                (HERE/exe).replace(binary)
                break
            except PermissionError:
                if attempt==19:raise
                time.sleep(.5)
    print(hashlib.sha256(binary.read_bytes()).hexdigest(),binary.name,flush=True)
