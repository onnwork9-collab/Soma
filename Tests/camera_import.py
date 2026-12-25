"""Exercise Studio edits, native frames, depth masks and comparison without FFmpeg."""
import argparse
from contextlib import closing
import json
from math import cos, sin, tau
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import soma
from Agent.service import Controller
from Agent import direct
from Agent.look import studio


def require(condition, details):
    if not condition:
        raise AssertionError(details)


def vessel(file):
    """Small fluted mesh. Its facets help detect changes to light direction."""
    rings = [(-1, .33), (-.9, .40), (-.62, .53), (-.31, .57), (.15, .49),
             (.48, .24), (.70, .21), (.88, .33), (.98, .37), (1., .32),
             (.97, .27), (.85, .23), (.69, .15), (.46, .18)]
    lines, faces = [], []
    count = 32
    for j, (y, r) in enumerate(rings):
        for i in range(count):
            theta = tau*i/count + .27*y
            radius = r*(1. + .063*cos(i*tau/4))
            lines.append(f"v {radius*cos(theta):.6f} {y} {radius*sin(theta):.6f}")
            if j:
                a, b = (j-1)*count+i+1, (j-1)*count+(i+1)%count+1
                faces.append(f"f {a} {a+count} {b+count} {b}")
    file.write_text("\n".join(lines+faces)+"\n", encoding="ascii")


def decode(image):
    pixels = cv2.imdecode(np.fromfile(image, np.uint8), cv2.IMREAD_COLOR)
    require(pixels is not None, f"Cannot read {image}")
    return pixels


def verify_adapter(folder, tmp):
    # Simulate an install whose compiler emits different bytes. It must match a
    # fresh build of the installed source even when the release digests differ.
    placeholder = {fn: "0"*64 for fn in studio.STAGES}
    with patch.dict(direct._CATALOG['studio'], original=placeholder):
        require(direct.profile(folder)['supported'], "Local shader recognition failed.")
    sources = direct._CATALOG["studio"]["sources"].copy()
    sources["Tools/direction.hlsl"] = "0"*64
    try:
        studio.local_programs(sources)
    except ValueError:
        pass
    else:
        raise AssertionError("Modified Studio sources should fail verification.")
    test = tmp/"invalid"
    test.mkdir()
    for name in ("main.scene", "camera.dat"):
        shutil.copyfile(folder/name,test/name)
    shutil.copytree(folder/"GPU",test/"GPU")
    (test/"GPU/filmPS.cso").write_bytes(b"Invalid shader")
    require(not direct.profile(test)['supported'], "An unknown shader passed verification.")


