"""Three synthetic test files with the same twelve triangles."""
import json,struct
import cv2
import numpy as np

def build_assets(box):
    box.mkdir(exist_ok=True)
    vertices=np.array([[-.6,-.9,-.32],[.6,-.9,-.32],[.6,.9,-.32],[-.6,.9,-.32],[-.6,-.9,.32],[.6,-.9,.32],[.6,.9,.32],[-.6,.9,.32]],'<f4')
    indices=np.array([0,2,1,0,3,2,4,5,6,4,6,7,0,4,7,0,7,3,1,2,6,1,6,5,3,7,6,3,6,2,0,1,5,0,5,4],'<u2')
    (box/'block.obj').write_text(''.join('v %g %g %g\n'%tuple(row) for row in vertices)+''.join('f %d %d %d\n'%tuple(row) for row in (indices.reshape(-1,3)+1)))
    data=bytearray()
    doc=dict(asset=dict(version="2.0"),scene=0,scenes=[dict(nodes=[0,1])],nodes=[dict(name="Block",mesh=0,skin=0),dict(name="Pivot")],skins=[dict(joints=[1])],bufferViews=[],accessors=[])
    def view(payload):
        while len(data)%4:data.append(0)
        doc['bufferViews'].append(dict(buffer=0,byteOffset=len(data),byteLength=len(payload)))
        data.extend(payload)
        return len(doc['bufferViews'])-1
    def acc(a,t,c,**extra):
        doc['accessors'].append(dict(bufferView=view(a.tobytes()),componentType=c,type=t,count=len(a),**extra))
        return len(doc['accessors'])-1
    attrs={'POSITION':acc(vertices,'VEC3',5126,min=vertices.min(axis=0).tolist(),max=vertices.max(axis=0).tolist()),
       'TEXCOORD_0':acc(np.tile(np.array([[0,0],[1,0],[1,1],[0,1]],'<f4'),(2,1)),'VEC2',5126),
       'JOINTS_0':acc(np.zeros((8,4),'u1'),'VEC4',5121),
       'WEIGHTS_0':acc(np.tile(np.array([[1.,0.,0.,0.]],'<f4'),(8,1)),'VEC4',5126)}
    doc['meshes']=[dict(primitives=[dict(attributes=attrs,indices=acc(indices,'SCALAR',5123),material=0)])]
    doc['textures']=[dict(source=0)]
    doc['images']=[dict(bufferView=view(cv2.imencode('.png',np.array([[[240,42,7,255],[5,55,230,125]],[[140,5,5,100],[45,218,8,255]]],np.uint8))[1].tobytes()),mimeType='image/png')]
    doc['materials']=[dict(pbrMetallicRoughness=dict(baseColorTexture=dict(index=0),metallicFactor=0),alphaMode="BLEND")]
    doc['buffers']=[dict(byteLength=len(data))]
    while len(data)%4:data.append(0)
    def store(name):
        body=json.dumps(doc,separators=(',',':')).encode()
        body+=b' '*(-len(body)%4)
        (box/name).write_bytes(struct.pack('<4sII',b'glTF',2,28+len(body)+len(data))+struct.pack('<I4s',len(body),b'JSON')+body+struct.pack('<I4s',len(data),b'BIN\0')+data)
    store("rigged.glb")
    del attrs['JOINTS_0'],attrs['WEIGHTS_0'],doc['skins'],doc['nodes'][0]['skin']
    store("static.glb")

