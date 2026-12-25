"""Create portable Soma scenes. All motion evaluation and deformation runs in Native/Soma.exe."""
from pathlib import Path
import argparse,json,shutil,re,sys,subprocess as sp,tempfile,os,math
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
EXE=ROOT/'Native/Soma.exe'
def value(ok,reason):
    if not ok:raise ValueError(reason)
def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig')) if isinstance(p,(Path,str)) else p
def save(p,data):
    Path(p).write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8')
def vec(a,limit=1e6):
    v=np.asarray(a,dtype='d')
    value(v.shape==(3,) and np.isfinite(v).all() and np.max(abs(v))<=limit,'Expected three finite coordinates')
    return v.tolist()
def token(s):
    value(type(s)==str and s!='-' and len(s)>0 and len(s)<=256,'Invalid bone or track name')
    from urllib.parse import quote
    return quote(s,safe='._-')
def mesh(path,warnings=None):
    path=Path(path)
    j=w=None
    if path.suffix.lower()=='.npz':
        with np.load(path,allow_pickle=False) as a:
            v=a['vertices'];f=a['indices']
            if 'joints' in a or 'weights' in a:j,w=a['joints'],a['weights']
    elif path.suffix.lower()=='.obj':
        from Tools.objmesh import load
        with open(path,encoding='utf-8-sig') as fd:v,f=load(fd,warnings=warnings)
    elif path.suffix.lower()=='.bin':
        with path.open('rb') as h:
            nv,ni=map(int,np.fromfile(h,'<u4',2))
            value(8+48*nv+4*ni==path.stat().st_size,'Bad mesh file')
            v=np.fromfile(h,'<f4',nv*12).reshape(nv,12);f=np.fromfile(h,'<u4',ni)
    else:raise ValueError('Supply OBJ, NPZ, native BIN or use the GLB importer')
    v=np.asarray(v,dtype='<f4');f=np.asarray(f).reshape(-1,3)
    value(v.ndim==2 and v.shape[1]==12 and 3<=len(v)<=3500000 and np.isfinite(v).all(),'Invalid vertex array')
    value(np.issubdtype(f.dtype,np.integer) and 0<len(f)<=4000000 and np.min(f)>=0 and np.max(f)<len(v),'Bad triangle indices')
    value(float(np.max(np.ptp(v[:,:3],0)))>1e-6,'Mesh has no spatial extent')
    return v,f.astype('<u4'),j,w
def write_mesh(p,v,f):
    with open(p,'wb') as fd:
        np.array([len(v),np.size(f)],'<u4').tofile(fd)
        np.asarray(v,'<f4').tofile(fd)
        np.asarray(f,'<u4').tofile(fd)
def validate_rig(rig):
    bones=rig['joints']
    value(isinstance(bones,list) and 0<len(bones)<=256,'Supply 1 to 256 bones')
    names={}
    for i,b in enumerate(bones):
        name=b['name'];token(name)
        value(name not in names,'Duplicate bone '+name)
        value(b.get('parent') is None or b['parent'] in names,'Order parents before children')
        vec(b['pivot']);vec(b['tip'])
        names[name]=i
    return names
def encode_motion(clip):
    value(type(clip['frames'])==int and 1<=clip['frames']<=500000,'Invalid clip duration')
    fps=clip['fps'];value(isinstance(fps,(int,float)) and 0<fps<=240,'Invalid clip rate')
    tracks=clip['tracks'];value(isinstance(tracks,dict) and 1<=len(tracks)<=256,'Specify 1 to 256 tracks')
    lines=[f"SCLIP2 {clip['frames']} {fps} {len(tracks)}"]
    for name,keys in tracks.items():
        value(len(keys)>0,'Empty motion channel')
        lines.append(f'{token(name)} {len(keys)}')
        last=-1
        for key in keys:
            value(len(key) in (4,7) and type(key[0])==int and last<key[0]<clip['frames'],'Motion keys need increasing integer frames and XYZ angles')
            last=key[0]
            p=vec(key[1:4],100000)+vec(key[4:] or [0]*3)
            lines.append(str(last)+' '+' '.join(format(x,'.10g') for x in p))
    return '\n'.join(lines)+'\n'
