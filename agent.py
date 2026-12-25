"""Local Soma controls for AI clients. Standard output carries JSON records only."""
import argparse,json,sys,subprocess
from contextlib import closing
from pathlib import Path

def doctor():
    from importlib import metadata
    import importlib
    root=Path(__file__).resolve().parent
    r={'renderer':'Soma','version':'3.0.0-beta.1','publisher':'Neuronn','python':sys.version.split()[0],'packages':{},'native':{}}
    errors=[]
    for pkg,module in [('numpy','numpy'),('scipy','scipy'),('opencv-python','cv2')]:
        try:
            importlib.import_module(module)
            r['packages'][pkg]=metadata.version(pkg)
        except (ImportError,metadata.PackageNotFoundError,OSError) as e:
            errors.append(str(e)+' Run Install Agent.cmd, then use .venv\\Scripts\\python.exe.')
    for name in ('Soma.exe','SomaAgent.exe'):
        try:
            exe=root/'Native'/name
            cap=json.loads(subprocess.check_output([exe,'--capabilities'],timeout=15,stderr=subprocess.PIPE))
            if any(cap.get(k)!=r[k] for k in ('renderer','publisher','version')):errors.append('Wrong product, publisher or version for '+name)
            r['native'][name]=cap['version']
            if name=='Soma.exe':
                r['device']=json.loads(subprocess.check_output([exe,'--device'],timeout=15,stderr=subprocess.PIPE))
        except (OSError,ValueError,KeyError,subprocess.SubprocessError) as e:
            errors.append(name+' '+(getattr(e,'stderr',b'') or str(e).encode()).decode('utf8','replace').strip())
    if 'Aurora' not in [d.parent.name for d in (root/'Scenes').glob('*/main.scene')]:
        errors.append('Missing example. Run Setup/prepare.py or extract the complete Windows package.')
    try:
        import soma
        soma.video_tools()
        r['mp4']={'ready':True}
    except (ImportError,OSError,RuntimeError,subprocess.SubprocessError) as e:
        r['mp4']={'ready':False,'message':str(e)}
    emit(dict(ok=not errors,errors=errors,**r))
    return int(bool(errors))

def emit(reply):
    print(json.dumps(reply,separators=(',',':'),allow_nan=False),flush=True)
def reject(s):raise ValueError('Expected finite JSON values.')
def load(line):
    def unique(pairs):
        obj=dict(pairs)
        if len(obj)!=len(pairs):raise ValueError('Duplicate field name.')
        return obj
    return json.loads(line,parse_constant=reject,object_pairs_hook=unique)
def stdin_lines():
    for line in sys.stdin.buffer:
        try:yield load(line.decode('utf-8-sig'))
        except (UnicodeError,ValueError,RecursionError) as e:
            emit(dict(ok=False,id=None,error=dict(code='bad_json',message=str(e),hint='Send one JSON object per line.')))
def run():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version',action='version',version='Soma 3.0.0-beta.1 by Neuronn')
    parser.add_argument('mode',choices=('doctor','mcp','serve','run','list','schema','config'))
    parser.add_argument('job',nargs='?',type=Path)
    parser.add_argument('--out',type=Path,default=Path('Session'))
    parser.add_argument('--inbox',type=Path)
    args=parser.parse_args()
    if args.mode=='run' and args.job is None:parser.error('Supply a job file.')
    if args.mode=='doctor':return doctor()
    if args.mode=='config':
        cmd=['-B',str(Path(__file__).resolve()),'mcp','--out',str(args.out.resolve())]
        if args.inbox is not None:cmd+=['--inbox',str(args.inbox.resolve())]
        emit({'mcpServers':{'soma':dict(command=sys.executable,args=cmd)}})
        return 0
    try:
        from Agent.service import Controller
        controller=Controller(args.out,args.inbox)
    except (ImportError,OSError,ValueError) as e:
        emit(dict(ok=False,error=dict(code='setup',message=str(e),hint='Run agent.py doctor. Use a writable output directory.')))
        return 1
    with closing(controller) as ctl:
        if args.mode=='mcp':
            from Agent import mcp_stdio
            return mcp_stdio.serve(ctl)
        if args.mode=='schema':emit(ctl.tools());return 0
        if args.mode=='list':emit(ctl.request({'op':'list'}));return 0
        if args.mode=='serve':jobs=stdin_lines()
        else:
            try:
                seq=load(args.job.read_text(encoding='utf-8-sig'))
                jobs=seq if isinstance(seq,list) else [seq]
            except (ValueError,OSError,RecursionError) as e:
                emit(dict(ok=False,error=dict(code='job_file',message=str(e),hint='Supply a local JSON job or array of jobs.')))
                return 1
        if args.mode=='run' and any(isinstance(q,dict) and q.get('op')=='export' for q in jobs):
            import soma
            try:soma.video_tools()
            except (OSError,RuntimeError,subprocess.SubprocessError) as e:
                emit(dict(ok=False,op='export',error=dict(code='video_dependency',message=str(e),hint='Run agent.py doctor. No step of this job ran.')))
                return 1
        refs={}
        for q in jobs:
            if args.mode=='run' and type(q)==dict:
                for name in ('scene','other'):
                    if type(q.get(name))==str and q[name].startswith('@'):
                        q[name]=refs.get(q[name][1:],q[name])
            r=ctl.request(q);emit(r)
            if args.mode=='run':
                if not r['ok']:return 1
                if 'scene' in r and r.get('id') is not None:refs[str(r['id'])]=r['scene']
    return 0
if __name__=='__main__':raise SystemExit(run())
