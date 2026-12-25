"""Test the public commands on real files. Add --video for the optional H.264 test."""
import argparse,base64,json,os,subprocess as sp,sys,tempfile
from pathlib import Path
import cv2
import numpy as np
from fixtures import build_assets
ROOT=Path(__file__).resolve().parents[1]
PY=[sys.executable,'-B']
AGENT=PY+[ROOT/'agent.py']

def check(value,why):
    if not value:raise RuntimeError(str(why))

def run(args,*,env=None,status=0):
    process=sp.run(args,cwd=ROOT,env=env,capture_output=True,timeout=240)
    check(process.returncode==status,(process.returncode,str(process.stderr[-500:]),str(process.stdout[-500:])))
    return process.stdout

def lines(params,env=None,status=0):
    return [json.loads(ln) for ln in run(AGENT+params,env=env,status=status).splitlines()]

def service(cmd,work,handler):
    with sp.Popen([*cmd,'--out',work/'Session','--inbox',work/'Inbox'],cwd=ROOT,
                  stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as p:
        def send(request,reply=True):
            p.stdin.write((json.dumps(request)+'\n').encode())
            p.stdin.flush()
            if not reply:return
            result=p.stdout.readline()
            if not result:raise RuntimeError(p.stderr.read()[-800:])
            return json.loads(result)
        try:return handler(send)
        finally:
            p.stdin.close()
            try:rc=p.wait(timeout=30)
            except sp.TimeoutExpired:
                p.kill()
                raise
            check(rc==0,p.stderr.read()[-800:])

def imports(work,video=False,base=ROOT,legacy=False):
    build_assets(work/'Inbox')
    def exercise(send):
        def ask(op,**args):
            r=send(dict(op=op,**args))
            if not legacy:check(r.get('ok'),r)
            return r
        result={}
        for name in ('block.obj','rigged.glb','static.glb'):
            item=ask('import',file=name)
            case=result[name]=dict(imported=item['ok'],warnings=item.get('warnings',[]))
            if not item['ok']:
                case['error']=item['error']['message']
                continue
            scene=item['scene']
            info=ask('inspect',scene=scene)
            case.update(frames=item['last']-item['first']+1,direction=info['direction']['supported'])
            preview=ask('preview',scene=scene,frames=[0],width=480,height=270,samples=4)
            case['preview']=preview['ok']
            edit=ask('edit',scene=scene,look={'zoom':1.08})
            case['zoom']=edit['ok']
            if not legacy:
                check(case['direction'] and case['frames']==(72 if name.endswith('obj') else 1),case)
                check(ask('import',file=name)['cached'],'Expected a cached import')
                pair=ask('compare',scene=scene,other=edit['scene'],frame=0,width=480,height=270,samples=4)
                check(pair['difference']['mae']>0,pair)
                case['zoom_rgb_mae']=pair['difference']['mae']
                check(ask('inspect',scene=scene)['revision']==info['revision'],'Source changed')
            if video and name=='block.obj':
                q=dict(scene=scene,first=0,last=11,width=480,height=270,samples=4,chunk=6)
                part=ask('export',**q,max_chunks=1)
                check(not part['complete'] and part['rendered_chunks']==1 and part['pending_chunks']==1,part)
                full=ask('export',**q)
                check(full['complete'] and full['decoded_frames']==12 and full['reused_chunks']==1,full)
                case['resumed_frames']=full['decoded_frames']
                case['reused_chunks']=full['reused_chunks']
        if not legacy:
            plan=ask('plan',scene='Aurora',fps=24,chunk=24,width=480,samples=4)
            check(plan['frames']==96 and plan['seconds']==4 and plan['chunks']==4,plan)
            params=dict(scene='Aurora',first=0,last=2,width=320,reference=8,levels=[2,4])
            chosen=ask('tune',**params)
            check(chosen['samples'] in (2,4,8) and ask('tune',**params)['cached'],chosen)
            for req in [dict(op='import',file='../block.obj'),dict(op='preview',scene='Aurora',width=20000),
                        dict(op='inspect',scene='Aurora',if_revision='0'*64),dict(op='edit',scene='Aurora',look={'fov':-1})]:
                check(not send(req)['ok'],req)
            check(ask('release')['released'],'Release failed')
        return result
    return service(PY+[base/'agent.py','serve'],work,exercise)

def mcp(send):
    def ask(n,method,**params):
        r=send(dict(jsonrpc='2.0',id=n,method=method,params=params))
        check(r.get('id')==n and 'result' in r,r)
        return r['result']
    hello=ask(1,'initialize',protocolVersion='2025-11-25',capabilities={},clientInfo={'name':'soma-test','version':'1'})
    check(hello['serverInfo']=={'name':'soma-agent','title':'Soma by Neuronn','version':'3.0.0-beta.1'},hello)
    send(dict(jsonrpc='2.0',method='notifications/initialized'),False)
    tools=[t['name'] for t in ask(2,'tools/list')['tools']]
    check(len(set(tools))==12 and 'soma_preview' in tools and all(t.startswith('soma_') for t in tools),tools)
    p=ask(3,'tools/call',name='soma_preview',arguments=dict(scene='Aurora',frames=[0],width=320,samples=2))
    check(not p['isError'] and p['content'][-1]['type']=='image',p['content'][0])
    raw=base64.b64decode(p['content'][-1]['data'],validate=True)
    check(cv2.imdecode(np.frombuffer(raw,np.uint8),1).shape==(180,320,3),'Broken MCP image')
    return {'tool_count':len(tools),'protocol':hello['protocolVersion'],'png_bytes':len(raw)}

def portable(tmp):
    system=Path(os.environ['SystemRoot'])
    env=dict(os.environ,PATH=os.pathsep.join([str(system/'System32'),str(system)]))
    report=lines(['doctor'],env)[0]
    check(report['ok'] and not report['mp4']['ready'],report)
    check(report['renderer']=='Soma' and report['publisher']=='Neuronn',report)
    check(set(lines(['config'],env)[0]['mcpServers'])=={'soma'},'Unexpected MCP server name')
    for name in ('Soma.exe','SomaAgent.exe'):
        version=run([ROOT/'Native'/name,'--version'],env=env).decode().strip()
        check(version=='Soma 3.0.0-beta.1 by Neuronn',version)
    dest=tmp/'test \u00e9 \u6c34.png'
    arg=[ROOT/'Native/Soma.exe','Scenes/Aurora/main.scene','--snapshot','480x270','4','24',dest]
    run(arg,env=env)
    png=dest.read_bytes()
    run(arg,env=env,status=2)
    check(png==dest.read_bytes(),'Existing output changed')
    raw=run([ROOT/'Native/Soma.exe','Scenes/Aurora/main.scene','--batch','480x270','4','24'],env=env)
    rgba=np.frombuffer(raw,np.uint8).reshape(270,480,4)
    saved=cv2.imdecode(np.frombuffer(png,np.uint8),-1)
    check(np.array_equal(saved,rgba[:,:,[2,1,0,3]]) and saved[:,:,:3].std()>8,'PNG differs from native frame')
    args=['--out',tmp/'NoEncoder','--inbox','Examples']
    result=lines(['run','Jobs/compare.json',*args],env)
    check(len(result)==3 and all(r['ok'] for r in result) and result[-1]['difference']['mae']>0,result[-1])
    job=tmp/'batch.json'
    job.write_text(json.dumps([{'op':'inspect','scene':'Aurora'},json.loads((ROOT/'Jobs/export.json').read_text())]))
    errors=lines(['run',job,*args],env,1)
    check(len(errors)==1 and errors[0]['error']['code']=='video_dependency',errors)
    return dict(no_ffmpeg_compare=True,export_preflight=True,png_matches_native=True,existing_file_preserved=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',action='store_true')
    p.add_argument('--out',type=Path,default=ROOT/'Scratch/acceptance.json')
    args=p.parse_args()
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent,prefix='soma test ') as tmp:
        work=Path(tmp).resolve()
        doctor=lines(['doctor'])[0]
        report=dict(device=doctor['device'],video_test=args.video)
        report['portable']=portable(work)
        report['imports']=imports(work,video=args.video)
        report['mcp']=service(AGENT+['mcp'],work,mcp)
    args.out.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