def encode_rig(rig,clip,mapping):
    names=validate_rig(rig)
    value(isinstance(mapping,dict) and not set(mapping).difference(clip['tracks']),'Map contains unknown source tracks')
    targets={}
    for channel in clip['tracks']:
        dest=mapping.get(channel,channel)
        for name in dest if isinstance(dest,list) else [dest]:
            value(name in names and name not in targets,'Unknown or duplicate target bone '+str(name))
            targets[name]=channel
    value(set(targets.values())==set(clip['tracks']),'Unmapped track')
    lines=['SRIG2 '+str(len(names))]
    for b in rig['joints']:
        lo=vec(b.get('min',[-100000]*3),100000);hi=vec(b.get('max',[100000]*3),100000)
        value(all(a<=c for a,c in zip(lo,hi)),'Reversed limits')
        gain=vec(b.get('gain',[1]*3),100);travel=float(b.get('travel',1))
        value(abs(travel)<=10000,'Bad displacement scale')
        ch=token(targets[b['name']]) if b['name'] in targets else '-'
        lines.append(' '.join(map(str,[token(b['name']),names.get(b.get('parent'),-1),ch,*vec(b['pivot']),*vec(b['tip']),*lo,*hi,*gain,travel])))
    return '\n'.join(lines)+'\n'
def chain(v,count=6):
    # A bend rig for a single length of material. Its first joint is at the low end.
    value(type(count)==int and 1<=count<=64,'Chain length must be 1 to 64')
    pos=v[:,:3].astype(float)
    center=pos.mean(0)
    axis=np.linalg.eigh(np.cov((pos-center).T))[1][:,-1]
    if axis[np.argmax(abs(axis))]<0:axis=-axis
    z=(pos-center)@axis
    ends=center+np.linspace(z.min(),z.max(),count+1)[:,None]*axis
    bones=[];tracks={}
    for i in range(count):
        name=f'segment{i}'
        bones.append(dict(name=name,parent=None if i==0 else f'segment{i-1}',pivot=ends[i].tolist(),tip=ends[i+1].tolist()))
        tracks[name]=[[k,0,0,6*math.sin(2*math.pi*k/72-i*.61)] for k in range(72)]
    return dict(joints=bones),dict(frames=72,fps=24,tracks=tracks)
def bind(pos,bones):
    # Smooth distance to segments. Precise imported or painted weights take precedence.
    j=np.zeros((len(pos),4),np.int32);w=np.zeros((len(pos),4),'f')
    radius=max(float(np.max(np.ptp(pos,axis=0)))*.025,1e-6)
    for start in range(0,len(pos),16384):
        block=pos[start:start+16384]
        dist=np.empty((len(block),len(bones)),np.float32)
        for i,b in enumerate(bones):
            a=np.array(b['pivot'],'f');d=np.array(b['tip'],'f')-a
            q=block-a
            u=np.clip(np.sum(q*d,axis=1)/max(float(d@d),1e-15),0,1)
            dist[:,i]=np.sum((q-u[:,None]*d)**2,axis=1)
        cols=min(len(bones),4)
        ids=np.argsort(dist,axis=1,kind='stable')[:,:cols]
        d2=np.take_along_axis(dist,ids,axis=1).astype(float)+radius**2
        weights=(d2[:,0:1]/d2)**2
        j[start:start+len(block),:cols]=ids
        w[start:start+len(block),:cols]=weights/weights.sum(axis=1,keepdims=True)
    return j,w
