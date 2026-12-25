"""Soma's local shot controls. JSON lines in and out, raw frames stay on disk or in RAM."""
from pathlib import Path
import subprocess as sp, argparse, hashlib, json, re, time, os, sys, tempfile, math, shutil
from contextlib import closing
from urllib.parse import unquote
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parent
NATIVE=ROOT/'Native/Soma.exe'
SCENES={p.parent.name:p for p in sorted((ROOT/'Scenes').glob('*/main.scene'))}

def device_mode():
    mode=os.environ.get('SOMA_DEVICE','hardware').lower()
    if mode not in ('hardware','warp'):
        raise ValueError('Set SOMA_DEVICE to hardware or warp.')
    return mode

def video_program(name):
    # Resolve a program from an explicit, absolute search directory.
    for item in os.environ.get('PATH','').split(os.pathsep):
        folder=Path(item.strip('"'))
        if folder.is_absolute() and (folder/(name+'.exe')).is_file():
            return str(folder/(name+'.exe'))
    raise FileNotFoundError('MP4 export needs '+name+'.exe on PATH. PNG and comparisons still work.')

def video_tools():
    tools={name:video_program(name) for name in ('ffmpeg','ffprobe')}
    probe=sp.run([tools['ffprobe'],'-version'],capture_output=True,timeout=15)
    if probe.returncode or b'ffprobe version' not in probe.stdout:
        raise RuntimeError('Cannot start ffprobe. Check the FFmpeg installation on PATH.')
    check=sp.run([tools['ffmpeg'],'-hide_banner','-encoders'],capture_output=True,timeout=15)
    if check.returncode or b'libx264' not in check.stdout.split():
        raise RuntimeError('MP4 export needs an FFmpeg build with the libx264 encoder.')
    return tools

def resolve(name):
    if name in SCENES:return SCENES[name]
    p=Path(name).resolve()
    if p.suffix.lower()!='.scene' or not p.is_file():raise ValueError('Supply a scene path or use a listed example.')
    return p

def integer(v,low,high):
    if type(v)!=int or not low<=v<=high:raise ValueError(f'Expected integer from {low} to {high}, got {v!r}')
    return v

def inspect(scene,content=False):
    scene=resolve(scene)
    result={'name':scene.parent.name,'geometry':0,'atg':False,'sample_table':[]}
    expression_binding=None
    deps=[scene]; tracks={};result['rigs']=[];result['proxy']=False
    for line in scene.read_text(encoding='utf8').splitlines():
        a=line.split()
        if not a or a[0].startswith('#'):continue
        key=a[0]
        if key=='range':
            if expression_binding is not None:raise ValueError('Declare range before expression.')
            result.update(first=int(a[1]),last=int(a[2]))
        if key=='samples':result['sample_table'].append(list(map(int,a[1:])))
        if key=='rig':
            if len(a)!=10:raise ValueError('Malformed rig binding')
            deps.extend(scene.parent/file for file in a[2:])
            header=(scene.parent/a[2]).read_text().splitlines()
            with (scene.parent/a[3]).open() as stream:rate=float(stream.readline().split()[2])
            result['rigs'].append({'mesh':a[1],'bones':int(header[0].split()[1]),'clip':a[3],'fps':rate,'joints':[unquote(row.split()[0]) for row in header[1:] if row.strip()]})
            result['proxy']=True
            result['atg']|=any(f.endswith('.atg') for f in a[4:9])
        if key=='proxy':
            result['proxy']=True;deps.append(scene.parent/a[-1])
        if key=='lens':result['lens_sequence']=a[1]
        if key=='medium':
            from Player.Materials import Medium
            if 'medium' in result:raise ValueError('Duplicate medium.')
            result['medium']=Medium.read(a[1:])
        if key=='volume':
            grids=result.setdefault('volumes',{})
            if len(a)!=4 or a[1] in grids:raise ValueError('Expected a unique volume, pixel pitch and plane count.')
            grids[a[1]]=dict(pitch_px=integer(int(a[2]),2,128),planes=integer(int(a[3]),4,256))
        if key=='expression':
            if expression_binding or 'first' not in result:
                raise ValueError('Declare one expression binding after the frame range.')
            expression_binding=a
        if key=='transport':
            params=list(map(float,a[1:]))
            if len(params)!=4 or not all(0<=x<=2 for x in params):
                raise ValueError('Expected four light transport gains between zero and two.')
            result['transport']=dict(zip(['scatter','contact','bounce','optics'],params))
        if key=='mesh':result['geometry']+=1
        if key=='track':tracks[a[1]]=a[-1]
        if key in ('atg','weights'):result['atg']=True
        if key in ('mesh','texture','program','track','atg','weights','field'):
            for file in (a[3:] if key=='weights' else a[2:] if key=='atg' else a[-1:]):
                if file!='-':deps.append(scene.parent/file)
    if expression_binding:
        from Agent.expression import describe
        profile=describe(scene,result['first'],result['last'],expression_binding)
        path=scene.parent/profile['file']
        if path in deps:raise ValueError('Use a separate file for the expression track.')
        result['expression']=profile
        deps.append(path)
    signature=hashlib.sha256()
    for dep in deps:
        stat=dep.stat()
        if content:
            signature.update(str((dep.name,stat.st_size)).encode())
            with dep.open('rb') as f:
                for block in iter(lambda:f.read(1024*1024),b''):signature.update(block)
        else:signature.update(str((dep.name,stat.st_size,stat.st_mtime_ns)).encode())
    for file in tracks.values():
        if file!='-' and (scene.parent/file).stat().st_size!=576*(result['last']-result['first']+1):
            raise ValueError('Unexpected track length for '+file)
    result.update(tracks=list(tracks),revision=signature.hexdigest() if content else signature.hexdigest()[:18])
    return result

