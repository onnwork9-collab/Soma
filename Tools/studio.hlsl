// A neutral material study. Animation also works with existing Soma mesh shaders.
cbuffer View : register(b0) {
    float4 Eye,Right,Up,Forward,Aim;
    float4 spare[5];
    float4 Screen,Jit;
}
#include "direction.hlsl"
Texture2D<float4> Source : register(t0);
Texture2D<float> Light : register(t1);
Texture2D<float4> Atlas : register(t2);
StructuredBuffer<float4> Surfaces : register(t32);
SamplerState LinearFilter : register(s0);
struct Vertex {float3 p:POSITION;float3 n:NORMAL;float2 uv:TEXCOORD0;float4 dye:TEXCOORD1;};
struct Frag {
    float4 clip:SV_POSITION;
    float3 p:TEXCOORD0;
    float3 n:TEXCOORD1;
    float4 dye:TEXCOORD2;
    float2 uv:TEXCOORD3;
    nointerpolation uint shadow:TEXCOORD4;
};
struct Quad {float4 clip:SV_POSITION;};
float2 slope(){return syRotateSlope(float2(-.58,.57)+.119*Jit.zw);}
float3 project(float3 p){
    float3 q=(p-Aim.xyz)/Right.w;
    return float3((q.xz-q.y*slope())/1.18,.46-.42*q.y);
}
Frag shadowVS(Vertex v){
    Frag o;
    o.clip=float4(project(v.p),1);
    o.p=v.p;o.n=v.n;o.dye=v.dye;o.uv=v.uv;o.shadow=1;
    return o;
}
Frag stageVS(Vertex v){
    Frag o;
    float3 d=v.p-Eye.xyz;float z=dot(d,Forward.xyz);
    float2 xy=float2(dot(d,Right.xyz),dot(d,Up.xyz))*float2(Screen.y/Screen.x,1.)*Eye.w;
    xy+=syPan()*z;
    o.clip=float4(xy+2.*Jit.xy*z/Screen.xy,z-.009*Right.w,z);
    o.p=v.p;o.n=v.n;o.dye=v.dye;o.uv=v.uv;o.shadow=0;return o;
}
float visibility(float3 pos,float cosine){
    float3 q=project(pos);
    if(any(abs(q.xy)>.999))return 1.;
    float2 pix=(.5+q.xy*float2(.5,-.5))*1536.-.5;
    int2 i=(int2)floor(pix);
    float2 f=frac(pix);
    float depth=q.z-(.00044+.00132*(1.-saturate(cosine)));
    float2 s0=step(depth,float2(Light.Load(int3(i,0)),Light.Load(int3(i+int2(1,0),0))));
    float2 s1=step(depth,float2(Light.Load(int3(i+int2(0,1),0)),Light.Load(int3(i+1,0))));
    float2 samples=lerp(s0,s1,f.y);
    return lerp(samples.x,samples.y,f.x);
}
float3 softbox(float3 r,float3 axis,float3 right,float w,float h,float blur){
    float front=dot(r,axis);
    float2 proj=abs(float2(dot(r,right),dot(r,cross(axis,right))))/max(.001,front);
    float2 edge=1.-smoothstep(float2(w,h)-blur,float2(w,h)+blur,proj);
    return edge.x*edge.y*saturate(5.*front);
}
// The GLB sidecar stores 19 float4 rows per material. See Tools/materials.py.
float3 fromSRGB(float3 rgb){
    return (rgb<=.04045) ? rgb/12.92 : pow(saturate((rgb+.055)/1.055),2.4);
}
float2 wrapCoord(float2 p,float2 mode){
    return mode<.5 ? frac(p) : (mode<1.5 ? saturate(p) : 1.-abs(2.*frac(.5*p)-1.));
}
float2 transformUV(float4 m,float2 uv){
    return float2(dot(m.xy,uv),dot(m.zw,uv));
}
float4 readMap(uint row,float2 uv,float2 dx,float2 dy){
    float4 rect=Surfaces[row];
    float4 value=1.;
    [branch] if(rect.z>0.){
        float4 m=Surfaces[row+1],t=Surfaces[row+2];
        float2 at=rect.xy+rect.zw*wrapCoord(transformUV(m,uv)+t.xy,t.zw);
        // Derive the footprint before wrapping to avoid seams at UV boundaries.
        // The 8-pixel borders keep all taps inside this image through mip 3.
        uint width,height;Atlas.GetDimensions(width,height);
        float2 size=rect.zw*float2(width,height);
        float2 gx=size*transformUV(m,dx),gy=size*transformUV(m,dy);
        float lod=clamp(.5*log2(max(1.,max(dot(gx,gx),dot(gy,gy)))),0.,3.);
        value=Atlas.SampleLevel(LinearFilter,at,lod);
    }
    return value;
}
float3 mappedNormal(uint row,float3 n,float2 uv,float2 dx,float2 dy,
                    float3 px,float3 py,float strength){
    float4 m=Surfaces[row+1];
    float2 gx=transformUV(m,dx),gy=transformUV(m,dy);
    float det=gx.x*gy.y-gy.x*gx.y;
    float3 t=(px*gy.y-py*gx.y)*sign(det);
    float3 b=(py*gx.x-px*gy.x)*sign(det);
    t-=n*dot(t,n);
    if(dot(t,t)<1.e-24 || abs(det)<1.e-15)return n;
    t=normalize(t);
    float3 bitangent=cross(n,t);
    bitangent*=sign(dot(bitangent,b));
    float3 detail=2.*readMap(row,uv,dx,dy).xyz-1.;
    float3 result=n*detail.z+(t*detail.x+bitangent*detail.y)*strength;
    return dot(result,result)>1.e-12 ? normalize(result) : n;
}
float4 stagePS(Frag i,bool front:SV_IsFrontFace):SV_TARGET{
    float2 dx=ddx(i.uv),dy=ddy(i.uv);
    float3 px=ddx(i.p),py=ddy(i.p);
    float3 p=i.p;
    float3 n=normalize(i.n);
    float3 dye=0.,emission=0.;
    float r=0.,metal=0.,occlusion=1.;
    [branch] if(i.dye.w>=4.){
        uint row=19u*((uint)i.dye.w-4u);
        float4 surface=Surfaces[row+1],options=Surfaces[row+3];
        // glTF triangles use counter-clockwise winding. D3D's default is clockwise.
        if(i.shadow==0 && front && options.w<.5)discard;
        float4 base=Surfaces[row];
        float4 texel=readMap(row+4,i.uv,dx,dy);
        if(surface.z>.5){
            float alpha=base.a*texel.a*saturate((frac(i.dye.w)-.25)*2.);
            float threshold=surface.w;
            if(surface.z>1.5){
                float noise=frac(dot(floor(i.clip.xy),float2(.754877666,.569840296))+Jit.x+.5);
                threshold=1.e-6+noise*.999998;
            }
            clip(alpha-threshold);
        }
        if(i.shadow!=0)return 0.;
        dye=saturate(i.dye.rgb)*base.rgb*fromSRGB(texel.rgb);
        if(options.z>.5)return float4(dye,1.);
        float4 mr=readMap(row+7,i.uv,dx,dy);
        r=clamp(surface.x*mr.g,.07,.99);
        metal=saturate(surface.y*mr.b);
        [branch] if(Surfaces[row+10].z>0.)
            n=mappedNormal(row+10,n,i.uv,dx,dy,px,py,options.x);
        occlusion=lerp(1.,readMap(row+13,i.uv,dx,dy).r,options.y);
        float4 e=Surfaces[row+2];
        emission=e.rgb*e.a*fromSRGB(readMap(row+16,i.uv,dx,dy).rgb);
    }else{
        if(i.shadow!=0)return 0.;
        r=clamp(i.dye.w,.07,.94);
        dye=pow(saturate(i.dye.xyz),2.2);
        metal=(1.-smoothstep(.16,.36,r))*smoothstep(.11,.46,i.dye.r-i.dye.b);
    }
    float3 v=normalize(Eye.xyz-p);
    if(dot(v,n)<0)n=-n;
    float3 l=normalize(float3(slope().x,1.,slope().y));
    float nl=saturate(dot(n,l)),nv=saturate(dot(n,v));
    float shade=visibility(p,nl);
    float3 local=(p-Aim.xyz)/Right.w;
    float2 uv=i.clip.xy/Screen.xy;
    float3 deep=float3(.004,.008,.014);
    if(i.dye.w<0){
        float k=exp(-dot(local.xz,local.xz)*1.5);
        float3 pool=float3(.068,.098,.119)*k;
        float3 floor=deep+pool*(.21+.79*shade);
        float3 haze=deep+float3(.023,.056,.064)*exp(-5.*dot(uv-float2(.38,.55),uv-float2(.38,.55)));
        return float4(lerp(floor,haze,smoothstep(.53,2.88,length(local.xz))),1);
    }
    if(i.dye.w>1.4 && i.dye.w<3.){
        float3 face=normalize(cross(px,py));
        float3 tint=pow(saturate(i.dye.rgb),2.2);
        float side=abs(dot(face,l));
        return float4(tint*(syFill()*.15+syKey()*.81*side*shade)+syFill()*.034*pow(1.-abs(dot(v,face)),2.),1);
    }
    float3 H=normalize(v+l);
    float nh=saturate(dot(H,n));
    float a2=pow(max(.21,r),4.);
    float D=a2/max(.000001,3.14159*pow(nh*nh*(a2-1.)+1.,2.));
    float k=(r+1.)*(r+1.)*.125;
    float G=.25/max(.005,(nv*(1.-k)+k)*(nl*(1.-k)+k));
    float3 F0=lerp(float3(.04,.04,.04),dye,metal);
    float3 F=F0+(1.-F0)*pow(1.-saturate(dot(H,v)),5.);
    float3 key=float3(1.67,1.495,1.31);
    float3 direct=nl*shade*key*((1.-metal*.8)*dye+F*min(9.,D*G));
    float3 back=normalize(float3(.48,.48,-.88));
    float3 edge=float3(.64,.86,1.2)*pow(saturate(dot(n,back)),2.2);
    float3 ambient=lerp(float3(.113,.122,.14),float3(.27,.36,.445),.5+.5*n.y);
    float3 env=reflect(-v,n);
    float3 glint=softbox(env,normalize(float3(-.77,.595,.27)),normalize(float3(.27,0,.77)),.15,.86,r*.63)*float3(2.7,2.4,2.);
    glint+=softbox(env,normalize(float3(.86,.23,-.61)),normalize(float3(.61,0,.86)),.17,.86,r*.64)*float3(2.8,3.5,4.);
    float3 reflection=(F0+(1.-F0)*pow(1.-nv,4.))*(glint+.15*edge)*(1.-.72*r);
    float ao=.39+.61*smoothstep(0.,.057,(p.y-Up.w)/Right.w);
    float3 indirect=occlusion*(dye*(ambient+edge)+reflection+.064*pow(1.-nv,4.));
    return float4(max(0.,emission+ao*(syKey()*direct+syFill()*indirect)),1.);
}
Quad quadVS(uint id:SV_VertexID){
    Quad o;float2 p=float2((id<<1)&2,id&2);
    o.clip=float4(p*float2(2,-2)+float2(-1,1),0,1);return o;
}
float4 addPS(Quad q):SV_TARGET{return Source.Load(int3(q.clip.xy,0));}
float4 filmPS(Quad q):SV_TARGET{
    float2 p=q.clip.xy/Screen.xy-.5;
    float4 rgba=Source.Load(int3(q.clip.xy,0))*Screen.w;
    float3 c=rgba.rgb;
    float2 delta=p+float2(.12,-.05);
    float3 sky=float3(.004,.008,.014)+float3(.023,.056,.064)*exp(-5.*dot(delta,delta));
    c=c+sky*saturate(1.-rgba.a);
    c*=1.-.83*dot(p,p);
    c=syGrade(c);
    c=c*(2.51*c+.03)/(c*(2.43*c+.59)+.14);
    return float4(pow(saturate(c),1./2.2),1.);
}
