"""One schema for discovery and validation. Keep the JSON subset explicit."""
import math,re
from Agent import direct, expression as facial

def integer(low,high,**kw):return dict(type='integer',minimum=low,maximum=high,**kw)
def number(low,high,**kw):return dict(type='number',minimum=low,maximum=high,**kw)
def string(**kw):return dict(type='string',**kw)
def boolean(**kw):return dict(type='boolean',**kw)
def array(item,low,high,**kw):return dict(type='array',items=item,minItems=low,maxItems=high,**kw)
def obj(props,required=(),**kw):return dict(type='object',properties=props,required=list(required),additionalProperties=False,**kw)

def build():
    from Player.Materials.Medium import LIMITS
    medium=obj({k:number(*limits) for k,limits in LIMITS.items()},minProperties=1,
        description='Volume lighting in this take. Direct and veil are separate RGB rates per metre. Range is in metres. Ambient is linear RGB. Positive anisotropy favors forward scattering. Missing values keep their current settings.')
    scene=string(minLength=1,maxLength=64,description='A scene name or an immutable take ID returned by a previous tool.')
    base=dict(scene=scene,if_revision=string(pattern='^[a-f0-9]{64}$',description='Optional revision from inspect. Fails if the scene changed.'))
    frame=integer(0,499999)
    interval=dict(first=frame,last=frame)
    size=dict(width=integer(320,8192),height=integer(180,8192,description='Defaults to 9/16 of width. Use a width divisible by 16 if omitted.'))
    scan=dict(**base,**interval,frames=array(frame,1,600),stride=integer(1,500000),width=integer(320,2048),height=integer(180,2048),
              margin=number(0,.35,description='Fraction required between the subject and each edge.'))
    sample=integer(1,512)
    vector=array(number(-3600,3600),3,3)
    j=obj(dict(gain=array(number(-100,100),3,3,description='XYZ angle multipliers.'),travel=number(-100,100),
               min=vector,max=vector,offsets=array(obj(dict(frame=frame,xyz=vector),('frame','xyz')),1,512,
                description='Increasing frame numbers and XYZ rotation offsets in degrees. Interpolated linearly, with end values held. Applied before gain and limits.')),minProperties=1)
    joints=dict(type='object',minProperties=1,maxProperties=256,additionalProperties=j,description='Joint names from inspect mapped to edits.')
    transport=obj({
        'scatter':number(0,2,description='Skin diffusion gain. Zero leaves diffuse light at the point of incidence.'),
        'contact':number(0,2,description='Local contact shadow strength.'),
        'bounce':number(0,2,description='Surface color contribution from visible neighbors.'),
        'optics':number(0,2,description='Diffusion and halation in linear light.')
    },minProperties=1,description='Absolute gains for the entire take. Use inspect to check support. Missing controls keep their current value.')
    actions={name:number(0,1) for name in facial.CHANNELS}
    expression=obj(dict(**actions,keyframes=array(
        obj(dict(frame=frame,**actions), ('frame',), minProperties=2),1,facial.MAX_KEYS,
        description='Use increasing scene frames. Each channel changes linearly from its first to its last key. A single key changes one frame.')),
        minProperties=1,description='Absolute facial weights. Flat values apply throughout the take. Outside the keyed interval each channel keeps its flat value or its original samples. Suffix l means local negative X. lid closes the eye and corner lifts the mouth corner.')
    look=direct.schema();look['minProperties']=1
    look['properties']['keyframes']['items']['properties']['frame']=frame
    movie=dict(**base,**interval,**size,samples=sample,chunk=integer(1,500000),fps=integer(1,120),crf=integer(0,40))
    items={}
    def add(op,description,props=None,required=('scene',)):
        items[op]=dict(name='soma_'+op,description=description,inputSchema=obj(props or {},required))
    add('list','List the local scenes, imported assets, saved takes, supported renderer modes and export dependencies.',{},())
    add('inspect','Read revision, editable joints, facial channels, frame range, camera, lighting options and take history.',
        dict(**base, expression_frames=array(frame,1,24,description='Read the expression weights at these scene frames.')))
    add('import','Prepare an OBJ, a static binary glTF or a binary glTF with one skeleton from the local Inbox. Use embedded GLB resources. Inspect warnings for any omitted features.',
        dict(file=string(minLength=5,maxLength=101),animation=integer(0,65535)),('file',))
    add('edit','Create a separate take with camera, surface lighting, medium, expression or joint changes. Repeating the same request reuses the saved take.',
        dict(**base,look=look,joints=joints,transport=transport,expression=expression,medium=medium))
    add('preview','Render lossless RGB previews. Returns the first image inline and a file for every requested frame. Defaults to 768 x 432, eight samples, middle frame.',
        dict(**base,**size,frames=array(frame,1,24),samples=sample,proxy=boolean()))
    add('measure','Check the isolated subject at the center of the shutter. Return mask, depth and edge contact. Optional color checks include subject brightness. Supply frames or a range, up to 600 frames. Default margin is 3 percent.',
        dict(**scan,color=boolean(),samples=integer(1,64)))
    add('fit','Opt in to full-subject framing. Find one camera correction and verify every selected pose. Use only if the complete subject should be visible. Default margin is 4 percent. Set fill to enlarge subjects that already fit.',
        dict(**scan,fill=boolean()))
    add('compare','Render a side-by-side PNG with scene on the left and other on the right. Return the RGB differences. Both sides use the same frame, size and sample count.',
        dict(**base,other=scene,frame=frame,width=integer(320,4096),height=integer(180,4096),samples=sample),('scene','other'))
    add('plan','Calculate movie dimensions, sample count, frame count, approximate work and transfer size without drawing.',movie)
    add('tune','Select a native sample count against a rendered reference and return the measurement report. This test measures sampling error only.',
        dict(**base,**interval,**size,reference=integer(2,512),levels=array(sample,1,24)))
    add('export','Write a silent H.264 movie. Repeat the same call to resume verified chunks. Stop after max_chunks new chunks or set zero to check progress.',
        dict(**movie,max_chunks=integer(0,500000)))
    add('release','Close loaded GPU scenes. Saved takes, movies and verified previews stay available.',{},())
    return items

