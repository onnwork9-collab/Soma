"""Test the shared water and tilted lens shaders on a synthetic scene."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, json, subprocess, sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from Player.Camera.Focus import focal_plane
from Player.Materials import Medium

MEDIUM='0.069 0.041 0.038 42 0.049 0.061 0.068 0.58 0.011 0.046 0.071 1.07'
TEST="""range 0 0
samples 0 0 1
track test -
medium """+MEDIUM+"""
volume field 7 80
program compute fillCS fill.cso
program quad screenVS screen.cso
program pixel readPS read.cso
group 0 0 fixed 0 test
integrate field fillCS
pass display - write quad readPS 18=field
"""
SHADERS=r"""
#include "../../Player/Materials/Volume.hlsl"
float3 sySourceAt(float3 p,float3 r,float phase){return float3(.12,.45,.56);}
#include "../../Player/Materials/VolumeKernel.hlsl"
#include "../../Player/Camera/Focus.hlsl"
Texture3D<float4> field:register(t18);
SamplerState lin:register(s0);
[numthreads(8,8,1)]void fillCS(uint3 k:SV_DispatchThreadID){
    uint w,h,n;syGrid.GetDimensions(w,h,n);
    if(k.x<w&&k.y<h)syTraceColumn(k.xy,n,float3(0,0,0),float3(0,0,1),1.,float2(2.,4.),42.,.5);
}
float4 screenVS(uint k:SV_VertexID):SV_POSITION{
    float2 p=float2((k<<1)&2,k&2);
    return float4(p*float2(2,-2)+float2(-1,1),0.,1.);
}
float4 readPS(float4 p:SV_POSITION):SV_TARGET {
    float d=42.*(p.x-.5)/319.;
    if(p.y<90.){
        float3 color=syApplyVolume(field,lin,p.xy/float2(320.,180.),d,float3(.7,.35,.22));
        return float4(color,1.);
    }
    float2 slope=p.xy/float2(320.,90.)-float2(.5,1.5);
    float2 tilt=float2(.8,-.25), a=float2(.011,-.007);
    float dist=1.2;
    float z=dist/(1.+dot(tilt,slope));
    float2 xy=z*slope-a;
    float2 error=abs(syLensProject(xy,z,a,dist,tilt)/z-slope);
    float2 inv=abs(syLensRay(slope,a,dist,tilt)-xy/z);
    float z2=.37+2.*p.x/320.;
    float2 recovered=syLensProject(z2*syLensRay(slope,a,dist,tilt),z2,a,dist,tilt)/z2;
    return float4(float3(max(error.x,error.y),max(inv.x,inv.y),length(recovered-slope))*10000.,1.);
}
"""
BAD=[('0.58','1.1','invalid medium'),('0.069','-0.1','invalid medium'),('1.07','1.07 0','extra medium'),
     ('7 80','0 80','expected volume'),('7 80','7 257','expected volume'),
     ('field fillCS','field fillCS 0=field','invalid volume source'),
     ('integrate field','integrate display','integrate needs')]

def run(exe,path):
    cmd=[exe,path,'--batch','320','1','0']
    result={}
    for name,rates in [('normal',MEDIUM),('clear','0 0 0 42 0 0 0 0 0 0 0 0'),('veil_only','0 0 0 42 0.049 0.061 0.068 0 0 0 0 0')]:
        path.write_text(TEST.replace(MEDIUM,rates))
        native=subprocess.run(cmd,capture_output=True,check=True)
        pix=np.frombuffer(native.stdout,np.uint8).reshape(180,320,4)
        assert np.all(pix[:,:,3]==255)
        settings=np.array(list(map(float,rates.split())))
        d=np.linspace(0,42,320)[:,None]
        wet=d-np.clip(d-2,0,2)
        ref=np.array([.7,.35,.22])*np.exp(-settings[:3]*wet)+np.array([.12,.45,.56])*(1-np.exp(-settings[4:7]*wet))
        delta=np.abs(pix[:90,:,:3].astype(float)-np.rint(255*ref))
        maximum=int(delta.max())
        assert maximum<=2,(name,maximum,np.argmax(delta))
        # The GPU encodes slope error with a gain of 10,000 into 8 bits.
        bound=(pix[90:,:,:3].max(axis=(0,1)).astype(float)+.5)/(255*10000)
        assert np.all(bound<1.e-6),bound
        result[name]=dict(depths=len(wet),max_error_code=maximum,mean_error_code=float(delta.mean()),
                          max_slope_error_upper_bounds=bound.tolist())
    for src,dst,msg in BAD:
        path.write_text(TEST.replace(src,dst))
        p=subprocess.run(cmd,capture_output=True)
        assert p.returncode==2 and not p.stdout and msg in p.stderr.decode(errors="replace"),p.stderr
    result['rejected_invalid_scenes']=len(BAD)
    return result

if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('--out',type=Path,default=ROOT/'Scratch')
    opts=arg.parse_args()
    opts.out.mkdir(parents=True,exist_ok=True)
    (ROOT/'Scratch').mkdir(exist_ok=True)
    assert Medium.declaration(Medium.read(MEDIUM.split()))=='medium '+MEDIUM
    pts=np.array([[-.4,.1,1.9],[.32,.16,1.2]])
    distance,tilt=focal_plane(*pts,damping=0.)
    assert np.max(np.abs(pts[:,:2]@tilt+pts[:,2]-distance))<1e-9
    report={'air_gap_m':[2.,4.],'range_m':42.,'planes':80,'tilt_cases_per_run':320*90,
            'slope_tests':['focus_projection','focus_ray','projection_at_arbitrary_depth']}
    with TemporaryDirectory(dir=ROOT/'Scratch') as tmp:
        f=Path(tmp)
        scene=f/'test.scene'
        src=f/'test.hlsl'
        src.write_text(SHADERS)
        scene.write_text(TEST)
        subprocess.run([sys.executable,'-B',ROOT/'Player/compile.py',scene,src],check=True)
        for name in ('Soma.exe','SomaAgent.exe'):
            report[name]=run(ROOT/'Native'/name,scene)
    (opts.out/'Optics.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report['Soma.exe']))
