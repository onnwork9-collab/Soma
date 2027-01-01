"""CPU reference for a flat, white pane in Blender Cycles.

Run from the kit root on a command line.
blender -b --factory-startup -t 2 --python-exit-code 1 -P Tests/reference23.py -- --out Proof/Reference23
Optional --cases DIRECTORY loads uncovered.json, clear.json and opaque.json from the audit.
The default fixture repeats the geometry in the Beta 22 direct-only audit. Use a new output directory.
This is a direct-only measurement with zero indirect bounces. It uses linear RGB from EXR files, before display conversion.
The clear plate uses a transparent shader only for shadow rays. It assumes
normal incidence and applies Fresnel transmission once at each face. This is
an analytic approximation. It is not an independent physical caustics test.
"""
import argparse, json, math, sys
from pathlib import Path
import bpy
from mathutils import Vector
import numpy as np

def fixture(case):
    data = dict(camera=dict(eye=[0,1.8,4.8],target=[0,0,0],fov=23),
                world=dict(strength=0), lights=[dict(position=[0,4,0],power=48,radius=.08)],
                samples=64, bounces=0, objects=[dict(shape="plane",size=[40,40],
                material=dict(preset="matte",color="#cccccc"))])
    if case!="uncovered":
        data["objects"].append(dict(shape="box",size=[1.1,.02,1.1],position=[0,2,0],
            material=dict(preset="glass",color="#ffffff",ior=1.5,transmission=float(case=="clear"))))
    return data

def zup(v):
    return Vector((v[0],-v[2],v[1]))

def material(name, data):
    mat=bpy.data.materials.new(name)
    if bpy.app.version<(5,0,0):mat.use_nodes=True
    bs=mat.node_tree.nodes.get("Principled BSDF")
    colors=[]
    for c in bytes.fromhex(data['color'][1:]):
        x=c/255
        colors.append(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4)
    bs.inputs["Base Color"].default_value=(*colors,1)
    bs.inputs["Roughness"].default_value=.72 if data['preset']=='matte' else .035
    bs.inputs["IOR"].default_value=data.get('ior',1.5)
    bs.inputs["Transmission Weight"].default_value=data.get("transmission",0)
    if data.get("transmission")==1:
        # Planar white pane in air. Trace straight shadow rays and apply
        # normal-incidence Fresnel transmission once at each face.
        n=data["ior"]
        t=1-((n-1)/(n+1))**2
        nodes=mat.node_tree.nodes
        link=mat.node_tree.links.new
        mix=nodes.new("ShaderNodeMixShader")
        path=nodes.new("ShaderNodeLightPath")
        thin=nodes.new("ShaderNodeBsdfTransparent")
        thin.inputs["Color"].default_value=(t,t,t,1.)
        link(path.outputs["Is Shadow Ray"],mix.inputs[0])
        link(bs.outputs[0],mix.inputs[1])
        link(thin.outputs[0],mix.inputs[2])
        link(mix.outputs[0],nodes["Material Output"].inputs["Surface"])
    return mat

