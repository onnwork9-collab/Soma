"""Read back the 16 expression channels from both shader stages in a tiny D3D11 scene.

Run py -3.11 -B Tests/expression_native.py. The shaders only need a single
full-screen triangle. This test never opens the film or its compiled shaders.
"""
import hashlib
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

import numpy as np
from scipy.interpolate import PchipInterpolator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'Tests'))
from native_checks import digest, execute, expect
from Player.Character.Expression import CHANNELS, encode

SCRATCH = ROOT/'Scratch/ExpressionNative'
RESULT = ROOT/'Proof/Expression-Native.json'
W, H = 320, 180
FIRST, LAST = 11, 16
FRAMES = LAST - FIRST + 1
ORDER = [16, 13, 11, 12, 14, 15, 13]  # Deliberately out of order. Revisit one pose.
NAMES = ('brow_inner_l','brow_inner_r','brow_outer_l','brow_outer_r',
         'lid_l','lid_r','cheek_l','cheek_r','corner_l','corner_r',
         'sneer_l','sneer_r','jaw','purse','press','chin')

DECL = 'expression 2 test.f32'
BASE = f"""range {FIRST} {LAST}
{DECL}
track sampleTime time.dat
mesh {FIRST} {LAST} triangle tri.bin
program vertex probeVS vs.cso
program pixel probePS ps.cso
"""
PASS = f"""group {FIRST} {LAST} sample 0 sampleTime
pass display - sum probeVS probePS triangle
"""

SHADER = """
#include "Expression.hlsl"
cbuffer TimeProbe : register(b0) {float4 control[12];};
struct Readback {
    float4 p:SV_Position;
    nointerpolation float4 a:TEXCOORD0;
    nointerpolation float4 b:TEXCOORD1;
    nointerpolation float4 c:TEXCOORD2;
    nointerpolation float4 d:TEXCOORD3;
};
Readback probeVS(float3 position:POSITION) {
    Readback o;
    o.p = float4(position,1.);
    o.a = float4(syInnerBrow, syOuterBrow);
    o.b = float4(syLid, syCheek);
    o.c = float4(syCorner, sySneer);
    o.d = float4(syJaw, syPurse, syPress, syChin);
    return o;
}
float selected(uint i, float4 a, float4 b, float4 c, float4 d) {
    float4 v = i < 4u ? a : i < 8u ? b : i < 12u ? c : d;
    return v[i % 4u];
}
float2 bytesFor(float x) {
    uint u = uint(round(65535. * x));
    return float2(u & 255u, u >> 8u) / 255.;
}
// A row selects the channel. A column selects one shutter sample.
// RG holds a 16-bit vertex reading. BA holds a separate pixel reading.
float4 probePS(Readback p):SV_Target {
    uint n = uint(round(1./control[10].w));
    if (uint(p.p.x)%n != uint(control[0].x*n)) discard;
    uint i = uint(p.p.y)%16u;
    float a = selected(i,p.a,p.b,p.c,p.d);
    float b = selected(i,float4(syInnerBrow,syOuterBrow),float4(syLid,syCheek),
                       float4(syCorner,sySneer),float4(syJaw,syPurse,syPress,syChin));
    return float4(bytesFor(a),bytesFor(b));
}
"""


def prepare(work):
    expect(tuple(CHANNELS) == NAMES, 'Python channel order changed.')
    source, scene = work/'test.hlsl', work/'probe.scene'
    binding = ROOT/'Player/Character/Expression.hlsl'
    (work/'Expression.hlsl').write_bytes(binding.read_bytes())
    source.write_text(SHADER)
    scene.write_text(BASE + PASS)
    execute([sys.executable, '-B', ROOT/'Player/compile.py', scene, source], work)
    vertex = np.zeros((3,12), '<f4')
    vertex[:, :2] = [[-1,-1],[-1,3],[3,-1]]
    tri = struct.pack('<2I', 3,3) + vertex.tobytes() + struct.pack('<3I',0,1,2)
    (work/'tri.bin').write_bytes(tri)
    clock = np.zeros((FRAMES,3,48), '<f4')
    clock[:,:,0] = [0, .5, 1]
    clock.tofile(work/'time.dat')
    # Every endpoint is unique. Inner samples cover unequal slopes, holds,
    # reversals and plateaus against the lower and upper physical limits.
    r = np.arange(16)
    poses = np.array([r/15, ((r*7+5)%16)/15, ((r*3+7)%16)/15,
                      ((r*5+1)%16)/15, ((r*11+3)%16)/15, 1-r/15], dtype='<f4')
    poses[1:5,:4] = [[.12,.9,1,0],[.33,.4,1,0],[.66,.31,.74,.55],[.78,.13,1,0]]
    encode(work/'test.f32', FRAMES, **dict(zip(NAMES, poses.T)))
    expect((work/'test.f32').read_bytes() == poses.tobytes(), 'Encoder changed the order.')
    return scene, poses


