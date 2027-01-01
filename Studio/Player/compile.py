"""Compile the material programs named in a scene. Use the Windows DirectX compiler."""
import ctypes as C,sys,os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
scene,source=map(Path,sys.argv[1:3])
source=source.resolve()
scene=scene.resolve()
os.chdir(scene.parent)
P=C.c_void_p
compiler=C.WinDLL("d3dcompiler_47.dll").D3DCompileFromFile
compiler.argtypes=[C.c_wchar_p,P,P,C.c_char_p,C.c_char_p,C.c_uint,C.c_uint,C.POINTER(P),C.POINTER(P)]
compiler.restype=C.c_long
def getblob(p):
    if not p.value:return b''
    table=C.cast(p,C.POINTER(C.POINTER(P)))[0]
    def call(i,t):return C.WINFUNCTYPE(t,P)(table[i])(p)
    b=C.string_at(call(3,P),call(4,C.c_size_t))
    call(2,C.c_ulong)
    return b
def build(tokens):
    _,kind,fn,file=tokens
    target={'pixel':'ps_5_0','compute':'cs_5_0','vertex':'vs_5_0','quad':'vs_5_0'}[kind]
    code=P();msg=P()
    result=compiler(str(source),None,1,fn.encode(),target.encode(),1<<15,0,C.byref(code),C.byref(msg))
    message=getblob(msg).decode('utf-8','replace').strip('\0 \r\n')
    if result<0:raise SystemExit(f'{fn}: {message}')
    b=getblob(code)
    assert len(b)>32 and b[:4]==b'DXBC'
    out=Path(file)
    out.parent.mkdir(parents=True,exist_ok=True)
    if not out.exists() or out.read_bytes()!=b:out.write_bytes(b)
    return (fn,len(b),message)
with ThreadPoolExecutor(5) as pool:
    for name,length,warning in pool.map(build,(ln.split() for ln in scene.read_text().splitlines() if ln.startswith('program ') and (len(sys.argv)<=3 or ln.split()[2] in sys.argv[3:]))):
        print(name,length,'bytes')
        if warning and os.getenv('SHOW_SHADER_WARNINGS'):print(warning)
