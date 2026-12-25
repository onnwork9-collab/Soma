"""Agent-facing operations. A controller owns one serial session on a single GPU."""
from contextlib import closing
from pathlib import Path
import hashlib,json,subprocess as sp,shutil,math,time,threading,struct
import soma as s
from Agent import spec,direct,exporter,expression
from Agent.store import Library,ROOT,MEASURE,Problem,save,doc,key
from Agent.vision import Monitor

def video_settings(obj,q):
    w,h=s.dimensions(q.get('width',1920),q.get('height'))
    if w%2 or h%2:raise ValueError('Use even width and height for H.264 video.')
    m=obj.meta;first=q.get('first',m['first']);last=q.get('last',m['last'])
    if not m['first']<=first<=last<=m['last']:raise ValueError('Frame range outside the shot.')
    rate=m['rigs'][0]['fps'] if m['rigs'] else 24
    fps=q.get('fps',round(rate))
    s.integer(fps,1,120)
    return dict(width=w,height=h,first=first,last=last,samples=q.get('samples',32),chunk=q.get('chunk',24),fps=fps,crf=q.get('crf',14))

def ref(obj):
    return dict(scene=obj.name,revision=obj.revision)

def take(obj,cached):
    prov=obj.lineage
    return dict(**ref(obj),cached=cached,parent=prov.get('parent'),changes=prov.get('changes',{}),
                joints=list(prov.get('joints',{})),warnings=prov.get('import',{}).get('warnings',[]))