def check_exposure(exe, scene, data, n, shutter):
    scene.write_text(BASE + f'shutter {shutter}\n' + PASS)
    raw, log = execute([exe,scene,'--batch',str(W),str(n),*map(str,ORDER)], scene.parent)
    image = np.frombuffer(raw, np.uint8).reshape(len(ORDER), H, W, 4)
    tile = image[:, :16, :n]
    expect(np.array_equal(image, tile[:, np.arange(H) % 16][:,:,np.arange(W) % n]),
           'The repeated sample tiles disagree.')
    i = tile.astype(np.int32)
    vs = i[:,:,:,0] + 256*i[:,:,:,1]
    ps = i[:,:,:,2] + 256*i[:,:,:,3]
    expect(np.array_equal(vs,ps), 'Vertex and pixel shaders read different channels.')
    expect(np.array_equal(vs[1],vs[-1]), 'The repeated frame changed after random access.')

    # The reference uses SciPy's monotone cubic interpolator with one held
    # key at either end. The extra keys give zero velocity at each endpoint.
    origin = np.array(ORDER) - FIRST
    t = origin[:,None] + shutter*((np.arange(n)+.5)/n - .5)
    t = t.clip(0, FRAMES-1)
    ref = PchipInterpolator(np.arange(-1,FRAMES+1), np.pad(data, ((1,1),(0,0)), mode='edge'))
    expected = np.rint(65535*ref(t)).astype(np.int32).transpose(0,2,1)
    error = abs(vs-expected)
    expect(error.max() <= 1, f'Incorrect b2 weights, maximum 16-bit error {error.max()}.')
    low, high = data[np.floor(t).astype(int)], data[np.ceil(t).astype(int)]
    lo = np.rint(65535*np.minimum(low, high)).astype(np.int32).transpose(0,2,1)
    hi = np.rint(65535*np.maximum(low, high)).astype(np.int32).transpose(0,2,1)
    expect(np.all((lo <= vs) & (vs <= hi)), 'A channel moved beyond adjacent keys.')
    if n == 1:
        actual = np.stack([vs[ORDER.index(f), :, 0] for f in (FIRST,LAST)])
        endpoints = np.rint(data[[0,-1]].astype(float)*65535).astype(int)
        expect(np.array_equal(actual,endpoints), 'Wrong endpoint or channel order.')
    linear = low + (high-low)*(t-np.floor(t))[:,:,None]
    linear_error = abs(vs-np.rint(65535*linear).transpose(0,2,1))
    if shutter and n > 1:
        expect(linear_error.max() > 100, 'Test values cannot distinguish cubic from linear.')
    return dict(samples=n, shutter=shutter, readings_per_stage=int(vs.size),
                max_error_u16=int(error.max()), max_difference_from_linear_u16=int(linear_error.max()),
                vertex_equals_pixel=True, within_adjacent_keys=True, repeat_identical=True,
                gpu=log.splitlines()[0], output_sha256=hashlib.sha256(raw).hexdigest())


def reject_bad_inputs(exe, scene, data):
    path = scene.parent/'test.f32'
    original = data.tobytes()
    bad = {}
    for label, value in [('negative',-.01), ('above_one',1.01), ('nan',np.nan),
                         ('positive_infinity',np.inf), ('negative_infinity',-np.inf)]:
        changed = data.copy()
        changed[-1,-1] = value
        bad[label] = (BASE,changed.tobytes(),'expression weight')
    for label, payload in [('empty',b''), ('truncated',original[:-1]), ('trailing',original+b'x')]:
        bad[label] = (BASE,payload,'expression data')
    for label, declaration in [('wrong_slot','expression 1 test.f32'),('extra_word',DECL+' extra'),
                               ('missing_file_name','expression 2'),('missing_slot','expression test.f32'),
                               ('duplicate',DECL+'\n'+DECL)]:
        bad[label] = (BASE.replace(DECL,declaration),original,'expected one expression')
    bad['before_range'] = (DECL+'\n'+BASE.replace(DECL,''), original,'expected one expression')
    bad['second_range'] = (BASE+f'range {FIRST} {LAST}\n', original,'range after expression')
    bad['missing_file'] = (BASE.replace('test.f32','unknown.f32'), original,'expression data')
    for declaration, payload, reason in bad.values():
        path.write_bytes(payload)
        scene.write_text(declaration + PASS)
        execute([exe, scene, '--batch', str(W), '1', str(FIRST)], scene.parent, reason)
    path.write_bytes(original)
    return list(bad)


def main():
    SCRATCH.mkdir(exist_ok=True, parents=True)
    results = dict(width=W, height=H, first=FIRST, last=LAST, order=ORDER, channels=NAMES,
                   reference='SciPy PCHIP with held endpoints, 16-bit output per shader stage',
                   expression_header_sha256=digest(ROOT/'Player/Character/Expression.hlsl'), runs={})
    with TemporaryDirectory(dir=SCRATCH) as folder:
        scene, data = prepare(Path(folder))
        results['endpoint_codes_u16'] = np.rint(data[[0,-1]].astype(float)*65535).astype(int).tolist()
        for name in ('Soma.exe','SomaAgent.exe'):
            exe = ROOT/'Native'/name
            cap = json.loads(execute([exe,'--capabilities'],scene.parent)[0])
            expect((cap['expression_channels'],cap['expression_slot'])==(16,2), 'Inconsistent capabilities.')
            cases = [check_exposure(exe,scene,data,n,width) for n,width in ((1,1),(8,0),(16,.372),(16,1))]
            rejected = reject_bad_inputs(exe,scene,data)
            results['runs'][name] = dict(sha256=digest(exe), version=cap['version'], endpoint_order=True,
                                         exposures=cases, rejected=rejected)
            print(name, len(rejected), 'bad inputs rejected. Maximum 16-bit error',
                  max(case['max_error_u16'] for case in cases), flush=True)
        left, right = results['runs'].values()
        expect(left['exposures']==right['exposures'], 'The two native executables disagree.')
    results['identical_executables_output'] = True
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(results,indent=2)+'\n',encoding='utf8')
    print(RESULT)


if __name__ == '__main__':
    main()