def quantize(j,w,n,bones):
    j,w=np.asarray(j),np.asarray(w,dtype='d')
    value(w.shape==j.shape==(n,4) and np.issubdtype(j.dtype,np.integer),'Each vertex needs four joint and weight values')
    value(j.min()>=0 and j.max()<bones and np.isfinite(w).all() and w.min()>=0 and np.all(w.sum(1)>0),'Invalid weights or bone ID')
    x=w/w.sum(1,keepdims=True)*255
    q=np.floor(x).astype(np.int32)
    remainder=255-q.sum(1)
    order=np.argsort(q-x,axis=1,kind='stable')
    for k in range(4):
        idx=np.flatnonzero(remainder>k)
        q[idx,order[idx,k]]+=1
    value((q.sum(axis=1)==255).all(),'Quantization failure')
    return np.where(q>0,j,0).astype('u1'),q.astype('u1')
def simplify(v,f,j,w,detail):
    # Cluster the rest shape per dominant bone. Each proxy vertex is an actual
    # detail vertex and inherits its precise normalized joint weights.
    n=len(v);value(type(detail)==int and 5<=detail<=160,'Use 5 to 160 guide cells')
    pos=v[:,:3];span=np.ptp(pos,axis=0).max()
    primary=j[np.arange(n),np.argmax(w,axis=1)]
    grid=(pos-pos.min(axis=0))/(span/detail)
    cells=np.minimum(np.floor(grid).astype(np.int64),detail)
    key=((primary.astype(np.int64)*(detail+1)+cells[:,0])*(detail+1)+cells[:,1])*(detail+1)+cells[:,2]
    order=np.lexsort((np.sum((grid-cells-.5)**2,axis=1),key))
    _,start,inv=np.unique(key[order],return_index=True,return_inverse=True)
    guide=order[start]
    idx=np.empty(n,np.int32);idx[order]=inv.ravel()
    faces=idx[f]
    faces=faces[(faces[:,0]!=faces[:,1])&(faces[:,1]!=faces[:,2])&(faces[:,2]!=faces[:,0])]
    if len(faces)==0:return np.arange(n),f
    _,unique=np.unique(np.sort(faces,axis=1),axis=0,return_index=True)
    active,flat=np.unique(faces[np.sort(unique)],return_inverse=True)
    return guide[active],flat.reshape(-1,3)
def packed(folder,name,arr):
    raw=folder/(name+'.rgba')
    data=folder/(name+'.atg')
    arr.tofile(raw)
    proc=sp.run([EXE,'--pack',raw,data],capture_output=True,text=True)
    value(proc.returncode==0,proc.stderr)
    result=json.loads(proc.stdout)
    if result['format']=='atg':raw.unlink()
    else:data.unlink()
    return name+'.'+result['format'],result
def track(folder,v,frames,view):
    pos=v[:,:3].astype(float)
    center=np.asarray(view.get('target',(pos.min(0)+pos.max(0))*.5))
    size=max(float(np.ptp(pos,axis=0).max()),1e-5)
    radius=float(view.get('size',size))
    eye=np.asarray(view.get('eye',center+np.array([.32,.28,2.1])*size),dtype=float)
    fov=float(view.get('fov',35.))
    floor=float(view.get('floor',pos[:,1].min()-.002*size))
    arc=math.radians(float(view.get('arc',0)))
    value(0<radius<=1e6 and 1<fov<150 and np.isfinite(floor),'Invalid camera')
    def unit(x):
        value(np.linalg.norm(x)>1e-7,'Bad camera orientation')
        return x/np.linalg.norm(x)
    camera=np.zeros((frames,3,48),'<f4')
    for f in range(frames):
        for sample in range(3):
            time=f+(sample-1)*.25
            theta=arc*math.sin(time*math.tau/frames)
            c=math.cos(theta);s=math.sin(theta)
            origin=center+np.array([[c,0,s],[0,1,0],[-s,0,c]])@(eye-center)
            forward=unit(center-origin)
            right=unit(np.cross(forward,[0.,1.,0.]))
            up=unit(np.cross(right,forward))
            camera[f,sample,:20]=[*origin,1/math.tan(math.radians(fov*.5)),*right,radius,*up,floor,*forward,np.linalg.norm(center-origin),*center,time]
    value(np.isfinite(camera).all(),'Nonfinite camera')
    camera.tofile(folder/'camera.dat')
    room=np.zeros((4,12),'<f4');room[:,4]=1.;room[:,11]=-1
    room[:,:3]=np.array([center[0],floor,center[2]])+np.array([[-1,0,-1],[1,0,-1],[1,0,1],[-1,0,1]])*radius*200
    write_mesh(folder/'floor.bin',room,[0,2,1,0,3,2])