def dimensions(w,h=None):
    integer(w,320,8192)
    if h is None:
        if w%16:raise ValueError('Supply the height or choose a width divisible by 16')
        h=w*9//16
    return w,integer(h,180,8192)

def save_doc(path,obj):
    path=Path(path)
    path.parent.mkdir(exist_ok=True,parents=True)
    temp=path.with_suffix('.writing')
    temp.write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n',encoding='utf8')
    temp.replace(path)

def unique(path):
    if path.exists(): raise FileExistsError(str(path)+' already exists. Choose a new name.')
    path.parent.mkdir(exist_ok=True,parents=True)
    return path

class Live:
    """A resident native scene. Repeated frame requests share assets but no image history."""
    def __init__(self,scene,w=1280,h=None,info=None,proxy=False):
        self.scene=resolve(scene);self.w,self.h=dimensions(w,h)
        self.meta=info or inspect(self.scene)
        self.log=tempfile.TemporaryFile()
        cmd=[NATIVE,self.scene,'--live',f'{self.w}x{self.h}','0',str(self.meta['first']),str(self.meta['last'])]
        if proxy:cmd.append("--proxy")
        self.p=sp.Popen(cmd,stdout=sp.PIPE,stdin=sp.PIPE,stderr=self.log)
    def message(self):
        self.log.seek(0)
        return self.log.read().decode(errors='replace').strip()
    def frame(self,frame,samples=0):
        integer(frame,self.meta['first'],self.meta['last']);integer(samples,0,512)
        buf=np.empty((self.h,self.w,4),np.uint8)
        try:
            self.p.stdin.write(f'{frame} {samples}\n'.encode());self.p.stdin.flush()
            if self.p.stdout.readinto(buf)==buf.nbytes:return buf
        except (BrokenPipeError,OSError):pass
        self.p.wait(timeout=20)
        raise RuntimeError('Native preview failed. '+self.message()[-800:])
    def close(self):
        if self.log.closed:return
        try:
            try:self.p.stdin.close()
            except BrokenPipeError:pass
            if self.p.poll() is None:
                try:self.p.wait(timeout=10)
                except sp.TimeoutExpired:self.p.kill();self.p.wait()
            self.p.stdout.close()
        finally:self.log.close()

