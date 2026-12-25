// HDR multiple render targets. Color includes diffuse plus the surface reflection.
// Keep skin diffuse and a view normal in separate buffers. All lengths use meters.
// These values are private to one shading invocation. Other materials start opaque.
#ifndef SOMA_TRANSPORT
#define SOMA_TRANSPORT
// Include Controls.hlsl before this file.
// Include AreaShadow.hlsl before this file.
static float3 syDiffuse = float3(0.,0.,0.);
static float syRadius = 0.;
static float syContact = 1.;
void syScatterLayer(float3 diffuse,float radiusMeters){
    syDiffuse=max(diffuse,0.);
    syRadius=clamp(radiusMeters,0.,.024);
}
struct SyLayers{
    float4 color:SV_Target0;
    float3 body:SV_Target1;
    float4 guide:SV_Target2;
};
SyLayers syWriteLayers(float4 color,float3 viewNormal){
    SyLayers o;
    float3 n=normalize(viewNormal);
    o.color=color;
    o.body=min(syDiffuse,color.rgb);
    // Store a unit normal facing the camera. The camera looks along positive Z.
    float2 xy=(n.z>0.?-n.xy:n.xy);
    o.guide=float4(.5+.5*xy,syRadius/.024,syContact);
    return o;
}
float3 syReadNormal(float2 xy){
    xy=2.*xy-1.;
    return float3(xy,-sqrt(saturate(1.-dot(xy,xy))));
}
// Scatter only diffuse light on the visible portion of a translucent material.
// Depth, profile membership and normal checks stop the kernel crossing silhouettes.
// A normalized RGB kernel keeps constant radiance constant and preserves the specular term.
float3 syDiffusion(Texture2D<float4> image,Texture2D<float3> body,Texture2D<float4> guide,
        int2 pixel,int2 size,float z,float pixelsPerM,float3 N,float radius,float2 rotation){
    float3 center=body.Load(int3(pixel,0));
    float3 sum=0.,mass=float3(.39,.73,1.12);
    float range=min(39.,radius*pixelsPerM*1.7);
    float2 ray=rotation;
    [unroll]for(int j=0;j<10;++j){
        float u=(j+.53)/10.;
        float2 off=ray*(range*u*u);
        ray=syTurn(ray,float2(-.73736888,.675490294));
        int2 b=clamp(pixel+int2(round(off)),int2(0,0),size-1);
        float4 guideB=guide.Load(int3(b,0));
        float dz=image.Load(int3(b,0)).a-z;
        float3 n1=syReadNormal(guideB.xy);
        float accept=step(.002,guideB.z)*smoothstep(.28,.93,dot(N,n1));
        float3 val=body.Load(int3(b,0));
        float q=dz/max(.0001,radius);
        float d2=dot(off,off)/max(1.e-8,pixelsPerM*pixelsPerM*radius*radius)+q*q;
        float3 fall=exp2(-d2*float3(1.96,6.6,15.9));
        float3 w=accept*fall*(.21+2.8*u);
        sum+=w*(val-center);mass+=w;
    }
    return (sum/mass)*float3(.94,.84,.76);
}
// The input stores positive camera depth in alpha. Reconstruct view displacements
// for a short-range cosine-weighted visibility and color-bleeding estimate.
float3 syTransport(Texture2D<float4> image,Texture2D<float3> body,Texture2D<float4> guide,
        int2 pixel,int2 size,float4 original,float focalPx,float2 slope,float phase){
    float z=original.a;
    if(z>=21.0||z<=.001)return original.rgb;
    float4 g=guide.Load(int3(pixel,0));
    float3 n=syReadNormal(g.xy);
    float pxM=focalPx/z;
    float2 ray=syRotation(phase);
    float3 color=original.rgb;
    [branch]if(g.z>.002){
        color+=syScatterGain*syDiffusion(image,body,guide,pixel,size,z,pxM,n,g.z*.024,ray);
    }
    float reach=.117*(1.+3.2*smoothstep(1.4,9.,z));
    float dist=min(.105*size.y,pxM*reach*.80);
    float bias=max(.00108,z*.00065);
    float occlusion=0.;
    float3 incident=0.;
    [unroll]for(int i=0;i<8;i++){
        float k=(i+.61)*.125;
        int2 stepPx=int2(round(ray*(1.1+dist*k*k)));
        int2 samplePx=clamp(pixel+stepPx,int2(0,0),size-1);
        float4 other=image.Load(int3(samplePx,0));
        float dz=other.w-z;
        float2 offset=float2(samplePx-pixel)*float2(1.,-1.)*(other.w/focalPx)+slope*dz;
        float3 delta=float3(offset,dz);
        float dd=dot(delta,delta);
        float w=saturate((dot(n,delta)-bias)*rsqrt(dd+1.e-8)-.06);
        w*=saturate(1.-dd/(reach*reach));
        incident+=min(other.rgb,1.35)*w;
        occlusion+=w;
        ray=syTurn(ray,float2(-.73736888,.675490294));
    }
    float3 diffuse=max(color,0.);
    float3 transfer=incident*.044*sqrt(saturate(diffuse));
    return max(0.,diffuse*exp2(-.326*g.w*syContactGain*occlusion)+transfer*g.w*syBounceGain);
}
#endif