def scene_text(frames,entries,materials=None):
    n=frames-1
    extras='texture 2 atlas.png\nfield 32 materials.f32\n' if materials else ''
    depth_shader='stagePS' if materials and materials['alpha'] else '-'
    return f"""# Soma | Native studio scene
range 0 {n}
samples 0 {n} 16
shutter 0.42
track camera camera.dat
mesh 0 {n} model model.bin
mesh 0 {n} floor floor.bin
rig model bind.rig movement.clip {entries[0]} {entries[1]} guide.bin {entries[2]} {entries[3]} atg.hlsl
{extras}target shadow z 1536 1536
target light half 0 0
target depth z 0 0
target sum float 0 0
program vertex stageVS GPU/stageVS.cso
program vertex shadowVS GPU/shadowVS.cso
program pixel stagePS GPU/stagePS.cso
program quad quadVS GPU/quadVS.cso
program pixel addPS GPU/addPS.cso
program pixel filmPS GPU/filmPS.cso
group 0 {n} sample 0 camera
pass - shadow clear shadowVS {depth_shader} model
pass light depth clear stageVS stagePS floor model 1=shadow
pass sum - sum quad addPS 0=light
group 0 {n} fixed 0 camera
pass display - write quad filmPS 0=sum
"""
def prepare(src,output,rig=None,clip=None,mapping=None,guide_cells=24,view=None,segments=6,animation=0):
    # Stage the new scene before publishing it. Retain earlier takes.
    name=Path(output).resolve();src=Path(src).resolve()
    if name.exists():raise FileExistsError(str(name)+' exists. Choose a new scene folder.')
    name.parent.mkdir(parents=True,exist_ok=True)
    warnings=[];materials=None
    with tempfile.TemporaryDirectory(dir=name.parent) as temp:
        folder=Path(temp)/'scene';folder.mkdir()
        if src.suffix.lower()=='.glb':
            from Tools.glb import import_glb
            info=import_glb(src,Path(temp)/'import',animation=animation)
            src=Path(info['mesh']);rig=rig or info['rig'];clip=clip or info['clip']
            materials=info['materials']
            for file in ('materials.f32','atlas.png'):
                shutil.copyfile(src.parent/file,folder/file)
            warnings+=info['warnings']
        v,f,j,w=mesh(src,warnings)
        if materials is None and np.any(v[:,11]>=4.):
            # Support the standalone glb.py -> rig.py workflow too.
            table=src.parent/'materials.f32';atlas=src.parent/'atlas.png'
            value(table.is_file() and atlas.is_file(),'This mesh requires its materials.f32 and atlas.png.')
            count,extra=divmod(table.stat().st_size,19*16)
            value(extra==0 and int(v[:,11].max())-4 < count <= 4096,'Invalid material table or vertex index')
            rows=np.fromfile(table,'<f4').reshape(count,19,4)
            value(np.isfinite(rows).all(),'Invalid material data')
            materials=dict(count=count,alpha=bool(np.any(rows[:,1,2]>.5)))
            for file in (table,atlas):shutil.copyfile(file,folder/file.name)
        value(not (j is not None and rig is None),'A weighted mesh requires its original skeleton')
        if rig is None:
            rig,default=chain(v,segments)
            if clip is None:clip=default
            warnings.append('Generated principal-axis bend chain. Supply joint locations for anatomy.')
        rig=read(rig)
        names=validate_rig(rig)
        if clip is None:
            clip=dict(fps=24,frames=1,tracks={next(iter(names)):[[0,0,0,0]]})
        clip=read(clip);mapping=read(mapping) if mapping is not None else {}
        (folder/'movement.clip').write_text(encode_motion(clip))
        (folder/'bind.rig').write_text(encode_rig(rig,clip,mapping))
        save(folder/'source.rig.json',rig);save(folder/'source.clip.json',clip);save(folder/'map.json',mapping)
        binding='supplied' if j is not None else 'distance'
        if j is None:j,w=bind(v[:,:3],rig['joints'])
        j,w=quantize(j,w,len(v),len(names))
        guide,tri=simplify(v,f,j,w,guide_cells)
        guide.astype('<u4').tofile(folder/'correspondence.u32')
        write_mesh(folder/'model.bin',v,f)
        simple=v[guide].copy()
        palette=np.array([[.3,.69,.72],[.82,.58,.31],[.43,.65,.77],[.28,.58,.66],[.48,.78,.74],[.79,.66,.39],[.35,.51,.65]],dtype='f')
        primary=j[guide,np.argmax(w[guide],axis=1)]
        simple[:,8:11]=palette[primary%len(palette)]
        simple[:,11]=2
        write_mesh(folder/'guide.bin',simple,tri)
        entries=[];stats={}
        for key,arr in (('indices',j),('weights',w),('proxy_indices',j[guide]),('proxy_weights',w[guide])):
            field,report=packed(folder,key,arr)
            entries.append(field);stats[key]=report
        shutil.copy2(ROOT/'Player/Original/atg.hlsl',folder/'atg.hlsl')
        track(folder,v,clip['frames'],view or {})
        scene=folder/'main.scene';scene.write_text(scene_text(clip['frames'],entries,materials))
        proc=sp.run([sys.executable,'-B',ROOT/'Player/compile.py',scene,ROOT/'Tools/studio.hlsl'],capture_output=True,text=True)
        value(proc.returncode==0,proc.stdout+proc.stderr)
        summary=dict(bones=len(names),binding=binding,frames=clip['frames'],fps=clip['fps'],detail=[len(v),len(f)],proxy=[len(guide),len(tri)],fields=stats,warnings=warnings)
        if materials:summary['materials']=materials
        save(folder/'report.json',summary)
        folder.rename(name)
    return summary
