"""Check native multi-target shading, filtered shadow comparison and lens sampling.

Run py -B Tests/native_checks.py in the project folder. Add --legacy PATH to
compare old and new native binaries on the same unchanged Pelagic scene.
This test uses its own generated scene. It never loads the current film.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "Scratch/NativeTest"
W, H = 320, 180
N = 16
BASE = """range 0 0
samples 0 0 1
track test -
target A half 0 0
target B unorm 0 0
target C rgb 0 0
target D z 0 0
target E half -2 -2
sampler pcf 1
program quad screen screen.cso
program pixel startPS start.cso
program pixel coverPS cover.cso
program pixel readPS read.cso
program pixel diskPS disk.cso
"""
GROUP = "group 0 0 fixed 0 test\n"
PASSES = """pass A+B+C D clear quad startPS
pass A+B+C D write quad coverPS
pass display - clear quad readPS 0=A 1=B 2=C 3=D
"""
SOURCE = """
cbuffer Test : register(b0) {float4 camera[12];}
Texture2D<float4> one: register(t0);
Texture2D<float4> two: register(t1);
Texture2D<float4> three: register(t2);
Texture2D<float> shadow: register(t3);
SamplerComparisonState compareDepth: register(s1);

float4 screen(uint i:SV_VertexID):SV_Position {
    float2 xy = float2((i<<1)&2,i&2);
    return float4(xy * float2(2,-2) + float2(-1,1), 0.0, 1.0);
}
struct Layers {
    float4 a: SV_Target0;
    float4 b: SV_Target1;
    float4 c: SV_Target2;
    float z: SV_Depth;
};
Layers startPS(float4 p:SV_Position){
    Layers outp;
    outp.a = float4(.125,0,0,1);
    outp.b = float4(0,.375,0,1);
    outp.c = float4(0,0,.625,1);
    outp.z = p.x<160 ? .25 : .75;
    return outp;
}
Layers coverPS(float4 p:SV_Position){
    Layers outp;
    outp.a = float4(.875,0,0,1);
    outp.b = float4(0,.625,0,1);
    outp.c = float4(0,0,.375,1);
    outp.z = .5;
    return outp;
}
float4 readPS(float4 p:SV_Position):SV_Target{
    int3 at = int3(p.xy,0);
    // Force a half-texel mix across the depth step on the middle third.
    float u=p.y<60 ? .25 : p.y<120 ? .5 : .75;
    float vis=shadow.SampleCmpLevelZero(compareDepth,float2(u,.5),.375);
    return float4(one.Load(at).r,two.Load(at).g,three.Load(at).b,vis);
}
// Send a separate lens sample to each of 16 interleaved pixel columns.
float4 diskPS(float4 p:SV_Position):SV_Target{
    if ((uint(p.x)%16u) != uint(camera[0].x*16.0)) discard;
    float2 lens=camera[11].zw;
    return float4(.5+.5*lens,dot(lens,lens),1.);
}
"""
BAD = {
    "duplicate": ("A+B+B D", "", "duplicate target"),
    "dimension": ("A+B+E D", "", "size mismatch"),
    "color_alias": ("A+B+C D", " 6=C", "cannot sample and write"),
    "depth_alias": ("A+B+C D", " 6=D", "cannot sample and write"),
    "type": ("A+D -", "", "wrong target type"),
    "count": ("A+B+C+A+B+C+A+B+C D", "", "too many color targets"),
}


def expect(value, message):
    if not value:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def execute(args, folder, error=None):
    r = subprocess.run(args, cwd=folder, capture_output=True, timeout=120)
    message = r.stderr.decode(errors="replace")
    if error is not None:
        expect(r.returncode == 2 and error in message and not r.stdout,
               f"Expected rejection with '{error}', got {r.returncode}. {message}")
    elif r.returncode:
        raise RuntimeError(f"{args[0]} failed. {message}")
    return r.stdout, message


def frame(exe, scene, samples=1):
    data, _ = execute([exe, scene, "--batch", str(W), str(samples), "0"], scene.parent)
    return np.frombuffer(data, dtype=np.uint8).reshape(H, W, 4)


def check_targets(exe, scene):
    scene.write_text(BASE + GROUP + PASSES)
    pixels = frame(exe, scene)
    # The second draw fails the depth test on the left and passes on the right.
    expected = np.empty_like(pixels)
    expected[:, :W//2, :3] = [32, 96, 159]
    expected[:, W//2:, :3] = [223, 159, 96]
    expected[:60, :, 3] = 0
    expected[60:120, :, 3] = 128
    expected[120:, :, 3] = 255
    error = np.abs(expected.astype(np.int16) - pixels).max(axis=(0, 1))
    expect(error.max() <= 1, f"Attachment or depth comparison error {error}")
    return dict(pixels=W*H, formats=["half", "unorm", "rgb"], max_error_rgba=error.tolist(),
                left_rgb=pixels[0, 0, :3].tolist(), right_rgb=pixels[0, -1, :3].tolist(),
                filtered_shadow_8bit=pixels[[30, 90, 150], 0, 3].tolist())


def check_invalid(exe, scene):
    results = []
    for label, (targets, suffix, expected) in BAD.items():
        scene.write_text(BASE + GROUP + f"pass {targets} clear quad startPS{suffix}\n")
        execute([exe, scene, "--batch", str(W), "1", "0"], scene.parent, expected)
        results.append(label)
    return results


def check_lens(exe, scene):
    # The first track channel interpolates from 0 to 1 over the exposure.
    keys = b"".join(struct.pack("<f188x", t) for t in [0., .5, 1.])
    (scene.parent/"time.dat").write_bytes(keys)
    common = BASE.replace("track test -", "track test time.dat")
    passes = "group 0 0 sample 0 test\npass display - sum quad diskPS\n"
    order = {}
    for mode in ("legacy", "stratified"):
        scene.write_text(common + f"lens {mode}\n" + passes)
        data = frame(exe, scene, N)
        expect(np.all(data[:, :, 3] == 255), "A lens sample was skipped")
        cols = data[0, :N]
        expect(np.array_equal(data, np.tile(cols, (H, W//N, 1))), "Lens positions vary by pixel")
        xy = cols[:, :2].astype(float)*(2/255)-1
        radii = cols[:, 2].astype(float)/255
        expect(np.max(np.abs((xy**2).sum(axis=1) - radii)) < .015, "Lens radius mismatch")
        expect(np.max(np.abs(np.sort(radii) - (np.arange(N)+.5)/N)) < .003,
               "Uneven lens sampling")
        order[mode] = np.floor(radii*N).astype(int).tolist()
    expect(order["legacy"] == list(range(N)), "Legacy shutter order changed")
    expect(order["stratified"] != order["legacy"], "New lens sequence had no effect")
    return order


def legacy_compare(folder,engine):
    if not engine.isascii() or not engine.isalnum():
        raise ValueError("Expected the previous engine name without a path or extension.")
    scene = folder/"Scenes/Pelagic/main.scene"
    frames = [28, 300, 338, 356, 675]
    w, h, samples = 640, 360, 8
    before = digest(scene)
    results = {}
    for name in ("Soma.exe", "SomaAgent.exe"):
        outputs = []
        previous = folder/"Native"/(engine + name[len("Soma"):])
        for executable in (previous, ROOT/"Native"/name):
            cmd = [executable, scene, "--batch", str(w), str(samples), *map(str, frames)]
            data, _ = execute(cmd, OUT)
            outputs.append(np.frombuffer(data, np.uint8).reshape(len(frames), h, w, 4))
        delta = np.abs(outputs[0].astype(np.int16) - outputs[1])
        results[name] = dict(old_sha256=digest(previous), new_sha256=digest(ROOT/"Native"/name),
                             changed_pixels=(delta != 0).any(axis=3).sum(axis=(1, 2)).tolist(),
                             max_error_rgba=int(delta.max()))
        expect(not delta.any(), f"{name} changed a legacy frame. {results[name]}")
    expect(before == digest(scene), "Legacy scene changed")
    return dict(scene_sha256=before, frames=frames, samples=samples, size=[w,h], runs=results)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--legacy", type=Path, help="Previous Windows project containing the original Pelagic scene")
    args.add_argument("--legacy-engine", default="Soma", help="Previous executable name without .exe")
    opts = args.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    with TemporaryDirectory(dir=OUT) as folder:
        work = Path(folder)
        scene = work/"test.scene"
        scene.write_text(BASE)
        source = work/"test.hlsl"
        source.write_text(SOURCE)
        execute([sys.executable, "-B", ROOT/"Player/compile.py", scene, source], work)
        for name in ("Soma.exe", "SomaAgent.exe"):
            exe = ROOT/"Native"/name
            cap = json.loads(execute([exe, "--capabilities"], work)[0])
            report[name] = dict(sha256=digest(exe), version=cap["version"],
                                targets=check_targets(exe, scene), rejected=check_invalid(exe, scene),
                                radial_order=check_lens(exe, scene))
    if opts.legacy:
        report["legacy"] = legacy_compare(opts.legacy.resolve(), opts.legacy_engine)
    (OUT/"results.json").write_text(json.dumps(report, indent=2)+"\n")
    print("All native checks passed.", OUT/"results.json")


if __name__ == "__main__":
    main()