class Controller:
    def __init__(self,out,inbox=None):
        self.out=Path(out).resolve()
        for name in ('Scenes','Player','Agent','Native','Tools','Birds'):
            if self.out.is_relative_to(ROOT/name):raise ValueError('Choose a workspace outside the engine sources and input scenes.')
        self.lib=Library(self.out,inbox or ROOT/'Inbox')
        self.monitor=Monitor(self.lib)
        self.catalog=spec.build()
        self.lock=threading.RLock()
    def close(self):
        with self.lock:
            self.monitor.close()
            self.lib.clear()
    def tools(self):
        return list(self.catalog.values())
    def request(self,job):
        with self.lock:return self._response(job)
    def _response(self,job):
        started=time.perf_counter();ident=None;op=None
        try:
            if type(job)!=dict:raise ValueError('Each request must be a JSON object.')
            if job.get('id') is not None:
                if type(job['id']) not in (str,int):raise ValueError('Use a string or integer id.')
                ident=job['id']
            if type(job.get('op'))!=str or job['op'] not in self.catalog:raise ValueError('Choose an operation from list.')
            op=job['op'];args={k:v for k,v in job.items() if k not in ('op','id')}
            spec.check(self.catalog[op]['inputSchema'],args)
            result=self._call(op,args)
            response=dict(ok=True,**result)
        except Problem as e:
            response=dict(ok=False,error=e.detail)
        except Exception as e:
            if isinstance(e,(ValueError,TypeError,KeyError,IndexError,OverflowError)):
                code='invalid_input';hint='Check the tool schema and inspect the selected scene.'
            elif isinstance(e,(BlockingIOError,TimeoutError,sp.TimeoutExpired)):
                code='busy';hint='Retry the same request when the other job is complete.'
            elif isinstance(e,FileNotFoundError):
                code='missing_file';hint='Check the Inbox, engine files and required programs with list.'
            elif isinstance(e,(PermissionError,OSError)):
                code='io_error';hint='Check free space and access to the output folder.'
            else:
                code='render_error';hint='Run inspect and retry at preview size. Completed export chunks can be reused.'
            response=dict(ok=False,error=dict(code=code,message=str(e)[:950],hint=hint,retryable=code=='busy'))
        return {'id':ident,'op':op,**response,'wall_ms':round((time.perf_counter()-started)*1000,3)}
    def _call(self,op,q):
        if op=='list':
            native=json.loads(sp.check_output([MEASURE,'--capabilities'],timeout=15))
            return dict(renderer='Soma',edition='Soma 3.0 Beta 1',publisher='Neuronn',device=s.device_mode(),native=native,scenes=list(s.SCENES),
                        takes=self.lib.names(),operations=list(self.catalog),inbox=str(self.lib.inbox),
                        assets=sorted(p.name for p in self.lib.inbox.glob('*') if p.is_file() and p.suffix.lower() in ('.glb','.obj')),
                        installed={cmd:bool(shutil.which(cmd)) for cmd in ('ffmpeg','ffprobe')})
        if op=='release':self.close();return dict(released=True)
        if op=='import':
            obj,hit=self.lib.ingest(q['file'],q.get('animation',0))
            return dict(**take(obj,hit),first=obj.meta['first'],last=obj.meta['last'])
        obj=self.lib.get(q['scene'],q.get('if_revision'))
        if op in ('measure','fit') and direct.profile(obj.folder).get('kind') in ('shoal','breach','dusk','festival','pelagic'):
            raise Problem('no_subject_mask','This effect has no isolated subject mask.','Use preview and compare to check the complete frame.')
        if not obj.meta['proxy'] and q.get('proxy'):
            raise Problem('no_proxy','This shot has no lower resolution mesh.','Use a smaller output size for quick previews.')
        if op=='inspect':
            meshes=[]
            for alias,f in obj.meshes:
                with (obj.folder/f).open('rb') as stream:v,i=struct.unpack('<II',stream.read(8))
                meshes.append(dict(mesh=alias,vertices=v,triangles=i//3))
            provenance=obj.lineage
            return dict(**ref(obj),first=obj.meta['first'],last=obj.meta['last'],rigs=obj.meta['rigs'],
                        atg=obj.meta['atg'],proxy=obj.meta['proxy'],meshes=meshes,dependencies=len(obj.files),
                        expression=expression.inspect_frames(obj,q.get('expression_frames')),
                        direction=direct.profile(obj.folder),transport=obj.meta.get('transport'),lens_sequence=obj.meta.get('lens_sequence','legacy'),
                        medium=obj.meta.get('medium'),volumes=obj.meta.get('volumes',{}),
                        history={k:provenance[k] for k in ('parent','base','look','joints','transport','medium','expression','input','animation') if k in provenance})
        if op=='edit':
            edit,hit=self.lib.edit(obj,q.get('look',{}),q.get('joints',{}),q.get('transport',{}),q.get('expression'),q.get('medium'))
            return take(edit,hit)
        if op in ('preview','measure','compare','fit'):
            if op=='preview':ret=self.monitor.preview(obj,q)
            elif op=='measure':ret=self.monitor.scan(obj,q)
            elif op=='compare':
                other=self.lib.get(q['other']);ret=self.monitor.compare(obj,other,q)
                self.lib.get(other.name,other.revision)
            elif op=='fit':
                result,ret=self.fit(obj,q)
                self.lib.get(obj.name,obj.revision)
                return dict(**ref(result),source=obj.name,**ret)
            self.lib.get(obj.name,obj.revision)
            return dict(**ref(obj),**ret)
        if op=='tune':
            w,h=s.dimensions(q.get('width',1280),q.get('height'))
            start=q.get('first',obj.meta['first']);end=q.get('last',obj.meta['last'])
            if not obj.meta['first']<=start<=end<=obj.meta['last']:raise ValueError('Frame range outside the shot.')
            reference=q.get('reference',48)
            levels=q.get('levels',[v for v in [4,8,12,16,24,32] if v<reference] or [1])
            if levels!=sorted(set(levels)) or levels[-1]>=reference:raise ValueError('Supply increasing candidate levels below the reference.')
            self.monitor.close()
            report,hit=s.calibrated(str(obj.path),w,h,start,end,reference,levels,s.LIMITS,self.out,False)
            self.lib.get(obj.name,obj.revision)
            return dict(**ref(obj),samples=report['samples'],cached=hit,reference=reference,width=w,height=h,
                        probes=report['probes'],limits=report['limits'],report=str(self.out/'Calibration'/(report['fingerprint']+'.json')))
        if op in ('plan','export'):
            a=video_settings(obj,q)
            if op=='plan':
                count=a['last']-a['first']+1;pixels=a['width']*a['height']*count
                return dict(**ref(obj),**a,frames=count,seconds=round(count/a['fps'],5),chunks=math.ceil(count/a['chunk']),
                            raw_rgba_bytes=4*pixels,sample_pixels=pixels*a['samples'],
                            meaning='Output pixels times requested samples. This count excludes fixed passes and GPU overhead.')
            try:s.video_tools()
            except (OSError,RuntimeError,sp.SubprocessError) as e:
                raise Problem('video_dependency',str(e),'Install FFmpeg with libx264 and ffprobe on PATH. Run agent.py doctor. Still images work without FFmpeg.')
            self.monitor.close()
            exported=exporter.export(obj.path,obj.revision,self.out,**a,max_chunks=q.get('max_chunks'))
            self.lib.get(obj.name,obj.revision)
            return dict(**ref(obj),**exported)
        raise ValueError('Unknown operation.')
    def fit(self,obj,q):
        # Persist successful probes so an editor retry does not start the GPU again.
        paths=[MEASURE,ROOT/'Agent/direct.py',ROOT/'Agent/vision.py',ROOT/'Agent/store.py',ROOT/'Agent/look/index.json',*(ROOT/'Agent/look').rglob('*.cso')]
        stamp=key([s.device_mode(),obj.revision,q,self.lib.version(paths)])[:32]
        dest=self.out/'Framing'/(stamp+'.json')
        if dest.is_file():
            try:
                receipt=doc(dest)
                new=self.lib.get(receipt['scene'],receipt['revision'])
                data=receipt['data']
                valid=all(Path(data[k]).is_file() and Path(data[k]).resolve().is_relative_to(self.out) for k in ('report','before_report'))
                if valid and receipt['key']==stamp and data['verified']:
                    return new,dict(data,cached=True,trials=0)
            except (TypeError,ValueError,KeyError,Problem,OSError):pass
        new,data=self.monitor.fit(obj,q)
        save(dest,dict(key=stamp,**ref(new),data=data))
        return new,data

