// Local strand displacement. Guide zero denotes a rigid part of the groom.
#ifndef SOMA_STRANDS
#define SOMA_STRANDS
#ifndef SOMA_STRAND_SLOT
#define SOMA_STRAND_SLOT t40
#endif
StructuredBuffer<float4> syHairTrack : register(SOMA_STRAND_SLOT);
float3 syStrandOffset(float guide, float arc, float frame) {
    if(guide<.5)return 0.;
    uint3 meta = uint3(syHairTrack[0].xyz);
    uint g = uint(guide+.5)-1u;
    if(g>=meta.y || meta.z<2u || meta.x==0u)return 0.;
    float f = clamp(frame,0.,float(meta.x-1u));
    float u = saturate(arc)*float(meta.z-1u);
    uint segment = min(uint(u),meta.z-2u);
    uint i = 1u+g*meta.z+segment;
    uint a = i+uint(f)*meta.y*meta.z;
    uint b = i+min(uint(f)+1u,meta.x-1u)*meta.y*meta.z;
    float3 v = lerp(syHairTrack[a].xyz,syHairTrack[a+1u].xyz,u-float(segment));
    float3 w = lerp(syHairTrack[b].xyz,syHairTrack[b+1u].xyz,u-float(segment));
    return lerp(v,w,frac(f));
}
#endif