def save_frame(buf,path):
    if not cv2.imwrite(str(path),cv2.cvtColor(buf,cv2.COLOR_RGBA2BGR)):raise OSError(str(path))

def compare(a,b):
    # RGB code values at native resolution. All images have the same opaque alpha.
    diff=cv2.absdiff(a,b)
    sums=np.zeros(256,np.float64)
    for ch in range(3):sums+=cv2.calcHist([diff],[ch],None,[256],[0,256]).ravel()
    count=sums.sum()
    vals=np.arange(256)
    return {'mae':round(float(sums@vals/count),5),
            'rmse':round(float(np.sqrt(sums@(vals**2)/count)),5),
            'p99':int(np.searchsorted(sums.cumsum(),count*.99))}
LIMITS={'mae':.95,'rmse':2.,'p99':8}
def passes(metrics,limits=LIMITS):
    return all(metrics[k]<=limits[k] for k in LIMITS)
def tune(scene,w,h,first,last,reference=48,levels=(4,8,12,16,24,32),limits=LIMITS,proxy=False):
    dims=dimensions(w,h)
    integer(reference,2,512)
    levels=[integer(x,1,512) for x in levels]
    cmd=[NATIVE,resolve(scene),'--tune',f'{dims[0]}x{dims[1]}',str(reference),str(first),str(last),*map(str,levels or [reference]),'--limits',*[str(limits[k]) for k in LIMITS]]
    if proxy:cmd.append('--proxy')
    r=sp.run(cmd,capture_output=True,text=True)
    if r.returncode:raise RuntimeError(r.stderr[-600:])
    result=json.loads(r.stdout)
    result.update(scene=str(scene),proxy=proxy)
    return result

def info_video(path):
    reply=sp.check_output([video_program('ffprobe'),'-v','error','-show_entries','stream=codec_type,codec_name,avg_frame_rate,nb_frames,duration,width,height,color_space','-of','json',str(path)])
    return json.loads(reply)['streams'][0]

def render(scene,first,last,w,h,n,out,log,exe=NATIVE,fps=24,crf=14,proxy=False):
    """Display-referred Rec.709. The player supplies RGBA8 frames."""
    meta=inspect(scene)
    integer(n,0,512);integer(first,meta['first'],meta['last']);integer(last,first,meta['last'])
    dimensions(w,h);integer(fps,1,120);integer(crf,0,40)
    if w%2 or h%2:raise ValueError('H.264 4:2:0 needs even image dimensions')
    out=unique(Path(out))
    tmp=unique(out.with_name(out.stem+'.partial.mp4'))
    size=f'{w}x{h}'
    args=[exe,resolve(scene),'--film',size,str(n),str(first),str(last)]
    if proxy:args.append('--proxy')
    ff=[video_program('ffmpeg'),'-nostdin','-v','error','-xerror','-f','rawvideo','-pix_fmt','rgba',
        '-video_size',f'{w}x{h}','-framerate',str(fps),'-i','-','-an','-vf',
        'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p','-c:v','libx264','-preset','veryfast',
        '-threads','12','-crf',str(crf),'-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709',
        '-video_track_timescale','24000','-movflags','+faststart',str(tmp)]
    t=time.perf_counter()
    with open(log,'wb') as file:
        with sp.Popen(args,stdout=sp.PIPE,stderr=file) as player:
            try:
                encoder=sp.Popen(ff,stdin=player.stdout,stderr=file)
            finally:player.stdout.close()
            codes=[encoder.wait(),player.wait()]
    elapsed=time.perf_counter()-t
    if any(codes):raise RuntimeError('Renderer or FFmpeg error. '+Path(log).read_text(errors='replace')[-850:])
    info=info_video(tmp)
    if (info['width'],info['height'],int(info['nb_frames']))!=(w,h,last-first+1):raise RuntimeError('Unexpected movie dimensions or frame count')
    tmp.rename(out)
    return dict(scene=str(scene),proxy=proxy,first=first,last=last,samples=n,file=out.name,elapsed_s=round(elapsed,4),info=info)