def run(session, tmp, out):
    def request(op, **kwargs):
        reply = session.request(dict(op=op, **kwargs))
        require(reply["ok"], reply)
        return reply

    take = request("import", file="Vessel.obj")
    base = take["scene"]
    profile = request("inspect",scene=base)["direction"]
    controls = {"pan_x","pan_y","zoom","key","fill","key_yaw","exposure","warmth"}
    require(profile["supported"] and profile["kind"]=="studio", profile)
    require(set(profile["controls"]) == controls, profile)
    with patch.object(direct,"_CATALOG",{"studio":direct._CATALOG["studio"]}):
        fields = direct.schema()["properties"]
        require(set(fields)==controls|{"keyframes"}, fields)
        keyed = fields["keyframes"]["items"]["properties"]
        require(set(keyed)==controls|{"frame"}, keyed)
    folder = session.lib.get(base).folder
    original = studio.digest(folder/"camera.dat")
    verify_adapter(folder,tmp)
    for bad in ({"focus": 1.}, {"zoom":0.}, {"keyframes":[{"frame":1,"key":1},{"frame":0,"key":2}]}):
        reply = session.request(dict(op="edit", scene=base, look=bad))
        require(not reply["ok"] and reply["error"]["code"]=="invalid_input", reply)

    dims = dict(width=480, height=270)
    first, last = take["first"], take["last"]
    require(last-first >= 8, take)
    frames = [first, (first+last)//2, last]

    def edit(source=base, **look):
        return request("edit",scene=source,look=look)["scene"]

    def picture(asset):
        preview = request("preview",scene=asset,frames=[first],samples=4,**dims)
        return decode(preview["image"])

    def geometry(asset):
        mask = request("measure",scene=asset,frames=[first],**dims)["summary"]
        require(mask['touching']==0 and mask['missing']==0, mask)
        x,y,u,v = mask["union"]
        return np.array([(x+u)/2,(y+v)/2,u-x,v-y])

    animated = edit(keyframes=[{"frame":first,"exposure":0.},{"frame":first+8,"exposure":1.}])
    data = np.fromfile(session.lib.get(animated).folder/"camera.dat", "<f4").reshape(-1,3,48)
    np.testing.assert_allclose(data[:9,1,30],np.linspace(0.,1.,9),atol=1e-6)
    require(data[4,0,30] < .5 < data[4,2,30], "Shutter samples do not follow the exposure curve.")

    before = geometry(base)
    shift = geometry(edit(pan_x=.075,pan_y=.05))[:2]-before[:2]
    scale = geometry(edit(zoom=1.08))[2:]/before[2:]
    np.testing.assert_allclose(shift,[.075,.05],atol=.008)
    np.testing.assert_allclose(scale,[1.08,1.08],atol=.03)
    scores = {}
    image = picture(base)
    for attr,amount in {"key":.25,"fill":.25,"exposure":.65,"warmth":.9,"key_yaw":75.}.items():
        after = picture(edit(**{attr:amount}))
        score = float(cv2.absdiff(image,after).mean())
        require(score>.05, f"No visible change to {attr} (RGB mean difference {score}).")
        if attr == "exposure":
            require(after.mean() > image.mean(),"Positive exposure should brighten the image.")
        if attr == "warmth":
            require(after[:,:,2].mean()>image[:,:,2].mean() and
                    after[:,:,0].mean()<image[:,:,0].mean(),"Warmth should increase red and reduce blue.")
        scores[attr] = round(score,4)
    clipped = edit(zoom=2.,pan_x=.14,pan_y=.1)
    fit = request("fit",scene=clipped,frames=frames,margin=.08,fill=True,**dims)
    require(fit["changed"] and fit["verified"] and not fit["before"]["meets_margin"]
            and fit["after"]["meets_margin"] and fit["after"]["checked"]==3,fit)
    corrected = edit(fit["scene"],key_yaw=65.,exposure=.45,fill=.72,warmth=.62)
    compare = request("compare",scene=base,other=corrected,frame=first,samples=4,**dims)
    pair = decode(compare["image"])
    require(compare["left"]==base and compare["right"]==corrected,compare)
    np.testing.assert_array_equal(pair,np.concatenate([image,picture(corrected)],axis=1))
    require(compare["difference"]["mae"]>.05,compare)
    require(original == studio.digest(folder/"camera.dat"),"An edit changed the original camera.")
    shutil.copyfile(compare["image"],out/"comparison.png")
    assets, demos = {}, {}
    if (session.lib.inbox/"Aurora.glb").is_file():
        assets["imported"] = request("import",file="Aurora.glb")["scene"]
    if (ROOT/"Scenes/Aurora/main.scene").is_file():
        assets["bundled"] = "Aurora"
    for origin,asset in assets.items():
        entry = request("inspect",scene=asset)
        require(entry["direction"]["kind"]=="studio",entry["direction"])
        start,end = entry["first"],entry["last"]
        ids = sorted({start,(start+end)//2,end})
        closeup = edit(asset,zoom=1.68,pan_x=.08,key_yaw=82.,warmth=.42)
        aligned = request("fit",scene=closeup,frames=ids,margin=.08,fill=True,**dims)
        require(aligned["verified"] and aligned["after"]["meets_margin"],aligned)
        comparison = request("compare",scene=asset,other=aligned["scene"],frame=ids[0],samples=4,**dims)
        require(comparison["difference"]["mae"]>.05,comparison)
        shutil.copyfile(comparison["image"],out/f"{origin}.png")
        demos[origin] = dict(frames=ids,minimum_margin=aligned["after"]["min_margin"],
                             comparison=comparison["difference"])
    return dict(device=soma.device_mode(),controls=sorted(controls),frames=frames,pan=shift.tolist(),zoom=scale.tolist(),
                rgb_mean_difference=scores,minimum_margin=fit["after"]["min_margin"],
                comparison=compare["difference"],demos=demos,ffmpeg=False,compiler_fallback="simulated")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,default=ROOT/"Scratch/CameraStudy")
    out = cli.parse_args().out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    system = Path(os.environ["SystemRoot"])
    path = os.pathsep.join([str(system/"System32"),str(system)])
    with tempfile.TemporaryDirectory(dir=out,prefix="test_") as name:
        tmp = Path(name)
        inbox = tmp/"Inbox"
        inbox.mkdir()
        vessel(inbox/"Vessel.obj")
        demo = ROOT/"Examples/Aurora.glb"
        if demo.is_file():
            shutil.copyfile(demo,inbox/demo.name)
        with patch.dict(os.environ,PATH=path,TMP=name,TEMP=name):
            require(not shutil.which("ffmpeg") and not shutil.which("ffprobe"),"Remove FFmpeg from the test PATH.")
            with closing(Controller(tmp/"Work",inbox)) as session:
                result = run(session,tmp,out)
    report = json.dumps(result,indent=2)
    (out/"report.json").write_text(report+"\n",encoding="utf8")
    print(report)


if __name__ == "__main__":
    main()
