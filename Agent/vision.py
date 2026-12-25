"""Native frame evidence, pose masks and a measured full-subject framing option."""
import hashlib, os, shutil, subprocess as sp, tempfile, time, threading
from contextlib import closing
from pathlib import Path
import numpy as np
import cv2
import soma as s
from Agent.png import Encoder
from Agent.store import ROOT,MEASURE,atomic_bytes,save,key,doc,Problem,sha

def frame_set(obj,q,*,scan=False):
    first,last=obj.meta['first'],obj.meta['last']
    if 'frames' in q:
        if any(k in q for k in ('first','last','stride')):raise ValueError('Use frames or a frame range, not both.')
        ids=q['frames']
        if len(set(ids))!=len(ids):raise ValueError('Specify each frame only once.')
    else:
        a,b=q.get('first',first),q.get('last',last)
        if not first<=a<=b<=last:raise ValueError(f'Use an inclusive range within {first} to {last}.')
        if scan:
            stride=q.get('stride',1)
            if (b-a)//stride+1>600:raise ValueError('Scan at most 600 frames per request. Increase stride or shorten the range.')
            ids=list(range(a,b+1,stride))
            if ids[-1]!=b:ids.append(b)
        else:ids=[(a+b)//2]
    if len(ids)>600:raise ValueError('Scan at most 600 frames per request.')
    if not all(first<=x<=last for x in ids):raise ValueError(f'Frame range for {obj.name} is {first} to {last}, inclusive.')
    return ids

def encode(p,a):
    ok,buf=cv2.imencode('.png',a,[cv2.IMWRITE_PNG_COMPRESSION,2])
    if not ok:raise OSError('PNG encoding failed.')
    data=buf.tobytes()
    atomic_bytes(p,data)
    return hashlib.sha256(data).hexdigest()

class Stream:
    """One read per request, one complete tightly packed frame per reply."""
    def __init__(self,scene,meta,w,h,mode,proxy):
        self.h=h;self.w=w;self.mask=mode=='mask';self.err=tempfile.TemporaryFile()
        cmd=[MEASURE if self.mask else s.NATIVE,scene,'--measure' if self.mask else '--live',f'{w}x{h}','1' if self.mask else '0',str(meta['first']),str(meta['last'])]
        if proxy:cmd+=['--proxy']
        try:self.p=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,stderr=self.err)
        except BaseException:self.err.close();raise
    def frame(self,f,n=1):
        out=np.empty((self.h,self.w,4),np.uint8)
        timeout=threading.Timer(120,self.p.kill);timeout.daemon=True;timeout.start()
        try:
            self.p.stdin.write((f'{f}\n' if self.mask else f'{f} {n}\n').encode('ascii'))
            self.p.stdin.flush()
            if self.p.stdout.readinto(out)==out.nbytes:return out
        except BrokenPipeError:pass
        finally:timeout.cancel()
        self.err.seek(0)
        raise RuntimeError('Incomplete native frame. '+self.err.read().decode('utf8','replace')[-700:])
    def close(self):
        try:
            try:self.p.stdin.close()
            except BrokenPipeError:pass
            try:self.p.wait(timeout=3)
            except sp.TimeoutExpired:self.p.kill();self.p.wait()
        finally:self.p.stdout.close();self.err.close()

def bounds(binary):
    x,y,w,h=cv2.boundingRect(binary)
    if not w or not h:return None
    height,width=binary.shape
    return [x/width,y/height,(x+w)/width,(y+h)/height]

def luma(rgba,mask=None):
    # RGB code values at display output. This does not estimate scene radiance.
    a=cv2.cvtColor(rgba,cv2.COLOR_RGBA2GRAY)
    hist=cv2.calcHist([a],[0],mask,[256],[0,256]).reshape(-1).astype('d')
    count=hist.sum()
    if count==0:return None
    values=np.arange(256)
    mean=float(hist@values/count)
    return dict(mean=round(mean,3),dark_fraction=round(float(hist[:5].sum()/count),5),
                bright_fraction=round(float(hist[251:].sum()/count),5),
                deviation=round(float(np.sqrt(hist@((values-mean)**2)/count)),3))

def measure(buf,frame,color=None):
    mask=np.ascontiguousarray(buf[:,:,0])
    b=bounds(mask)
    result=dict(frame=frame,bounds=b,fraction=round(cv2.countNonZero(mask)/mask.size,7),edges=[],margin=None)
    if b is None:return result
    left,top,right,bottom=b
    distances=(left,top,1.-right,1.-bottom)
    result['edges']=[e for e,v in zip(('left','top','right','bottom'),distances) if v==0]
    result['margin']=round(min(distances),7)
    vals=buf.view('<u4').reshape(mask.shape)[mask!=0]>>8
    result['device_depth_range']=[round(float(v)/16777215,8) for v in (vals.min(),vals.max())]
    if color is not None:result['subject_luma']=luma(color,mask)
    return result

