"""Build and render declarative Soma Studio projects. JSON on stdout. Diagnostics on stderr."""
import argparse,subprocess,sys,os,shutil,json,tempfile,time
from pathlib import Path
from Agent.Studio import compiler as st, materials
from Agent.Studio.quality import inspect_frame,compare_frames

DEFAULT={'objects':[{'shape':'sphere','radius':.65,'position':[0,.65,0],'material':'ceramic'},
                    {'shape':'plane','size':[70,70],'material':'concrete'}]}

def snapshot(built,path,width,frame,samples=0):
    if path.exists():raise FileExistsError(path)
    if not 320<=width<=8192 or width%16:raise ValueError('Use a width divisible by 16 from 320 to 8192')
    cmd=[st.PLAYER,built/'main.scene','--snapshot',f'{width}x{width*9//16}',str(samples),str(frame),path]
    p=subprocess.run(cmd,capture_output=True,text=True)
    if p.returncode or not path.is_file():raise RuntimeError((p.stderr+p.stdout)[-1200:])
    return inspect_frame(path)

def cli(argv):
    ap=argparse.ArgumentParser(description=__doc__)
    cmds=ap.add_subparsers(dest='action',required=True)
    cmds.add_parser('capabilities')
    new=cmds.add_parser('new');new.add_argument('folder',type=Path)
    for op in ['build','frame','movie','check','inspect','compare']:
        p=cmds.add_parser(op)
        p.add_argument('source',type=Path)
        if op=='compare':p.add_argument('candidate',type=Path)
        if op in ('build','frame','movie'):
            p.add_argument('--out',required=True,type=Path)
            p.add_argument('--samples',type=int)
            p.add_argument('--quality',choices=['cinema','proof'],default='cinema')
        if op in ('frame','movie'):
            p.add_argument('--first',type=int,default=0)
            p.add_argument('--width',type=int,default=1920)
            p.add_argument('--lock-exposure',action='store_true',help='Keep the supplied exposure including for severe exposure warnings')
        if op=='movie':
            p.add_argument('--last',type=int)
            p.add_argument('--rate',default='24')
            p.add_argument('--audio',type=Path)
    a=ap.parse_args(argv)
    if a.action=='capabilities':
        d=json.loads(subprocess.check_output([st.PLAYER,'--capabilities']))
        d['studio']=dict(formats=['json','obj'],default='cinema',materials=sorted(materials.PRESETS),
                         light_shapes=['sphere','rectangle'],transparent_shadow_interfaces=16,
                         maps=['texture','normal_map','roughness_map','metallic_map','ao_map'],
                         operations=sorted(cmds.choices),max_triangles=1000000,images=['png','jpg','hdr environment (optional OpenCV)'],
                         geometry=['box','sphere','plane','cylinder','torus','lathe','mesh'],camera=['auto','orbit','linear','depth of field'])
        return d
    if a.action=='new':
        a.folder.mkdir(parents=True,exist_ok=False)
        p=a.folder/'scene.json';p.write_text(json.dumps(DEFAULT,indent=2))
        return dict(ok=True,source=str(p),quality='cinema',auto_camera=True,auto_lights=True)
    if a.action=='check':return st.check(a.source)
    if a.action=='inspect':return inspect_frame(a.source)
    if a.action=='compare':return compare_frames(a.source,a.candidate)
    if a.out.exists():raise FileExistsError('Use a new output name')
    a.out=a.out.resolve()
    a.out.parent.mkdir(parents=True,exist_ok=True)
    start=time.monotonic()
    if a.action=='build':
        with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
            build=Path(tmp)/'build'
            d=st.build(a.source,build,a.quality,a.samples)
            if a.out.exists():raise FileExistsError(a.out)
            build.rename(a.out)
            return dict(**d,out=str(a.out))
    is_movie=a.action=='movie'
    suffix='.mp4' if is_movie else '.png'
    if a.out.suffix.lower()!=suffix:raise ValueError('Expected output extension '+suffix)
    if is_movie and a.width not in (960,1280,1920,2560,3840):raise ValueError('Use a supported movie width')
    if is_movie and a.out.with_suffix('.native.log').exists():raise FileExistsError('Choose a new log name')
    with tempfile.TemporaryDirectory(prefix='studio-',dir=a.out.parent) as td:
        folder=Path(td);built=folder/'build'
        info=st.build(a.source,built,a.quality,a.samples)
        last=(info['frames']-1 if a.last is None else a.last) if is_movie else a.first
        if not 0<=a.first<=last<info['frames']:raise ValueError('Frame outside project range')
        frames=sorted(set([a.first,(a.first+last)//2,last]))
        proof=[snapshot(built,folder/f'proof{i}.png',480,i,min(info['samples'],8)) for i in frames]
        if any(not item['ok'] for item in proof):
            return dict(ok=False,reason='Flat or blank preview. Check camera, lighting and scale.',previews=proof,frames=frames)
        # One bounded correction per cut. Never vary exposure between frames.
        change=0.
        if not a.lock_exposure:
            values=[item['exposure_delta_ev'] for item in proof]
            if min(values)>0 or max(values)<0:change=min(values,key=abs)
        trial=[]
        if change:
            original=info['exposure']
            info=st.set_exposure(built,original+change)
            trial=[snapshot(built,folder/f'trial{i}.png',480,i,min(info['samples'],8)) for i in frames]
            def better(before,after):
                a,b=before['metrics'],after['metrics']
                return after['ok'] and (b['p999_peak']>a['p999_peak'] if change>0 else b['near_white_fraction']<a['near_white_fraction'])
            if not all(better(x,y) for x,y in zip(proof,trial)):
                info=st.set_exposure(built,original);change=0.
        result=dict(ok=True,build=info,review_frames=frames,previews=proof,trial=trial,exposure_adjustment_ev=change,out=str(a.out))
        output=folder/('result'+suffix)
        if is_movie:
            from flight_movie import movie
            meta=movie(st.PLAYER,built/'main.scene',a.width,a.first,last,a.rate,output,a.audio)
            if not meta['ok']:raise RuntimeError('Encoder failed')
            meta['file']=str(a.out);meta['log']=str(a.out.with_suffix('.native.log'))
            output.with_suffix('.native.log').rename(a.out.with_suffix('.native.log'))
            result['movie']=meta
        else:
            report=snapshot(built,output,a.width,a.first)
            result['frame']=report
            if not report['ok']:return dict(ok=False,reason='Invalid final frame',inspection=report)
        if a.out.exists():raise FileExistsError(a.out)
        output.rename(a.out)
        result['elapsed_s']=round(time.monotonic()-start,4)
        return result
def main():
    try:
        d=cli(sys.argv[1:])
        print(json.dumps(d,allow_nan=False))
        if d.get('ok') is False:raise SystemExit(1)
    except (IndexError,KeyError,TypeError,AttributeError,OSError,ArithmeticError,RuntimeError,ValueError,subprocess.SubprocessError) as error:
        print(json.dumps(dict(ok=False,error=str(error) or type(error).__name__)));raise SystemExit(1)
if __name__=='__main__':main()