def fingerprint(scene,w,h,first,last,ref,levels,limits,proxy=False):
    token={'policy':4,'device':device_mode(),'proxy':proxy,'renderer':hashlib.sha256(NATIVE.read_bytes()).hexdigest(),
           'scene':inspect(scene,content=True)['revision'],'view':[w,h,first,last],
           'reference':ref,'levels':list(levels),'limits':limits}
    return hashlib.sha256(json.dumps(token,sort_keys=True).encode()).hexdigest()

def calibrated(scene,w,h,first,last,ref,levels,limits,dest,refresh,proxy=False):
    key=fingerprint(scene,w,h,first,last,ref,levels,limits,proxy)
    file=key+'.json'
    local=dest/'Calibration'/file
    if not refresh:
        for p in [local,ROOT/'Profiles'/file]:
            if p.is_file():
                r=json.loads(p.read_text())
                if r.get('fingerprint')==key and r.get('samples') in [*levels,ref]:
                    r['scene']=scene
                    return r,True
    r=tune(scene,w,h,first,last,ref,levels,limits,proxy)
    r['fingerprint']=key
    save_doc(local,r)
    return r,False

class Director:
    """Single trusted local client. Keeps one active scene open."""
    def __init__(self,out):
        self.out=Path(out).resolve()
        self.handle=None;self.key=None
    def close(self):
        if self.handle:self.handle.close()
        self.handle=None;self.key=None
    def command(self,q):
        start=time.perf_counter()
        if not isinstance(q,dict):raise ValueError('Each request must be an object')
        op=q['op']
        fields={'op','id','scene','name','width','height','samples','frames','first','last','reference','levels','limits','fps','crf','refresh','controls','proxy','src','rig','clip','mapping','guide_cells','segments','view','animation'}
        if set(q)-fields:raise ValueError('Unknown fields '+str(sorted(set(q)-fields)))
        if op=='list':
            return {'protocol':2,'native':json.loads(sp.check_output([NATIVE,'--capabilities'])),'scenes':list(SCENES),'operations':['prepare','inspect','retarget','preview','tune','render','release']}
        if op=='prepare':
            from Tools.rig import prepare
            label=q['name']
            if not re.fullmatch('[A-Za-z0-9_-]{1,48}',label):raise ValueError('Use a short scene name')
            folder=self.out/'Models'/label
            opts={k:q[k] for k in ['src','rig','clip','mapping','guide_cells','segments','view','animation'] if k in q}
            r=prepare(output=folder,**opts)
            return dict(scene=str(folder/'main.scene'),**r)
        if op in ('retarget','pose'):
            from Tools.rig import take
            scene=resolve(q['scene'])
            if scene.name!='main.scene':raise ValueError('Create new takes from the base main.scene')
            f=take(scene,q['name'],q.get('clip'),q.get('mapping'),q.get('controls'))
            return dict(scene=f,revision=inspect(f)['revision'])
        if op=='release':
            self.close();return {'released':True}
        if op not in ('inspect','preview','tune','render'):raise ValueError('Unknown operation '+str(op))
        name=q['scene'];scene=resolve(name);meta=inspect(scene)
        if op=='inspect':return meta
        proxy=q.get('proxy',False)
        if type(proxy)!=bool or (proxy and not meta['proxy']):raise ValueError('This request requires a valid proxy selection')
        stem=q.get('name',meta['name']+('-'+scene.stem if scene.stem!='main' else '')+('-guide' if proxy else ''))
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',stem):raise ValueError('Invalid output name')
        w,h=dimensions(q.get('width',1280 if op=='preview' else 3840),q.get('height'))
        first=integer(q.get('first',meta['first']),meta['first'],meta['last'])
        last=integer(q.get('last',meta['last']),first,meta['last'])
        if op=='preview':
            n=integer(q.get('samples',8),0,512)
            idx=q.get('frames',[first,(first+last)//2,last])
            if type(idx)!=list or not 1<=len(idx)<=48:raise ValueError('Send 1 to 48 preview frames')
            for f in idx:integer(f,first,last)
            key=(str(scene),meta['revision'],w,h,proxy)
            reused=self.key==key and self.handle is not None and self.handle.p.poll() is None
            if not reused:
                self.close();self.handle=Live(name,w,h,meta,proxy);self.key=key
            bucket=self.out/'Previews'/stem
            bucket.mkdir(parents=True,exist_ok=True)
            frames=[]
            for f in idx:
                file=bucket/f'{meta["revision"]}-{w}x{h}-{int(proxy)}-{n}s-{f:06d}.png'
                t=time.perf_counter()
                a=self.handle.frame(f,n)
                millis=round((time.perf_counter()-t)*1000,3)
                save_frame(a,file)
                frames.append(dict(frame=f,file=str(file),native_ms=millis))
            return dict(scene=name,proxy=proxy,reused=reused,frames=frames,elapsed_s=round(time.perf_counter()-start,4))
        self.close()
        do_tune=op=='tune' or q.get('samples')=='auto'
        dest=self.out/(stem+'.mp4')
        if op=='render':unique(dest)
        if do_tune:
            ref=integer(q.get('reference',48),2,512)
            limits={**LIMITS,**q.get('limits',{})}
            if set(limits)!=set(LIMITS) or any(not math.isfinite(v) or v<0 for v in limits.values()):
                raise ValueError('Set nonnegative limits for mae, rmse, p99')
            levels=q.get('levels',[4,8,12,16,24,32])
            if not isinstance(levels,list) or any(type(i)!=int or not 1<=i<=512 for i in levels):
                raise ValueError('Use integer sample counts')
            refresh=q.get('refresh',False)
            if type(refresh)!=bool:raise ValueError('refresh must be true or false')
            test,cached=calibrated(name,w,h,first,last,ref,levels,limits,self.out,refresh,proxy)
            n=test['samples']
            path=self.out/(stem+'.tuning.json')
            save_doc(path,test)
            if op=='tune':return dict(scene=name,samples=n,report=str(path),cached=cached,elapsed_s=round(time.perf_counter()-start,4))
        else:n=integer(q.get('samples',0),0,512)
        details=render(name,first,last,w,h,n,dest,dest.with_suffix('.log'),fps=q.get('fps',round(meta['rigs'][0]['fps']) if meta['rigs'] else 24),crf=q.get('crf',14),proxy=proxy)
        details.update(file=str(dest),revision=meta['revision'],total_s=round(time.perf_counter()-start,4))
        if do_tune:details.update(tuning=str(path),cached=cached)
        save_doc(dest.with_suffix('.json'),details)
        return details

def run_cli():
    parser=argparse.ArgumentParser(description='Native Soma shot control for an Astra director.')
    parser.add_argument('action',choices=['list','serve','run'])
    parser.add_argument('job',nargs='?',type=Path)
    parser.add_argument('--out',type=Path,default=Path('Renders'))
    args=parser.parse_args()
    def emit(obj):print(json.dumps(obj,separators=(',',':'),allow_nan=False),flush=True)
    status=0
    with closing(Director(args.out)) as director:
        if args.action=='list':emit(director.command({'op':'list'}));return
        if args.action=='serve':seq=sys.stdin
        else:
            if args.job is None:parser.error('Supply a job JSON path')
            root=json.loads(args.job.read_text(encoding='utf-8-sig'))
            seq=root if isinstance(root,list) else [root]
        for item in seq:
            q=None
            try:
                q=json.loads(item) if args.action=='serve' else item
                result=director.command(q)
                emit({'ok':True,'id':q.get('id'),**result})
            except Exception as e:
                director.close()
                emit({'ok':False,'id':q.get('id') if isinstance(q,dict) else None,'error':str(e)})
                if args.action!='serve':status=1;break
    if status:raise SystemExit(status)
if __name__=='__main__':run_cli()