def summarize(frames,margin):
    valid=[r for r in frames if r['bounds'] is not None]
    missed=[r['frame'] for r in frames if r['bounds'] is None]
    edges=[r['frame'] for r in valid if r['edges']]
    small=[r['frame'] for r in valid if r['margin']+1e-7<margin]
    worst=sorted(valid,key=lambda r:r['margin'])
    summary=dict(checked=len(frames),missing=len(missed),touching=len(edges),below_margin=len(small),
                 requested_margin=margin,meets_margin=not(missed or edges or small),
                 min_margin=worst[0]['margin'] if worst else None,
                 example_frames=(missed+[r['frame'] for r in worst])[:5])
    if valid:
        x0,y0,x1,y1=np.asarray([r['bounds'] for r in valid]).T
        summary['union']=[x0.min().item(),y0.min().item(),x1.max().item(),y1.max().item()]
    if valid and 'subject_luma' in valid[0]:
        means=[r['subject_luma']['mean'] for r in valid]
        summary['mean_subject_luma_range']=[min(means),max(means)]
        summary['peak_bright_fraction']=max(r['subject_luma']['bright_fraction'] for r in valid)
        summary['peak_dark_fraction']=max(r['subject_luma']['dark_fraction'] for r in valid)
    return summary

class Monitor:
    def __init__(self,lib):
        self.lib=lib;self.out=lib.out;self.clients={};self.encoder=None
    def close(self):
        for _,worker in self.clients.values():worker.close()
        self.clients.clear()
        if self.encoder:self.encoder.close();self.encoder=None
    def frame(self,obj,f,w,h,mode,n=1,proxy=False):
        token=(obj.revision,w,h,proxy,self.lib.digest(MEASURE if mode=='mask' else s.NATIVE),s.device_mode())
        if mode in self.clients and token!=self.clients[mode][0]:
            self.clients.pop(mode)[1].close()
        if mode not in self.clients:
            self.clients[mode]=(token,Stream(obj.path,obj.meta,w,h,mode,proxy))
        try:return self.clients[mode][1].frame(f,n)
        except BaseException:
            self.clients.pop(mode)[1].close();raise
    def preview(self,obj,q):
        frames=frame_set(obj,q)
        w,h=s.dimensions(q.get('width',768),q.get('height'))
        samples=q.get('samples',8);proxy=q.get('proxy',False)
        batch=key(['png-v3',s.device_mode(),obj.revision,self.lib.digest(s.NATIVE),w,h,samples,proxy])[:24]
        folder=self.out/'Previews'/batch
        data=[]
        for f in frames:
            p=folder/f'{f:06d}.png';rec=p.with_suffix('.json')
            row=None
            if rec.is_file() and p.is_file():
                try:
                    a=doc(rec)
                    if a['sha256']==sha(p) and a['frame']==f and a['batch']==batch:row=a
                except (OSError,ValueError,KeyError,TypeError):pass
            hit=row is not None
            if not hit:
                raw=self.frame(obj,f,w,h,'color',samples,proxy)
                if self.encoder is None:self.encoder=Encoder()
                data_bytes=self.encoder.encode(raw)
                digest=hashlib.sha256(data_bytes).hexdigest()
                atomic_bytes(p,data_bytes)
                row=dict(batch=batch,sha256=digest,frame=f,luma=luma(raw))
                save(rec,row)
            data.append(dict(frame=f,file=str(p),cached=hit,luma=row['luma'],sha256=row['sha256']))
        return dict(width=w,height=h,samples=samples,proxy=proxy,image=data[0]['file'],frames=data,
                    cache_hits=sum(r['cached'] for r in data),rendered=sum(not r['cached'] for r in data))
    def scan(self,obj,q):
        ids=frame_set(obj,q,scan=True)
        w,h=s.dimensions(q.get('width',640),q.get('height'))
        margin=q.get('margin',.03);color=q.get('color',False);samples=q.get('samples',4)
        if not color and 'samples' in q:raise ValueError('Set color to true for color samples. The pose mask always uses one sample.')
        stamp=key(['scan-v3',s.device_mode(),obj.revision,self.lib.digest(MEASURE),self.lib.digest(s.NATIVE) if color else None,
                   ids,w,h,margin,color,samples])[:24]
        folder=self.out/'Checks'/stamp;manifest=folder/'report.json'
        maskfile=folder/'subject.png';depthfile=folder/'depth16.png'
        result=None
        if manifest.is_file():
            try:
                prev=doc(manifest)
                if prev['id']==stamp and prev['mask_hash']==sha(maskfile) and prev['depth_hash']==sha(depthfile):
                    rows=prev['frames']
                    if [r['frame'] for r in rows]==ids:result=prev
            except (TypeError,ValueError,KeyError,OSError):pass
        cached=result is not None
        if not cached:
            rows=[]
            for i,f in enumerate(ids):
                raw=self.frame(obj,f,w,h,'mask')
                beauty=self.frame(obj,f,w,h,'color',samples) if color else None
                rows.append(measure(raw,f,beauty))
                if i==0:
                    m=encode(maskfile,raw[:,:,0])
                    depth=raw.view('<u4').reshape(h,w)>>16
                    z=encode(depthfile,depth.astype('<u2'))
            result=dict(id=stamp,revision=obj.revision,width=w,height=h,frames=rows,mask_hash=m,depth_hash=z,
                        color_samples=samples if color else None,
                        mask='Isolated moving model at the shutter center. No occluders from the set.',
                        bounds='Normalized [left,top,right,bottom], exclusive right and bottom. Positive y points down.',
                        depth='Unscaled device depth. In the PNG 65535 is the far plane. Use the mask for the background.',
                        summary=summarize(rows,margin))
            save(manifest,result)
        return dict(summary=result['summary'],report=str(manifest),width=w,height=h,cached=cached,
                    mask_frame=ids[0],image=str(maskfile),depth=str(depthfile),frames=rows if len(rows)<=8 else rows[:1],
                    interpretation='Isolated pose at shutter center. Edge contact may be intentional. See the report for all frames.')
    def compare(self,before,after,q):
        first=max(o.meta['first'] for o in (before,after));last=min(o.meta['last'] for o in (before,after))
        f=q.get('frame',(first+last)//2)
        if not first<=f<=last:raise ValueError('Choose one frame present in both shots.')
        w,h=s.dimensions(q.get('width',768),q.get('height'))
        args=dict(width=w,height=h,frames=[f],samples=q.get('samples',12))
        pair=[self.preview(o,args)['frames'][0] for o in [before,after]]
        p=self.out/'Comparisons'/(key([i['sha256'] for i in pair])[:24]+'.png')
        p.parent.mkdir(parents=True,exist_ok=True)
        # Arrange the unmodified native buffers. Keep still operations independent of FFmpeg.
        a,b=[cv2.imdecode(np.fromfile(r['file'],np.uint8),cv2.IMREAD_COLOR) for r in pair]
        if any(x is None or x.shape!=(h,w,3) for x in (a,b)):
            raise ValueError('Could not decode both preview frames.')
        encode(p,np.concatenate((a,b),axis=1))
        metrics=s.compare(a,b)
        return dict(frame=f,left=before.name,right=after.name,left_revision=before.revision,right_revision=after.revision,
                    image=str(p),inputs=pair,difference=metrics,units='Absolute differences in RGB code values (0 to 255). These do not score realism.')

    def fit(self,obj,q):
        """Find one frame-wide change for a moving subject. Verify on actual poses."""
        from Agent import direct
        ids=frame_set(obj,q,scan=True)
        width,height=s.dimensions(q.get('width',640),q.get('height'))
        margin=q.get('margin',.04)
        args=dict(frames=ids,width=width,height=height,margin=margin)
        start=self.scan(obj,args)
        if start['summary']['meets_margin'] and not q.get('fill',False):
            return obj,dict(before=start['summary'],after=start['summary'],changed=False,
                            correction={},verified=True,report=start['report'],before_report=start['report'],trials=0)
        if not direct.profile(obj.folder)['supported']:raise ValueError('This shot does not expose camera controls.')
        self.close()
        # Look farther out first. A clipped mask alone cannot tell how much extends off-screen.
        summary=start['summary'];source_scale=1.;trials=0
        if summary['touching'] or summary['missing']:
            for source_scale in (.5,.2):
                trials+=1
                with tempfile.TemporaryDirectory(dir=self.out,prefix='try_') as temp:
                    folder=Path(temp)
                    for name in obj.files:
                        dst=folder/name;dst.parent.mkdir(parents=True,exist_ok=True)
                        shutil.copy2(obj.folder/name,dst)
                    direct.apply(folder,{'zoom':source_scale})
                    with closing(Stream(folder/'main.scene',obj.meta,width,height,'mask',False)) as stream:
                        rows=[measure(stream.frame(f),f) for f in ids]
                    summary=summarize(rows,0)
                if not (summary['missing'] or summary['touching']):break
        if summary['missing'] or summary['touching']:
            raise Problem('unframed','The subject still leaves the widest probe.','Reduce the previous zoom or pan, then measure again.',report=start['report'])
        x,y,r,b=summary['union']
        # An extra two pixels at each edge allow for raster rounding at the probe resolution.
        scale=min((1.-2*margin-4./width)/(r-x),(1.-2*margin-4./height)/(b-y),5./source_scale)
        if not q.get('fill',False):scale=min(scale,1./source_scale)
        for i in range(3):
            if scale*source_scale<.2:break
            change={'zoom':round(scale*source_scale,7),'pan_x':round(scale*(.5-(x+r)*.5),7),'pan_y':round(scale*(.5-(y+b)*.5),7)}
            if any(abs(change[k])>1 for k in ('pan_x','pan_y')):break
            result,cached=self.lib.edit(obj,change,{})
            end=self.scan(result,args);trials+=1
            if end['summary']['meets_margin']:
                return result,dict(before=start['summary'],after=end['summary'],changed=True,correction=change,
                                   verified=True,cached=cached,report=end['report'],before_report=start['report'],trials=trials)
            scale*=.953
        raise Problem('unframed','No tested correction met the requested margin.','Reduce the margin or inspect the source camera and retry.',report=start['report'])

