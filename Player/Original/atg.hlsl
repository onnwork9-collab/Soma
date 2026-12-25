#ifndef SOMA_ATG
#define SOMA_ATG
// A tile has 64 consecutive input vertices. Each factor contains a support
// mask split into 32-bit halves and one packed RGBA basis vector.
StructuredBuffer<uint> atgStart : register(t4);
StructuredBuffer<uint3> atgFactor : register(t5);

uint atgEvaluate(uint vertexID) {
    uint tile = vertexID >> 6;
    uint first = atgStart[tile], end = atgStart[tile+1];
    uint bit = 1u << (vertexID & 31u);
    uint rgba = 0;
    [loop] for (uint i = first; i < end; ++i) {
        uint3 f = atgFactor[i];
        uint support = (vertexID & 32u) ? f.y : f.x;
        rgba ^= (support & bit) ? f.z : 0u;
    }
    return rgba;
}

float4 atgUnpack(uint rgba) {
    return float4((rgba >> uint4(0,8,16,24)) & 255u) * (1.0 / 255.0);
}

float4 decodeLight(uint vertexID) {
    return atgUnpack(atgEvaluate(vertexID));
}

#ifdef ATG_BUILD_CS
RWStructuredBuffer<uint> atgResult : register(u0);
// The host dispatches exactly one group per tile, including zero padding.
[numthreads(64,1,1)]
void CSMain(uint3 id : SV_DispatchThreadID) {
    atgResult[id.x] = atgEvaluate(id.x);
}
#else
StructuredBuffer<uint> atgCached : register(t6);
float4 cachedLight(uint vertexID) {
    return atgUnpack(atgCached[vertexID]);
}
#endif
#endif