def check(schema,data,path='arguments'):
    t=schema['type']
    if t=='object':
        if not isinstance(data,dict):raise ValueError(path+' must be an object.')
        for name in schema.get('required',()):
            if name not in data:raise ValueError(path+'.'+name+' is required.')
        if not schema.get('minProperties',0)<=len(data)<=schema.get('maxProperties',4096):
            raise ValueError(path+' has an invalid number of fields.')
        for name,value in data.items():
            sub=schema.get('properties',{}).get(name,schema['additionalProperties'])
            if sub is False:raise ValueError('Unknown field '+path+'.'+name+'.')
            check(sub,value,path+'.'+name)
    elif t=='array':
        if type(data)!=list or not schema['minItems']<=len(data)<=schema['maxItems']:
            raise ValueError(f"{path} needs {schema['minItems']} to {schema['maxItems']} items.")
        for i,v in enumerate(data):check(schema['items'],v,f'{path}[{i}]')
    elif t=='string':
        if type(data)!=str or not schema.get('minLength',0)<=len(data)<=schema.get('maxLength',512):
            raise ValueError('Invalid string or length for '+path+'.')
        if 'pattern' in schema and re.fullmatch(schema['pattern'],data) is None:raise ValueError('Unexpected format for '+path+'.')
    elif t=='boolean':
        if type(data)!=bool:raise ValueError(path+' must be true or false.')
    elif t in ('integer','number'):
        if type(data) not in ((int,) if t=='integer' else (int,float)) or not schema['minimum']<=data<=schema['maximum'] or not math.isfinite(data):
            raise ValueError(f"{path} requires a finite {t} from {schema['minimum']} to {schema['maximum']}.")
    else:raise RuntimeError('Unsupported contract type '+str(t))

