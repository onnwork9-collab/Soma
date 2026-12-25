"""Generate tiny GLB inputs and check actual Studio pixels through the public CLI."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Tools.glb import import_glb
from Tools.objmesh import load as load_obj


def require(ok, why):
    if not ok:
        raise AssertionError(why)


def panel(file, alpha='OPAQUE', skin=False, motion=False, maps=True, mutate=None):
    """One counter-clockwise XY panel. Top row red and green. Lower left alpha zero."""
    doc = dict(asset=dict(version='2.0'), scene=0, scenes=[dict(nodes=[0])],
               nodes=[dict(mesh=0, name='Panel', translation=[.25, 0., 0.])],
               accessors=[], bufferViews=[], buffers=[])
    data = bytearray()

    def view(blob):
        data.extend(b'\0'*(-len(data) % 4))
        doc['bufferViews'].append(dict(buffer=0, byteOffset=len(data), byteLength=len(blob)))
        data.extend(blob)
        return len(doc['bufferViews'])-1

    def attr(seq, kind, dtype='<f4', norm=False):
        a = np.array(seq, dtype=dtype)
        item = dict(bufferView=view(a.tobytes()), type=kind, count=len(a),
                    componentType={'<f4': 5126, '<u2': 5123, 'u1': 5121}[dtype])
        if norm:
            item['normalized'] = True
        if kind in ('VEC3', 'SCALAR'):
            item.update(min=a.reshape(len(a), -1).min(0).tolist(), max=a.reshape(len(a), -1).max(0).tolist())
        doc['accessors'].append(item)
        return len(doc['accessors'])-1

    attrs = dict(POSITION=attr([[-1, -1, 0], [1,-1,0], [1,1,0], [-1,1,0]], 'VEC3'),
                 NORMAL=attr([[0, 0, 1]]*4, 'VEC3'),
                 TEXCOORD_0=attr([[0,1], [1,1], [1,0], [0,0]], 'VEC2'),
                 COLOR_0=attr([[255,240,255,255]]*4, 'VEC4', 'u1', True))
    prim = dict(attributes=attrs, indices=attr([0,1,2,2,3,0], 'SCALAR', '<u2'), material=0)
    doc['meshes'] = [dict(primitives=[prim])]
    pbr = dict(baseColorFactor=[1.,1.,1.,.5 if alpha == 'BLEND' else 1.], metallicFactor=.58, roughnessFactor=.75)
    material = dict(pbrMetallicRoughness=pbr, alphaMode=alpha)
    doc['materials'] = [material]
    if maps:
        doc.update(images=[], textures=[])
        def texture(a, suffix='.png'):
            encoded, raw = cv2.imencode(suffix, a)
            require(encoded, 'Encoding failed')
            idx = len(doc['images'])
            doc['images'].append(dict(mimeType='image/png' if suffix=='.png' else 'image/jpeg',
                                      bufferView=view(raw.tobytes())))
            doc['textures'].append(dict(source=idx))
            return dict(index=idx)

        rgba = np.zeros((64, 64, 4), 'u1')
        rgba[:32,:32] = [9, 13, 250, 255]
        rgba[:32,32:] = [10, 248, 12, 255]
        rgba[32:,:32] = [240, 12, 23, 0]
        rgba[32:,32:] = [14, 210, 255, 255]
        pbr['baseColorTexture'] = texture(rgba)
        mr = np.full((16, 32, 3), [220, 155, 255], 'u1')
        mr[:,16:] = [12, 24, 255]
        pbr['metallicRoughnessTexture'] = texture(mr,'.jpg')
        material['normalTexture'] = texture(np.full((16, 16, 3), [255,128,128], 'u1'))
        material['occlusionTexture'] = pbr['metallicRoughnessTexture']
        material['emissiveTexture'] = pbr['baseColorTexture']
        material['emissiveFactor'] = [.02,.02,.02]
    animated_node = 0
    if skin:
        attrs.update(JOINTS_0=attr([[0]*4]*4, 'VEC4', 'u1'),
                     WEIGHTS_0=attr([[255,0,0,0]]*4, 'VEC4', 'u1', True))
        doc['nodes'][0] = dict(mesh=0, name='Panel', skin=0)
        doc['nodes'].append(dict(name='Pivot'))
        doc['scenes'][0]['nodes'].append(1)
        doc['skins'] = [dict(joints=[1])]
        animated_node = 1
    if motion:
        sampler = dict(input=attr([0.,1.], 'SCALAR'), output=attr([[0,0,0],[.5,0,0]], 'VEC3'))
        channel = dict(sampler=0, target=dict(node=animated_node, path='translation'))
        doc['animations'] = [dict(samplers=[sampler], channels=[channel])]
    doc['buffers'].append(dict(byteLength=len(data)))
    if mutate:
        mutate(doc)
    js = json.dumps(doc,separators=(',',':')).encode()
    js += b' '*(-len(js)%4)
    data += b'\0'*(-len(data)%4)
    file.write_bytes(struct.pack('<4sIII4s', b'glTF',2,28+len(js)+len(data),len(js),b'JSON') +
                     js + struct.pack('<I4s',len(data),b'BIN\0') + data)


def transformed(doc):
    ext = 'KHR_texture_transform'
    doc['extensionsUsed'] = doc['extensionsRequired'] = [ext, 'KHR_materials_unlit']
    mat = doc['materials'][0]
    mat['extensions'] = {'KHR_materials_unlit':{}}
    base = mat['pbrMetallicRoughness']['baseColorTexture']
    base['extensions'] = {ext:dict(scale=[-1.,1.], offset=[1.,0.])}
    doc['samplers'] = [dict(wrapS=33071, wrapT=33648)]
    doc['textures'][0]['sampler'] = 0


def cpu(tmp):
    path = tmp/'simple.glb'
    panel(path, maps=False)
    result = import_glb(path, tmp/'plain')
    require(result['joints']==1 and result['materials']['images']==0, result)
    with np.load(result['mesh'],allow_pickle=False) as f:
        np.testing.assert_allclose(f['vertices'][:,0],[-.75,1.25,1.25,-.75])
        np.testing.assert_allclose(f['weights'][:,0], 1.)
        np.testing.assert_allclose(f['vertices'][:,9],240/255)
    panel(path, motion=True)
    result = import_glb(path, tmp/'motion')
    require(result['frames']==25 and result['materials']['images']==3, result)
    track = json.loads(Path(result['clip']).read_text())['tracks']['Panel']
    np.testing.assert_allclose([track[0][4], track[-1][4]],[-.25,.25])
    rows = np.fromfile(tmp/'motion/materials.f32', '<f4').reshape(19,4)
    np.testing.assert_allclose(rows[1,:2],[.75,.58])
    require(np.all(rows[[4,7,10,13,16],2:]>0), 'Missing atlas entries')
    def extra(doc):
        doc['nodes'].append(dict(mesh=0,name='Prop',translation=[1.,2.,3.]))
        doc['scenes'][0]['nodes'].append(2)
    panel(path, skin=True, motion=True, mutate=extra)
    result = import_glb(path,tmp/'mixed')
    require(result['joints']==2 and result['vertices']==8, result)
    with np.load(result['mesh'],allow_pickle=False) as f:
        np.testing.assert_array_equal(f['joints'][:,0],[0]*4+[1]*4)
        np.testing.assert_allclose(f['vertices'][4:,:3]-f['vertices'][:4,:3],[[1,2,3]]*4)
    panel(path, mutate=transformed)
    import_glb(path,tmp/'transform')
    rows = np.fromfile(tmp/'transform/materials.f32','<f4').reshape(19,4)
    np.testing.assert_allclose(rows[5],[-1,0,0,1])
    np.testing.assert_allclose(rows[6],[1,0,1,2])
    notes = []
    vertex, idx = load_obj(['mtllib ignored.mtl','v 0 0 0 255 0 0','v 1 0 0 0 1 0','v 1 1 0 0 0 1',
                            'vt .25 .75','f -3/1 -2/1 -1/1'],warnings=notes)
    require(idx==[0,1,2] and len(notes)==1, 'OBJ indexing or external material warning failed')
    np.testing.assert_allclose(np.array(vertex)[:,8:11],np.eye(3))
    np.testing.assert_allclose(np.array(vertex)[:,6:8],[[.25,.75]]*3)
    invalid = [
        (lambda d: d['images'][0].update(uri='external.png'), 'Embed PNG'),
        (lambda d: d['images'][0].update(bufferView=-1), 'buffer view'),
        (lambda d: d['bufferViews'][-1].update(byteLength=2**30), 'buffer view'),
        (lambda d: d['materials'][0].update(alphaMode='BAD'), 'alpha mode'),
        (lambda d: d['materials'][0]['normalTexture'].update(texCoord=1), 'UV set'),
        (lambda d: d.update(extensionsRequired=['NoCodec']), 'required extension'),
        (lambda d: d['materials'][0]['pbrMetallicRoughness'].update(metallicFactor=2), 'between'),
    ]
    for n, (change, reason) in enumerate(invalid):
        panel(path, mutate=change)
        try:
            import_glb(path,tmp/str(n))
        except ValueError as e:
            require(reason.lower() in str(e).lower(), str(e))
        else:
            raise AssertionError('Malformed input was accepted: '+reason)
    return dict(cpu=5, rejected=len(invalid))


def cli(tmp):
    inputs = tmp/'Inbox'
    inputs.mkdir()
    jobs = []
    def matte(doc):
        pbr = doc['materials'][0]['pbrMetallicRoughness']
        pbr.pop('metallicRoughnessTexture')
        pbr.update(roughnessFactor=1., metallicFactor=0.)

    for name in ['opaque','mask','blend','skin','plain','transform','matte','bend']:
        if name == 'bend':
            (inputs/'bend.obj').write_text('v -1 -1 0\nv 1 -1 0\nv 1 1 0\nv -1 1 0\nf 1 2 3 4\n')
        else:
            panel(inputs/(name+'.glb'), name.upper() if name in ('mask','blend') else 'OPAQUE',
                  skin=name=='skin', motion=name=='skin', maps=name!='plain',
                  mutate={'transform':transformed,'matte':matte}.get(name))
        jobs.append(dict(id=name, op='import', file=name+('.obj' if name=='bend' else '.glb')))
        if name == 'bend':
            continue
        scene = '@'+name
        opts = dict(scene=scene, width=480,height=270,frames=[0,24] if name=='skin' else [0])
        jobs.extend([dict(id=name+'_rgb',op='preview',samples=8,**opts),
                     dict(id=name+'_mask',op='measure',**opts)])
    jobs += [dict(id='check',op='inspect',scene='@mask'),
             dict(id='again',op='import',file='mask.glb')]
    seq = tmp/'jobs.json'
    seq.write_text(json.dumps(jobs),encoding='utf8')
    cmd = [sys.executable,'-B',ROOT/'agent.py','run',seq,'--out',tmp/'Session','--inbox',inputs]
    run = subprocess.run(cmd,capture_output=True,text=True,timeout=150,cwd=ROOT)
    if run.returncode:
        raise AssertionError((run.stdout+run.stderr)[-1500:])
    items = [json.loads(line) for line in run.stdout.splitlines()]
    require(len(items)==len(jobs) and all(item['ok'] for item in items),run.stdout[-1400:])
    r = {item['id']:item for item in items}
    require(r['bend']['last']==71 and r['skin']['last']==24 and r['plain']['last']==0,'Unexpected clip duration')
    require(r['again']['cached'] and r['again']['scene']==r['mask']['scene'],'Import cache miss')
    require(r['check']['direction']['supported'],r['check']['direction'])
    require(any('coverage' in w for w in r['blend']['warnings']),r['blend'])
    coverage = {name:r[name+'_mask']['frames'][0]['fraction'] for name in ('opaque','mask','blend','plain')}
    require(coverage['opaque']>.15 and abs(coverage['opaque']-coverage['plain'])<.001,coverage)
    require(.70 < coverage['mask']/coverage['opaque'] < .80,coverage)
    require(.32 < coverage['blend']/coverage['opaque'] < .43,coverage)
    skin = r['skin_rgb']['frames']
    require(skin[0]['sha256']!=skin[1]['sha256'],'Skin pose did not change')
    bounds = r['skin_mask']['frames']
    require(bounds[1]['bounds'][0]-bounds[0]['bounds'][0]>.07,bounds)

    def image(name):
        path = r[name+'_rgb']['image']
        return cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_COLOR).astype(float)
    opaque, mask = image('opaque'), image('mask')
    # BGR channels. Samples are inside each quadrant, away from seams.
    for y,x,c in [(86,190,2),(86,290,1),(186,190,0)]:
        patch = opaque[y-5:y+5,x-5:x+5].mean((0,1))
        require(patch[c]>130 and patch[c]>max(np.delete(patch,c))+50,patch)
    require((opaque[185,190]-mask[185,190])[0]>70,'Alpha hole missing')
    require(np.max(abs(opaque[86,190]-mask[86,190]))<3,'Mask changed opaque texels')
    flipped = image('transform')
    require(flipped[86,190,1]>200 and flipped[86,290,2]>200,'UV transform did not flip the color map')
    difference = np.mean(abs(opaque[58:210,161:320]-image('matte')[58:210,161:320]))
    require(difference>1.,'Material maps and factors did not affect the rendered panel.')
    return dict(cli=len(jobs), coverage=coverage, sample=r['mask_rgb']['image'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cpu',action='store_true',help='Check input conversion only.')
    parser.add_argument('--out',type=Path,help='Retain generated assets and previews in a new folder.')
    args = parser.parse_args()

    def run(tmp):
        result = cpu(tmp)
        if not args.cpu:
            result.update(cli(tmp))
            if args.out is None:
                del result['sample']
        print(json.dumps(result,indent=2))

    if args.out is None:
        with tempfile.TemporaryDirectory(prefix='soma-material-') as temp:
            run(Path(temp))
    else:
        args.out.mkdir(parents=True,exist_ok=False)
        run(args.out.resolve())


if __name__ == '__main__':
    main()
