"""Versioned local Soma inputs. A public scene name never represents a filesystem path."""
from pathlib import Path
from dataclasses import dataclass
import json, hashlib, os, re, shutil, tempfile, struct, math
import numpy as np
import soma as s
from Agent.watch import Watch

ROOT=s.ROOT
MEASURE=ROOT/'Native/SomaAgent.exe'
EXTRA=('source.clip.json','source.rig.json','map.json')
class Problem(Exception):
    def __init__(self,code,message,hint,**data):
        super().__init__(message)
        self.detail=dict(code=code,message=str(message),hint=hint,**data)

def canon(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')
def key(obj):
    return hashlib.sha256(canon(obj)).hexdigest()
def sha(p):
    with Path(p).open('rb') as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
        return h.hexdigest()
def atomic_bytes(path,payload):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.part-',delete=False) as f:
        tmp=Path(f.name)
        try:f.write(payload)
        except BaseException:
            f.close();tmp.unlink(missing_ok=True);raise
    try:os.replace(tmp,path)
    except BaseException:tmp.unlink(missing_ok=True);raise
def save(path,data):
    atomic_bytes(path,(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf8'))
def read(path):
    return Path(path).read_text(encoding='utf-8-sig')
def doc(p):
    return json.loads(read(p))
def beneath(folder,p):
    path=p.resolve()
    if not path.is_relative_to(folder.resolve()):raise ValueError('An asset must stay inside its scene folder.')
    return path
def stamp(p):
    st=p.stat()
    return st.st_ino,st.st_size,st.st_ctime_ns,st.st_mtime_ns

@dataclass
class Snapshot:
    name:str
    folder:Path
    revision:str
    meta:dict
    files:dict
    rigs:list
    meshes:list
    lineage:dict
    @property
    def path(self):return self.folder/'main.scene'

def deps(folder):
    refs={'main.scene'};rigs=[];meshes=[]
    for raw in read(folder/'main.scene').splitlines():
        a=raw.split()
        if not a or a[0].startswith('#'):continue
        if a[0]=='mesh':meshes.append((a[3],a[4]))
        if a[0]=='rig':rigs.append(a)
        if a[0] in ('mesh','proxy','track','program','texture','field','expression'):refs.add(a[-1])
        elif a[0] in ('rig','atg'):refs.update(a[2:])
        elif a[0]=='weights':refs.update(a[3:])
    if rigs:refs.update(EXTRA)
    refs.discard('-')
    for file in refs:
        if any(x in file for x in ('\\',':','..')) or file.startswith('/'):raise ValueError('Use local forward-slash asset names.')
        p=beneath(folder,folder/file)
        if not p.is_file() or p.stat().st_size==0:
            raise Problem('missing_asset','A scene input is missing or empty.','Restore the named file before rendering.',file=file)
    return sorted(refs),rigs,meshes

def pose_edit(folder,rigs,joints):
    """Change the private rig and clip. Offsets are in degrees, before gain and limits."""
    from Tools import rig
    if len(rigs)!=1:raise ValueError('Joint edits require one rig.')
    data=doc(folder/'source.rig.json');clip=doc(folder/'source.clip.json');mapping=doc(folder/'map.json')
    names=rig.validate_rig(data)
    targets={}
    for channel in clip['tracks']:
        links=mapping.get(channel,channel)
        for j in links if isinstance(links,list) else [links]:targets[j]=channel
    for j,controls in joints.items():
        if j not in names:raise ValueError('Unknown joint '+j+'. Use inspect for the joint list.')
        b=data['joints'][names[j]]
        for k in ('gain','min','max','travel'):
            if k in controls:b[k]=controls[k]
        if 'offsets' not in controls:continue
        # Make inherited or shared tracks independent without changing other joints.
        src=targets.get(j)
        raw=clip['tracks'][src] if src else [[0,0,0,0]]
        if src is None or list(targets.values()).count(src)>1:
            if src:mapping[src]=[x for x,v in targets.items() if v==src and x!=j]
            src='offset_'+str(names[j])
            while src in clip['tracks']:src+='_'
            mapping[src]=j;targets[j]=src
        offsets=controls['offsets']
        frames=[v['frame'] for v in offsets]
        if frames!=sorted(set(frames)) or frames[-1]>=clip['frames']:
            raise ValueError('Joint offset frames must increase and stay inside the clip.')
        orig=np.asarray([r+([0,0,0] if len(r)==4 else []) for r in raw],dtype=float)
        knots=np.array(sorted(set(frames)|{r[0] for r in raw}),dtype=int)
        main=np.array([np.interp(knots,orig[:,0],col) for col in orig[:,1:].T]).T
        main[:,:3]+=np.array([np.interp(knots,frames,col) for col in np.array([v['xyz'] for v in offsets]).T]).T
        clip['tracks'][src]=[[int(f),*v.tolist()] for f,v in zip(knots,main)]
    if sum(map(len,clip['tracks'].values()))>2000000:raise ValueError('Too many motion keys.')
    bind=rig.encode_rig(data,clip,mapping);motion=rig.encode_motion(clip)
    (folder/rigs[0][2]).write_text(bind);(folder/rigs[0][3]).write_text(motion)
    save(folder/'source.rig.json',data);save(folder/'source.clip.json',clip);save(folder/'map.json',mapping)

class Library:
    def __init__(self,out,inbox):
        self.out=Path(out).resolve();self.inbox=Path(inbox).resolve()
        self.takes=self.out/'Takes';self.takes.mkdir(parents=True,exist_ok=True)
        self.digests={};self.memo={}
    def digest(self,path):
        path=Path(path);st=stamp(path)
        if path not in self.digests or self.digests[path][0]!=st:
            value=sha(path)
            if stamp(path)!=st:raise BlockingIOError('A scene file changed during inspection.')
            self.digests[path]=(st,value)
        return self.digests[path][1]
    def version(self,paths):
        return key([(str(p.relative_to(ROOT)),self.digest(p)) for p in sorted(paths)])
    def names(self):
        return sorted(p.name for p in self.takes.iterdir() if re.fullmatch(r'(?:take|asset)_[a-f0-9]{24}',p.name) and (p/'agent.json').is_file())
    def clear(self):
        for watch,_ in self.memo.values():watch.close()
        self.memo.clear();self.digests.clear()
    def get(self,name,expected=None):
        prev=self.memo.get(name)
        if prev and prev[0].unchanged():
            obj=prev[1]
            if expected and obj.revision!=expected:
                raise Problem('revision_conflict','Scene has changed since inspection.','Inspect the current revision, then repeat with that revision.',current=obj.revision)
            return obj
        if prev:self.memo.pop(name)[0].close()
        if name in s.SCENES:
            folder=beneath(ROOT/'Scenes',s.SCENES[name].parent);info={}
        elif re.fullmatch(r'(?:take|asset)_[a-f0-9]{24}',name) and (self.takes/name/'agent.json').is_file():
            folder=beneath(self.takes,self.takes/name);info=doc(folder/'agent.json')
        else:
            raise Problem('unknown_scene','Unknown scene '+name+'.','Use list, or supply the scene ID returned by edit or import.')
        if not (folder/'main.scene').is_file():raise FileNotFoundError(folder/'main.scene')
        watch=Watch(folder)
        try:
            files,rigs,meshes=deps(folder)
            marks={x:stamp(folder/x) for x in files}
            content={x:sha(folder/x) for x in files}
            revision=key(content)
            meta=s.inspect(folder/'main.scene')
            for k,f in meshes:
                with (folder/f).open('rb') as fd:
                    header=fd.read(8)
                    if len(header)!=8:raise ValueError('Missing mesh header for '+k)
                    count,indices=struct.unpack('<II',header)
                    if not count or not indices or indices%3 or (folder/f).stat().st_size!=8+count*48+indices*4:
                        raise ValueError('Invalid vertex or triangle count for '+k)
            if any(stamp(folder/x)!=v for x,v in marks.items()):raise BlockingIOError('Scene changed during indexing.')
            obj=Snapshot(name,folder,revision,meta,content,rigs,meshes,info)
            if info and info.get('revision')!=obj.revision:
                raise Problem('damaged_take','Stored take differs from its record.','Restore the take from a clean copy or replay the edit in a new workspace.')
            if watch.handle and not watch.unchanged():raise BlockingIOError('Scene changed during indexing.')
            if len(self.memo)>=16:self.memo.pop(next(iter(self.memo)))[0].close()
            self.memo[name]=(watch,obj)
        except BaseException:
            watch.close();raise
        if expected and obj.revision!=expected:
            raise Problem('revision_conflict','Scene has changed since inspection.','Inspect the current revision, then repeat with that revision.',current=obj.revision)
        return obj
    def publish(self,src,label,provenance):
        files,_,_=deps(src)
        provenance['revision']=key({x:sha(src/x) for x in files})
        save(src/'agent.json',provenance)
        try:src.rename(self.takes/label);cached=False
        except OSError:
            if not (self.takes/label/'agent.json').is_file():raise
            cached=True
        obj=self.get(label,provenance['revision'])
        return obj,cached
    def edit(self,base,look,joints,transport=None,expression=None,medium=None):
        from Agent import direct, expression as facial
        transport=transport or {}
        track=facial.plan(base,expression) if expression is not None else None
        if not look and not joints and not transport and not track and not medium:
            raise ValueError('Specify a camera, transport, medium, expression or joint change.')
        if medium:
            from Agent import spec
            from Player.Materials import Medium
            if not base.meta.get('medium'):raise ValueError('This scene has no medium settings.')
            spec.check(spec.build()['edit']['inputSchema']['properties']['medium'],medium,'medium')
        if transport and not base.meta.get('transport'):
            raise ValueError('This scene has no light transport controls. Check inspect before editing.')
        if transport:
            from Agent import spec
            spec.check(spec.build()['edit']['inputSchema']['properties']['transport'],transport,'transport')
        if look:direct.validate(base.folder,look)
        code=[ROOT/'Agent/store.py',ROOT/'Tools/rig.py',ROOT/'Agent/direct.py',*(ROOT/'Agent/look').rglob('*.cso')]
        code.extend((ROOT/'Agent/look').rglob('*.json'))
        code.extend((ROOT/'Agent/look').rglob('*.py'))
        if medium:code.append(ROOT/'Player/Materials/Medium.py')
        if track:
            code.extend([ROOT/'Agent/expression.py',ROOT/'Player/Character/Expression.py'])
        token={'parent':base.name,'base':base.revision,'look':look,'joints':joints,'transport':transport,'editor':self.version(code)}
        if track:token['expression']=expression
        if medium:token['medium']=medium
        label='take_'+key(token)[:24]
        if (self.takes/label/'agent.json').is_file():return self.get(label),True
        with tempfile.TemporaryDirectory(dir=self.takes,prefix='make_') as temp:
            sub=Path(temp)/'scene';sub.mkdir()
            for file in base.files:
                dst=sub/file;dst.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(base.folder/file,dst)
            if joints:pose_edit(sub,base.rigs,joints)
            if look:token['changes']=direct.apply(sub,look)
            if transport:
                current={**base.meta['transport'],**transport}
                order=('scatter','contact','bounce','optics')
                line='transport '+' '.join(format(float(current[k]),'.15g') for k in order)
                text,num=re.subn(r'(?m)^[ \t]*transport[ \t]+[^\n]*$',line,read(sub/'main.scene'))
                if num!=1:raise ValueError('Expected one transport declaration.')
                atomic_bytes(sub/'main.scene',text.encode('utf8'))
                token.setdefault('changes',{})['transport']=current
            if medium:
                current={**base.meta['medium'],**medium}
                line=Medium.declaration(current)
                text,num=re.subn(r'(?m)^[ \t]*medium[ \t]+[^\n]*$',line,read(sub/'main.scene'))
                if num!=1:raise ValueError('Expected one medium declaration.')
                atomic_bytes(sub/'main.scene',text.encode('utf8'))
                token.setdefault('changes',{})['medium']=current
            if track:
                filename,data,details=track
                atomic_bytes(beneath(sub,sub/filename),data)
                token.setdefault('changes',{})['expression']=details
            s.inspect(sub/'main.scene')
            self.get(base.name,base.revision)
            return self.publish(sub,label,token)
    def ingest(self,filename,animation):
        if not re.fullmatch(r'[A-Za-z0-9][ A-Za-z0-9_.()-]{0,96}\.(?:glb|obj)',filename,re.I):
            raise ValueError('Use the name of a GLB or OBJ in the local Inbox.')
        src=beneath(self.inbox,self.inbox/filename)
        if not src.is_file():raise FileNotFoundError(src)
        if src.stat().st_size>512*1024**2:raise ValueError('The input exceeds 512 MiB.')
        if src.suffix.lower()!='.glb' and animation:raise ValueError('Only GLB files can contain animation tracks.')
        from Tools import rig
        code=[s.NATIVE,ROOT/'Player/compile.py',ROOT/'Player/Original/atg.hlsl',*(ROOT/'Tools').glob('*.py'),*(ROOT/'Tools').glob('*.hlsl')]
        token={'input':filename,'sha256':sha(src),'animation':animation,'importer':self.version(code)}
        label='asset_'+key(token)[:24]
        if (self.takes/label/'agent.json').is_file():return self.get(label),True
        with tempfile.TemporaryDirectory(dir=self.takes,prefix='load_') as temp:
            sub=Path(temp)/'scene'
            token['import']=rig.prepare(src=src,output=sub,animation=animation)
            if sha(src)!=token['sha256']:raise BlockingIOError('Input changed during import.')
            return self.publish(sub,label,token)

