"""Data-only project compiler. A scene can select resources but cannot supply programs."""
from pathlib import Path
import sys,json,math,subprocess,struct,hashlib,shutil,os
import numpy as np
from PIL import Image
from . import geometry,materials
ROOT=Path(__file__).resolve().parents[2]
PLAYER=ROOT/'Native/Soma.exe'
LIB=ROOT/'Player/Studio'
def digest(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def number(v,lo,hi,key):
    if type(v) not in (float,int) or not lo<=v<=hi:raise ValueError(f'{key} must be a number in [{lo},{hi}]')
    return float(v)
def vec(v,key='vector'):
    if not isinstance(v,list) or len(v)!=3:raise ValueError(key+' must have three values')
    return np.array([number(i,-1e5,1e5,key) for i in v],dtype=np.float64)
def rgb(v):return materials.resolve({'color':v})['color']
def fields(v,allowed,label):
    if not isinstance(v,dict):raise ValueError(label+' must be an object')
    bad=v.keys()-set(allowed.split())
    if bad:raise ValueError(label+' has unsupported fields '+', '.join(sorted(bad)))
    return v
def rotation(r):
    x,y,z=np.radians(vec(r,'rotation'))
    def axis(t,i):
        m=np.eye(3);a=(i+1)%3;b=(i+2)%3
        m[a,a]=m[b,b]=math.cos(t);m[a,b]=-math.sin(t);m[b,a]=math.sin(t);return m
    return axis(z,2)@axis(y,1)@axis(x,0)
def asset(folder,name):
    safe=materials.resolve({'texture':name})['texture']
    if not safe:raise ValueError('Missing project image')
    path=(folder/safe).resolve(strict=True)
    if not path.is_relative_to(folder) or not path.is_file():raise ValueError('Image must be inside project folder')
    return path
def image_file(p):
    with Image.open(p) as im:
        if im.width*im.height>32000000:raise ValueError('Image exceeds 32 million pixels')
        return im.convert('RGB')
def environment(world,root,out):
    typ=0
    if world.get('image'):
        p=asset(root,world['image'])
        if p.suffix.lower()=='.hdr':
            try:import cv2
            except ImportError as e:raise ValueError('Radiance HDR input needs opencv-python') from e
            a=cv2.imread(str(p),cv2.IMREAD_UNCHANGED)
            if a is None or a.dtype!=np.float32 or a.ndim!=3 or a.shape[2]!=3 or not np.isfinite(a).all():raise ValueError('Invalid HDR environment')
            raw=np.maximum(0,a[:,:,::-1])
            exp=np.clip(np.ceil(np.log2(np.maximum(1e-15,raw.max(2)))),-126,126)
            data=np.dstack((np.clip(raw/np.exp2(exp[:,:,None]),0,1)*255,exp+128))
            im=Image.fromarray(np.rint(data).astype(np.uint8));typ=2
        else:im=image_file(p);typ=1
    else:im=Image.new('RGB',(2,1),'white')
    im.save(out/'world.png');return typ
def writebuf(file,data):
    a=np.array(data,dtype='<f4')
    if a.ndim!=2 or a.shape[1]!=4 or not np.isfinite(a).all():raise ValueError('Invalid field '+str(file))
    a.tofile(file)
def project(src):
    def unique(items):
        d={}
        for k,v in items:
            if k in d:raise ValueError('Duplicate JSON key '+k)
            d[k]=v
        return d
    src=Path(src).resolve(strict=True)
    if src.suffix.lower()=='.obj':return {'objects':[{'shape':'mesh','file':src.name}]}
    if src.stat().st_size>16*1024*1024:raise ValueError('Scene exceeds 16 MiB')
    return fields(json.loads(src.read_text(encoding='utf-8-sig'),object_pairs_hook=unique),'objects camera materials world lights exposure frames samples bounces denoise shutter','scene')
def prepare(src,out,quality='cinema',samples=None,offset=0.):
    src=Path(src).resolve(strict=True);root=src.parent
    data=project(src);out=Path(out)
    objects=data.get('objects')
    if not isinstance(objects,list) or not 1<=len(objects)<=10000:raise ValueError('Use 1 to 10000 objects')
    named=data.get('materials',{})
    if not isinstance(named,dict):raise ValueError('materials must be a dictionary')
    for v in named.values():materials.resolve(v)
    frames=data.get('frames',1)
    if type(frames)!=int or not 1<=frames<=20000:raise ValueError('frames must be an integer 1 to 20000')
    count=samples if samples is not None else (data.get('samples',48) if quality=='cinema' else 6)
    if type(count)!=int or not 1<=count<=512:raise ValueError('samples must be an integer 1 to 512')
    bounce=data.get('bounces',3 if quality=='cinema' else 2)
    if type(bounce)!=int or not 0<=bounce<=8:raise ValueError('bounces must be an integer 0 to 8')
    groups={};total=0;records=[];attr=[];bounds=[];allbounds=[]
    shape_keys={'plane':'size','box':'size bevel','sphere':'radius','cylinder':'radius height bevel','torus':'radius tube','lathe':'profile','mesh':'file'}
    for index,obj in enumerate(objects):
        if not isinstance(obj,dict) or not isinstance(obj.get('shape'),str) or obj['shape'] not in shape_keys:raise ValueError(f'Invalid shape for object {index}')
        fields(obj,'shape material position rotation scale segments name motion '+shape_keys[obj['shape']],f'object {index}')
        try:
            value=obj.get('material','matte')
            m=materials.resolve(named.get(value,value) if isinstance(value,str) else value)
            tri=geometry.make(obj,root)
            total+=len(tri)
            if total>1000000:raise ValueError('Scene exceeds 1,000,000 triangles')
            loc=vec(obj.get('position',[0,0,0]),'position')
            scl=obj.get('scale',1)
            scale=vec(scl if isinstance(scl,list) else [scl]*3,'scale')
            if np.any(scale<.00001):raise ValueError('Scale must be positive')
            rot=rotation(obj.get('rotation',[0,0,0]))
            inv=rot.T/scale[:,None]
            v=tri.reshape(-1,8)
            buf=np.empty((len(v),12),np.float32)
            buf[:,:3]=(v[:,:3]*scale)@rot.T+loc
            normal=v[:,3:6]@inv
            buf[:,3:6]=normal/np.maximum(1.e-14,np.linalg.norm(normal,axis=1)[:,None])
            buf[:,6:8]=v[:,6:8];buf[:,8:11]=m['color'];buf[:,11]=index
            if not np.isfinite(buf).all():raise ValueError('Invalid world coordinates')
            pair=[buf[:,:3].min(0),buf[:,:3].max(0)]
            motion=fields(obj.get('motion',{}),'axis pivot degrees translate','motion')
            if motion and frames<2:raise ValueError('Motion needs at least two frames')
            axis=vec(motion.get('axis',[0,1,0]),'axis')
            if np.linalg.norm(axis)<1.e-8:raise ValueError('Motion axis must have positive length')
            axis/=np.linalg.norm(axis)
            angle=math.radians(number(motion.get('degrees',0),-7200,7200,'degrees'))
            pivot=vec(motion.get('pivot',loc.tolist())) if angle else np.zeros(3)
            delta=vec(motion.get('translate',[0,0,0]))
            if not angle:axis=np.array([0.,1.,0.])
            active=bool(angle or np.any(delta))
            key=(*axis,angle,*pivot,float(active),*delta,0.)
            groups.setdefault(key,[]).append(buf)
            if len(groups)>16:raise ValueError('At most 16 distinct rigid motions including static geometry')
            if active:
                if angle:
                    # A sphere round the pivot encloses every orientation.
                    reach=float(np.linalg.norm(buf[:,:3]-pivot,axis=1).max())
                    pair=[pivot-reach,pivot+reach]
                pair+= [p+delta for p in pair]
            allbounds.extend(pair)
            if obj['shape']!='plane':bounds.extend(pair)
            records.append(m)
            attr.extend([[*m['color'],m['metallic']],[m['roughness'],m['ior'],m['transmission'],m['coat']],
                [*m['emission'],m['pattern']],[m['scale'],m['variation'],-1,1],*np.column_stack([inv,-inv@loc]).tolist(),[0]*4])
        except (KeyError,ValueError,TypeError,IndexError) as e:raise ValueError(f'Object {index}: {e}') from e
    lo,hi=np.min(bounds or allbounds,axis=0).astype(float),np.max(bounds or allbounds,axis=0).astype(float)
    center=(hi+lo)/2;radius=float(np.linalg.norm(hi-lo))*.5
    if not .0001<radius<1e6:raise ValueError('Invalid scene size')
    camera=fields(data.get('camera',{}),'eye target fov aperture focus orbit end_eye end_target end_fov','camera')
    target=vec(camera.get('target',center.tolist()),'target')
    fov=number(camera.get('fov',36),2,155,'fov');slope=math.tan(math.radians(fov)*.5)
    direction=np.array([.38,.29,.88]);direction/=np.linalg.norm(direction)
    eye=vec(camera.get('eye',(target+direction*radius*1.12/math.sin(math.radians(fov)*.5)).tolist()),'eye')
    eye2=vec(camera.get('end_eye',eye.tolist()));target2=vec(camera.get('end_target',target.tolist()))
    shift=(eye2-target2)-(eye-target)
    t=np.clip(-np.dot(shift,eye-target)/max(1e-16,np.dot(shift,shift)),0,1)
    if np.linalg.norm(eye-target+t*shift)<1e-5:raise ValueError('Camera crosses its target')
    aperture=number(camera.get('aperture',0),0,1e4,'aperture')
    focus=number(camera.get('focus',0),0,1e6,'focus')
    orbit=math.radians(number(camera.get('orbit',0),-7200,7200,'orbit'))
    fov2=math.tan(math.radians(number(camera.get('end_fov',fov),2,155,'end_fov'))*.5)
    shutter=number(data.get('shutter',.42),0,1,'shutter')
    world=fields(data.get('world',{}),'top bottom strength image rotation','world')
    sky=rgb(world.get('top','#d3e0f5'));ground=rgb(world.get('bottom','#6c6972'))
    strength=number(world.get('strength',.48),0,500,'strength')
    exposure=number(data.get('exposure',0),-16,16,'exposure')+offset
    denoise=number(data.get('denoise',.85),0,3,'denoise')
    angle=number(world.get('rotation',0),-3600,3600,'rotation')/360.
    lights=data.get('lights')
    if lights is None:
        # Keep the photographic rig relative to the subject, even when the
        # camera lies far from the original positive Z starting direction.
        back=(eye-target)/np.linalg.norm(eye-target)
        right=np.cross([0,1,0] if abs(back[1])<.999 else [0,0,1],back)
        right/=np.linalg.norm(right)
        basis=np.column_stack([right,np.cross(back,right),back])
        lights=[dict(position=(center+radius*(basis@np.array(d))).tolist(),color=c,
                     power=p*radius**2,size=[w*radius,h*radius],target=center.tolist())
                for d,c,p,w,h in [([-2,2.15,2.2],'#fff3e5',24,2.3,1.6),
                                  ([1.8,1.4,-1.75],'#cfdaff',22,1.65,.65),
                                  ([2.2,.25,1.85],'#dbe8ff',7,.75,2.15)]]
    if not isinstance(lights,list) or len(lights)>8:raise ValueError('lights must be an array of at most eight items')
    lamps=[]
    for light in lights:
        fields(light,'position color power radius size target up','light')
        c=np.array(rgb(light.get('color','#ffffff')))*number(light.get('power',10),0,1e15,'light power')
        point=vec(light.get('position'),'light position')
        u=v=np.zeros(3)
        area=0.
        if 'size' in light:
            if 'radius' in light:raise ValueError('Set size for a rectangle or radius for a sphere')
            dims=light['size']
            if not isinstance(dims,list) or len(dims)!=2:raise ValueError('size expects two sides for a panel light')
            w,h=[number(x,.0001,1e6,'light size') for x in dims]
            normal=vec(light.get('target',target.tolist()))-point
            if np.linalg.norm(normal)<1.e-6:raise ValueError('Light position must differ from its target')
            normal/=np.linalg.norm(normal)
            up=vec(light.get('up',[0,1,0] if abs(normal[1])<.999 else [0,0,1]))
            u=np.cross(up,normal)
            if np.linalg.norm(u)<1.e-8:raise ValueError('Light up must be transverse to light direction')
            u/=np.linalg.norm(u)
            v=np.cross(normal,u)*(.5*h)
            u*=.5*w;area=w*h
        elif 'target' in light or 'up' in light:raise ValueError('Use a rectangular light for target and up')
        lamps.extend([[*point,number(light.get('radius',.5),0,1e6,'radius')],[*c,area],[*u,0],[*v,0]])
    out.mkdir(parents=True,exist_ok=True)
    from .mapsets import pack
    mapping=pack(records,root,out)
    if len(mapping)!=len(records):raise ValueError('Incomplete surface map table')
    for i,row in enumerate(mapping):
        attr[i*8+3][2:]=row[:2]
        attr[i*8+7]=row
    images={m[k] for m in records for k in ('texture','normal_map','roughness_map','metallic_map','ao_map') if m.get(k)}
    img=environment(world,root,out)
    writebuf(out/'light.f32',lamps or [[0]*4])
    writebuf(out/'material.f32',attr)
    view=[[*eye,slope],[*target,aperture],[*sky,strength],[*ground,exposure],[len(lights),bounce,max(radius*.000012,.0000001),denoise],
          [orbit,frames,focus,img],[*eye2,fov2],[*target2,aperture],[shutter,angle,len(groups),int(any(m['transmission']>0 for m in records))]]
    writebuf(out/'view.f32',view)
    writebuf(out/'motion.f32',np.array(list(groups)).reshape(-1,4))
    ranges=[];cursor=0
    with (out/'world.bin').open('wb') as mesh:
        mesh.write(struct.pack('<II',total*3,total*3))
        for group in groups.values():
            length=sum(len(b)//3 for b in group)
            ranges.append(f'raymesh world {cursor} {length} attributes')
            cursor+=length
            for b in group:b.tofile(mesh)
        np.arange(total*3,dtype='<u4').tofile(mesh)
    trees='\n'.join(ranges)
    last=frames-1
    manifest=f"""# soma_cgi 1
# Generated by Soma Studio 23. Edit the input data and rebuild.
range 0 {last}
samples 0 {last} {count}
track take -
sampling indexed
lens stratified
mesh 0 {last} world world.bin
{trees}
texture_srgb 0 atlas.png
texture 4 normal.png
texture 5 orm.png
{'texture' if img==2 else 'texture_srgb'} 1 world.png
field 32 material.f32
field 33 light.f32
field 34 view.f32
field 35 motion.f32
program quad studioVS GPU/studioVS.cso
program pixel studioPS GPU/studioPS.cso
program pixel developPS GPU/developPS.cso
target radiance float 0 0
target guide half 0 0
group 0 {last} sample 0 take
pass radiance+guide - sum quad studioPS
group 0 {last} fixed 0 take
pass display - clear quad developPS 2=radiance 3=guide
"""
    (out/'main.scene').write_text(manifest,encoding='ascii')
    return dict(version=23,rigid_groups=len(groups),objects=len(objects),triangles=total,frames=frames,lights=len(lights),textures=len(images),
                auto_camera='eye' not in camera,auto_lights='lights' not in data,samples=count,bounces=bounce,exposure=exposure,
                camera_eye=eye.tolist(),target=target.tolist(),source_hash=digest(src),quality=quality)


def expected(out):
    return [out/'main.scene',out/'main.hlsl',out/'Rays.hlsl',out/'Surface.hlsl',out/'atlas.png',out/'normal.png',out/'orm.png',out/'world.png',
            out/'light.f32',out/'material.f32',out/'motion.f32',out/'view.f32',out/'world.bin']+[out/'GPU'/(n+'.cso') for n in ('studioVS','studioPS','developPS')]
def check(out):
    from Agent.evidence import resources
    out=Path(out).resolve(strict=True)
    record=json.loads((out/'studio.json').read_text())
    wanted={p.relative_to(out).as_posix():digest(p) for p in expected(out)}
    if wanted!=record['files'] or digest(PLAYER)!=record['native']:
        raise ValueError('Build mismatch. Rebuild the project from its source.')
    shaders={p.stem:resources(p) for p in expected(out) if p.suffix=='.cso'}
    if shaders['studioPS']!={0:'Atlas',1:'Environment',4:'NormalAtlas',5:'OrmAtlas',32:'SurfaceData',33:'Lamps',34:'View',35:'Motion',96:'SomaNodes',97:'SomaTriangles',98:'SomaRoots',99:'SomaCorners',101:'SomaAttributes'} or shaders['developPS']!={2:'Sum',3:'Guide',34:'View'}:
        raise ValueError('Missing core Studio shader bindings')
    return dict(ok=True,checked=len(wanted)+1,shaders={p:record['files']['GPU/'+p+'.cso'] for p in shaders},**record['scene'])
def build(src,out,quality='cinema',samples=None,offset=0):
    out=Path(out).absolute()
    if out.exists():raise FileExistsError('Use a new build folder')
    info=prepare(src,out,quality,samples,offset)
    for name in ('Studio.hlsl','Rays.hlsl','Surface.hlsl'):
        shutil.copyfile(LIB/name,out/('main.hlsl' if name=='Studio.hlsl' else name))
    # Distribute the compiled standard programs as a unit with their exact sources.
    cache=LIB/'Compiled'
    names=['studioVS.cso','studioPS.cso','developPS.cso']
    files=[LIB/name for name in ('Studio.hlsl','Rays.hlsl','Surface.hlsl')]+[cache/name for name in names]
    stamp=cache/'sources.json'
    if stamp.is_file() and all(p.is_file() for p in files) and json.loads(stamp.read_text())=={p.name:digest(p) for p in files}:
        (out/'GPU').mkdir()
        for name in names:shutil.copyfile(cache/name,out/'GPU'/name)
    else:
        result=subprocess.run([sys.executable,'-B',ROOT/'Player/compile.py',out/'main.scene',out/'main.hlsl'],text=True,capture_output=True)
        if result.returncode:raise ValueError(result.stderr[-1500:])
    write_record(out,info)
    return check(out)
def write_record(out,info):
    files={p.relative_to(out).as_posix():digest(p) for p in expected(out)}
    (out/'studio.json').write_text(json.dumps({'scene':info,'files':files,'native':digest(PLAYER)},indent=2))
def set_exposure(out,ev):
    out=Path(out)
    info=json.loads((out/'studio.json').read_text())['scene']
    data=np.fromfile(out/'view.f32',dtype='<f4').reshape(-1,4)
    data[3,3]=ev
    data.tofile(out/'view.f32')
    info['exposure']=ev
    write_record(out,info)
    return check(out)

