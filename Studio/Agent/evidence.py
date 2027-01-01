"""Read the SM5 resource declarations in the compiled DXBC. Compare a scene's
actual shader bindings with the requested profile. This is not an image rating."""
from pathlib import Path
import json,struct
def resources(file):
    b=Path(file).read_bytes()
    if b[:4]!=b'DXBC' or len(b)<36:raise ValueError(f'Not a Direct3D shader: {file}')
    total,count=struct.unpack_from('<II',b,24)
    if total!=len(b) or count>256:raise ValueError('Unexpected DXBC length')
    for offset in struct.unpack_from(f'<{count}I',b,32):
        if b[offset:offset+4]!=b'RDEF':continue
        i=offset+8
        n,first=struct.unpack_from('<II',b,i+8)
        if n>512:raise ValueError('Unexpected resource count')
        slots={}
        for j in range(n):
            name,kind,_,_,_,slot,width,_=struct.unpack_from('<8I',b,i+first+32*j)
            if kind not in (1,2,5,7):continue
            if width>128:raise ValueError('Invalid resource span')
            key=b[i+name:b.index(b'\x00',i+name)].decode('ascii')
            for index in range(slot,slot+width):slots[index]=key
        return slots
    raise ValueError(f'Compile with resource metadata enabled: {file}')
def inspect(scene,quality="cinema"):
    scene=Path(scene)
    src=[s.split() for s in scene.read_text(encoding='utf-8-sig').splitlines() if s.strip() and not s.lstrip().startswith('#')]
    shaders={s[2]:resources(scene.parent/s[3]) for s in src if s[0:2]==['program','pixel']}
    static={int(s[1]) for s in src if s[0] in ('field','texture','texture_srgb','weights')}
    probes={s[1]:(int(s[2]),int(s[3])) for s in src if s[0]=='probe'}
    active={};issues=set();consumers=set();draws=0
    for op in src:
        if op[0]!='pass' or op[5]=='-':continue
        draws+=1
        name=op[5]
        if name not in shaders:issues.add('Missing pixel program '+name);continue
        use=shaders[name]
        dynamic={int(key.split('=')[0]):key.split('=')[1] for key in op[6:] if '=' in key}
        for slot,key in use.items():
            if slot<64 and slot not in dynamic and slot not in static:
                issues.add(f'{name} needs t{slot} ({key})')
            if key=='somaEnvironmentMap':
                if dynamic.get(slot) not in probes:issues.add(name+' needs a reflection probe')
                else:consumers.add(name)
        active[name]=sorted(use.values())
    contract=scene.parent/'cinema.json'
    spec=json.loads(contract.read_text(encoding='utf-8-sig')) if contract.exists() else {}
    if set(spec)-{'require','min_probe_width','min_shadow_width','min_samples','description'}:
        raise ValueError('Unknown cinema.json field')
    if quality!='cinema':
        spec={k:v for k,v in spec.items() if k=='require'}
    for name,expected in spec.get('require',{}).items():
        if name not in active:issues.add('Missing draw for '+name)
        for key in set(expected)-set(active.get(name,[])):issues.add(name+' lost '+key)
    if spec.get('min_probe_width',0)>probes.get('somaProbe',(0,0))[0]:issues.add('Undersized reflection probe')
    if spec.get('min_shadow_width',0):
        shadows=[int(t[3]) for t in src if t[0]=='target' and t[2]=='z' and int(t[3])>0]
        if min(shadows,default=0)<spec['min_shadow_width']:issues.add('Undersized shadow map')
    if spec.get('min_samples',0):
        if min((int(s[3]) for s in src if s[0]=='samples'),default=0)<spec['min_samples']:issues.add('Reduced sample schedule')
    return dict(ok=not issues,issues=sorted(issues),draws=draws,active_pixel_programs=active,
                reflection_consumers=sorted(consumers),probes=probes,
                limits='Compiled resources and pass bindings. This does not measure pixel coverage, lighting accuracy or visual quality.')
if __name__=='__main__':
    import sys
    result=inspect(sys.argv[1])
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result['ok'] else 1)
