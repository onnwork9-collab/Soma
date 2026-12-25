"""Rebuild declared products after an input change. No source paths are read from the cache."""
from dataclasses import dataclass
from pathlib import Path
import hashlib, json, os, sys, subprocess, tempfile

@dataclass(frozen=True)
class Step:
    name: str
    folder: Path
    args: tuple
    sources: tuple
    products: tuple

def digest(file):
    if not file.is_file():
        return None
    with file.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

class Plan:
    def __init__(self,root,record):
        self.root=Path(root).resolve()
        self.record=self.root/record
        self.steps=[]
        self.claimed=set()

    def add(self,name,folder,args,sources,products):
        def clean(paths):
            files={Path(p).resolve().relative_to(self.root).as_posix() for p in paths}
            return tuple(sorted(files))
        ins,outs=clean(sources),clean(products)
        if not outs or self.claimed.intersection(outs) or any(x.name==name for x in self.steps):
            raise ValueError('Duplicate step, duplicate output or missing output declaration for '+name)
        self.steps.append(Step(name,Path(folder).resolve().relative_to(self.root),tuple(args),ins,outs))
        self.claimed.update(outs)

    def state(self,step):
        key=[step.folder.as_posix(),*step.args]
        return dict(command=key,inputs={p:digest(self.root/p) for p in step.sources},
                    outputs={p:digest(self.root/p) for p in step.products})

    def plan(self,force=False):
        old={}
        if self.record.is_file() and not force:
            old=json.loads(self.record.read_text(encoding='utf8'))
        pending={}
        affected=set()
        for step in self.steps:
            now=self.state(step)
            prev=old.get(step.name,{})
            reasons=[]
            if prev.get('command')!=now['command']:
                reasons.append('new step or command')
            for group in ('inputs','outputs'):
                a,b=prev.get(group,{}),now[group]
                reasons.extend(k for k in sorted(a.keys()|b.keys()) if k in affected or not b.get(k) or a.get(k)!=b.get(k))
            if reasons:
                pending[step.name]=list(dict.fromkeys(reasons))
                affected.update(step.products)
        return pending

    def execute(self,force=False):
        pending=self.plan(force)
        if not pending:return []
        record={}
        for step in self.steps:
            if step.name in pending:
                print('Build',step.name,flush=True)
                before=self.state(step)['inputs']
                if None in before.values():raise FileNotFoundError([k for k,v in before.items() if not v])
                subprocess.run([sys.executable,'-B',*step.args],cwd=self.root/step.folder,check=True)
                if before!=self.state(step)['inputs']:
                    raise RuntimeError('Source changed during build of '+step.name)
            record[step.name]=self.state(step)
            if None in record[step.name]['outputs'].values():
                raise FileNotFoundError('Incomplete output for '+step.name)
        if any(record[s.name]!=self.state(s) for s in self.steps):
            raise RuntimeError('A product or input changed before the end of the build.')
        self.record.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile('w',dir=self.record.parent,encoding='utf8',delete=False) as f:
            temp=Path(f.name)
            json.dump(record,f,indent=2,sort_keys=True)
            f.write('\n')
        try:
            os.replace(temp,self.record)
        finally:
            temp.unlink(missing_ok=True)
        return list(pending)