def take(scene,name,clip=None,mapping=None,controls=None):
    # Only the new binding and clip can change. Keep the original geometry and camera.
    scene=Path(scene).resolve();p=scene.parent
    value(re.fullmatch(r'[A-Za-z0-9_-]{1,48}',name) is not None,'Invalid take name')
    data=read(p/'source.clip.json');rig=read(p/'source.rig.json')
    new=read(clip) if clip is not None else data
    value(new['frames']==data['frames'] and new['fps']==data['fps'],'Match the camera duration and rate or build a separate scene')
    labels=read(mapping) if mapping is not None else read(p/'map.json')
    names=validate_rig(rig)
    for k,c in (controls or {}).items():
        value(k in names and isinstance(c,dict) and not set(c)-{'min','max','gain','travel'},'Bad target joint or control')
        rig['joints'][names[k]].update(c)
    lines=scene.read_text().splitlines()
    files={name+'.clip':encode_motion(new),name+'.rig':encode_rig(rig,new,labels)}
    count=0
    for idx,line in enumerate(lines):
        a=line.split()
        if a[:2]==['rig','model']:
            count+=1;a[2:4]=[name+'.rig',name+'.clip'];lines[idx]=' '.join(a)
    value(count==1,'Use a prepared scene with one model')
    files[name+'.scene']='\n'.join(lines)+'\n'
    for f in files:
        if (p/f).exists():raise FileExistsError('Choose an unused take name')
    for f,contents in files.items():
        with (p/f).open('x') as dest:dest.write(contents)
    return str(p/(name+'.scene'))
if __name__=='__main__':
    ap=argparse.ArgumentParser(description='Prepare a native skeletal scene')
    ap.add_argument('src');ap.add_argument('output');ap.add_argument('--rig');ap.add_argument('--clip');ap.add_argument('--mapping')
    ap.add_argument('--guide-cells',type=int,default=24);ap.add_argument('--segments',type=int,default=6)
    ap.add_argument('--animation',type=int,default=0)
    print(json.dumps(prepare(**vars(ap.parse_args())),indent=2))

