"""Measure synchronous Aurora draw times. Excludes loading, PNG writes and video encoding."""
import argparse,json,subprocess as sp,statistics
from pathlib import Path
root=Path(__file__).resolve().parents[1]
exe=root/'Native/Soma.exe'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--width',type=int,default=1920)
    parser.add_argument('--samples',type=int,default=24)
    args=parser.parse_args()
    def run(*values):
        return sp.check_output([exe,*values],cwd=root,timeout=300).decode('utf8')
    frames=['0','24','48','72']
    output=run('Scenes/Aurora/main.scene','--bench',str(args.width),str(args.samples),*frames)
    rows=[line.split(',') for line in output.splitlines()]
    if [(f,i) for f,i,t in rows]!=[(f,str(i)) for f in frames for i in range(3)]:
        raise RuntimeError('Missing timing rows.')
    values=[float(t) for f,i,t in rows]
    print(json.dumps(dict(device=json.loads(run('--device')),version=run('--version').strip(),
                          resolution=[args.width,args.width*9//16],samples=args.samples,
                          frame_numbers=list(map(int,frames)),warmups_per_frame=2,draw_times_ms=values,
                          median_ms=round(statistics.median(values),4)),indent=2))

if __name__=='__main__':main()
