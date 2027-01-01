// Soma pixel shader queries. Tree indices follow the order of the raymesh commands.
#ifndef SOMA_RAYS_HLSL
#define SOMA_RAYS_HLSL
StructuredBuffer<uint4>  SomaNodes     : register(t96);
StructuredBuffer<float4> SomaTriangles : register(t97);
StructuredBuffer<uint4>  SomaRoots     : register(t98);
StructuredBuffer<float4> SomaCorners : register(t99);
StructuredBuffer<float4> SomaAttributes : register(t101);
struct SomaHit {
    float distance;
    float3 normal;
    float3 smoothNormal;
    float3 tangent;
    float3 bitangent;
    float3 color;
    float material;
    float2 uv; // weights of vertices 1 and 2, not texture coordinates
    float2 texcoord; // interpolated mesh UV, zero when unavailable
    float3 albedo; // interpolated vertex RGB, otherwise the triangle mean
    uint primitive; // triangle index in the source mesh, or 0xffffffffu
};

SomaHit somaQuery(uint tree, float3 o, float3 d, float tmin, float tmax, bool anyHit) {
    SomaHit h=(SomaHit)0;
    h.distance=tmax;
    h.primitive=0xffffffffu;
    // An empty span skips traversal. Keep even speculative loads in bounds.
    uint4 span=(tree<16u && tmin<tmax && any(d))?SomaRoots[min(tree,15u)]:uint4(0,0,0,0);
    uint nearest=0;
    uint node=span.x;
    // Parallel axes need an explicit slab test, including origins on a face.
    bool3 parallel=abs(d)<1e-30;
    float3 inv=1.0/(parallel?1.0:d);
    [loop] while(node<span.y) {
        uint4 a=SomaNodes[node*2], b=SomaNodes[node*2+1];
        float3 lo=asfloat(a.xyz), hi=asfloat(b.xyz);
        float3 e=(lo-o)*inv, f=(hi-o)*inv;
        float3 n=parallel?tmin:min(e,f);
        float3 m=parallel?h.distance:max(e,f);
        float entry=max(tmin,max(n.x,max(n.y,n.z)));
        float leave=min(h.distance,min(m.x,min(m.y,m.z)));
        if(entry>leave || any(parallel && ((o<lo)||(o>hi)))) { node=b.w; continue; }
        if(a.w==0xffffffffu) { ++node; continue; }
        uint begin=a.w&0xffffffu, end=begin+(a.w>>24);
        [loop] for(uint i=begin;i<end;++i) {
            float4 base=SomaTriangles[4*i];
            float4 u=SomaTriangles[4*i+1], v=SomaTriangles[4*i+2];
            float3 p=cross(d,v.xyz);
            float det=dot(u.xyz,p);
            if(abs(det)<1e-30) continue;
            float3 s=o-base.xyz;
            float3 q=cross(s,u.xyz);
            float3 bary=float3(dot(s,p),dot(d,q),dot(v.xyz,q))/det;
            if(bary.x>=0 && bary.y>=0 && bary.x+bary.y<=1 && bary.z>=tmin && bary.z<h.distance) {
                h.distance=bary.z;
                nearest=i;
                if(anyHit) return h;
                float4 surface=SomaTriangles[4*i+3];
                h.normal=det>=0?surface.xyz:-surface.xyz;
                h.color=float3(u.w,v.w,surface.w);
                h.material=base.w;
                h.uv=bary.xy;
            }
        }
        node=b.w;
    }
    h.smoothNormal=h.normal;
    h.albedo=h.color;
    [branch] if(!anyHit && h.distance<tmax && span.w!=0xffffffffu){
        uint row=span.w+3u*(nearest-span.z);
        float4 corner0=SomaCorners[row];
        float w0=1.-h.uv.x-h.uv.y;
        float3 smoothN=corner0.xyz*w0+
                       SomaCorners[row+1].xyz*h.uv.x+SomaCorners[row+2].xyz*h.uv.y;
        if(dot(smoothN,smoothN)>1.e-15) {
            smoothN=normalize(smoothN);
            h.smoothNormal=dot(smoothN,d)>0.?-smoothN:smoothN;
        }
        // The 1-based record index is zero for ordinary smooth trees.
        [branch] if(corner0.w>0.) {
            uint detail=4u*((uint)corner0.w-1u);
            float4 ca=SomaAttributes[detail], cb=SomaAttributes[detail+1u];
            float4 cc=SomaAttributes[detail+2u], bcUV=SomaAttributes[detail+3u];
            h.primitive=(uint)ca.w;
            h.albedo=ca.rgb*w0+cb.rgb*h.uv.x+cc.rgb*h.uv.y;
            float2 at0=float2(cb.w,cc.w);
            h.texcoord=at0*w0+bcUV.xy*h.uv.x+bcUV.zw*h.uv.y;
            // Reconstruct UV derivatives from the source triangle after the
            // nearest hit. Mirrored UV charts retain the sign of the Jacobian.
            float2 db=bcUV.xy-at0,dc=bcUV.zw-at0;
            float detUV=db.x*dc.y-db.y*dc.x;
            if(abs(detUV)>1.e-12){
                float3 dpb=SomaTriangles[4*nearest+1].xyz;
                float3 dpc=SomaTriangles[4*nearest+2].xyz;
                h.tangent=(dpb*dc.y-dpc*db.y)*sign(detUV);
                h.bitangent=(dpc*db.x-dpb*dc.x)*sign(detUV);
            }
        }
    }
    return h;
}
// The interval includes tmin and excludes tmax. Normalize d for distances in mesh units.
SomaHit somaTrace(uint tree, float3 o, float3 d, float tmin, float tmax) {
    return somaQuery(tree,o,d,tmin,tmax,false);
}
bool somaOccluded(uint tree, float3 o, float3 d, float tmin, float tmax) {
    return somaQuery(tree,o,d,tmin,tmax,true).distance<tmax;
}

// Cosine-weighted hemisphere, with a smaller disk available for glossy reflections.
// Input is a unit axis and two independent samples in [0,1). Radius is sin(half angle).
float3 somaCone(float3 axis,float2 xi,float radius) {
    float3 u=normalize(cross(abs(axis.z)<0.999?float3(0,0,1):float3(0,1,0),axis));
    float rad=sqrt(saturate(xi.x))*saturate(radius);
    float sn,cs;
    sincos(6.28318530718*xi.y,sn,cs);
    return axis*sqrt(saturate(1-rad*rad))+rad*(cs*u+sn*cross(axis,u));
}
float3 somaDiffuse(float3 n,float2 xi) { return somaCone(n,xi,1.0); }
#endif