def render(case,data,path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene
    s.render.engine='CYCLES'
    s.cycles.device='CPU'
    s.render.threads_mode='FIXED'
    s.render.threads=2
    s.cycles.samples=data['samples']
    s.cycles.max_bounces=data['bounces']
    s.cycles.use_denoising=False
    s.cycles.use_adaptive_sampling=False
    s.cycles.caustics_refractive=True
    s.cycles.caustics_reflective=True
    s.cycles.seed=23
    s.render.resolution_x=320
    s.render.resolution_y=180
    s.render.resolution_percentage=100
    s.world=bpy.data.worlds.new("Black world")
    s.world.color=(0,0,0)
    if bpy.app.version<(5,0,0):s.world.use_nodes=True
    s.world.node_tree.nodes["Background"].inputs["Strength"].default_value=0
    s.cycles.use_light_tree=False
    cam=data['camera']
    bpy.ops.object.camera_add(location=zup(cam["eye"]))
    c=bpy.context.object
    c.rotation_euler=(zup(cam["target"])-c.location).to_track_quat('-Z','Y').to_euler()
    c.data.sensor_fit='VERTICAL'
    c.data.lens=c.data.sensor_height/(2*math.tan(math.radians(cam["fov"])/2))
    s.camera=c
    lamp=data['lights'][0]
    bpy.ops.object.light_add(type='POINT',location=zup(lamp["position"]))
    l=bpy.context.object.data
    l.energy=lamp['power']
    l.shadow_soft_size=lamp['radius']
    l.cycles.is_caustics_light=False
    ground=data['objects'][0]
    bpy.ops.mesh.primitive_plane_add(size=1)
    floor=bpy.context.object
    floor.scale=(*ground['size'],1)
    floor.data.materials.append(material("Floor",ground['material']))
    floor.cycles.is_caustics_receiver=False
    if len(data['objects'])==2:
        box=data['objects'][1]
        bpy.ops.mesh.primitive_cube_add(size=1,location=zup(box['position']))
        pane=bpy.context.object
        pane.dimensions=[abs(x) for x in zup(box['size'])]
        bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
        pane.data.materials.append(material("Pane",box['material']))
        pane.cycles.is_caustics_caster=False
    file=(path/(case+'.exr')).resolve()
    s.render.image_settings.file_format='OPEN_EXR'
    s.render.image_settings.color_depth='32'
    s.render.image_settings.color_mode='RGB'
    s.render.filepath=str(file)
    bpy.ops.render.render(write_still=True)
    im=bpy.data.images.load(str(file),check_existing=False)
    px=np.empty(len(im.pixels),np.float32)
    im.pixels.foreach_get(px)
    rgb=px.reshape(180,320,4)[::-1,:,:3]
    if not np.isfinite(rgb).all():
        raise ValueError("Non-finite pixels")
    return dict(center=float(rgb[80:100,150:170].mean()),side=float(rgb[100:115,24:39].mean()))

def main():
    if not bpy.app.background:raise RuntimeError("Run in a new Blender background process")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--cases',type=Path)
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    a.out.mkdir(parents=True,exist_ok=False)
    results={}
    for case in ('uncovered','clear','opaque'):
        data=json.loads((a.cases/(case+'.json')).read_text()) if a.cases else fixture(case)
        if data!=fixture(case):raise ValueError("Source fixture changed. Review all settings before comparison.")
        results[case]=render(case,data,a.out)
    ratio={k:v['center']/results['uncovered']['center'] for k,v in results.items()}
    ior=fixture('clear')['objects'][1]['material']['ior']
    r=((ior-1)/(ior+1))**2
    report=dict(blender=bpy.app.version_string,engine="Cycles CPU",threads=2,samples=64,bounces=0,
        shadow_caustics=False,shadow_model='Straight shadow ray through a plane. Apply normal-incidence Fresnel transmission at each face.',denoising=False,adaptive_sampling=False,resolution=[320,180],
        central_rectangle_xyxy_exclusive=[150,80,170,100],scene_linear_mean_rgb=results,
        center_relative_to_uncovered=ratio,normal_incidence_Fresnel=dict(index=ior,
            direct_single_traversal=(1-r)**2,all_incoherent_internal_reflections=(1-r)/(1+r)),
        limits="The shader uses a transparent shadow approximation on a Principled material. This checks the lighting setup and the formula only. It cannot establish the accuracy of a physical caustics solver. Lamp power and surface response differ across renderers. Compare order and within-renderer ratios only. Fresnel values assume an ideal smooth uncoated parallel slab in air. Bounce limits, roughness, finite distance and indirect lighting change observed values.")
    report['expected_order']=bool(ratio['clear']>ratio['opaque'] and abs(ratio['clear']-(1-r)**2)<.03)
    (a.out/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report))
    if not report['expected_order']:raise RuntimeError("Examine the caustics setup")
if __name__=="__main__":main()
