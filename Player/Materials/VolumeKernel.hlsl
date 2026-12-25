// Include after Volume.hlsl. Supply sySourceAt(world, direction, phase)
// in the scene shader. All camera and scene decisions stay in the caller.
// One thread writes a full column of RGB light plus occupied distance.
#ifndef SY_VOLUME_KERNEL
#define SY_VOLUME_KERNEL
RWTexture3D<float4> syGrid:register(u0);
void syTraceColumn(uint2 pixel,uint count,float3 origin,float3 ray,float phase,
                   float2 cavity,float boundary,float stepMeters) {
    float last=0.;
    SyIntegral a=syVacuum();
    syGrid[uint3(pixel,0)]=0.;
    [loop]for(uint j=1;j<count;j++){
        float end=min(syEndpoint(j,count),boundary);
        float gapStart=clamp(cavity.x,last,end);
        float gapEnd=clamp(cavity.y,gapStart,end);
        float wet=end-last-(gapEnd-gapStart);
        // Independent quadrature resolution and storage resolution. Map the
        // sample intervals onto the wet portion of the path, skipping air.
        [branch]if(wet>0.){
            uint steps=(uint)clamp(ceil(wet/max(.001,stepMeters)),1.,8.);
            float ds=wet/steps;
            [loop]for(uint k=0;k<steps;k++){
                float u=last+(k+.5)*ds;
                float mid=u+(u>=gapStart?gapEnd-gapStart:0.);
                syAccumulate(a,ds,sySourceAt(origin+ray*mid,ray,phase));
            }
        }
        syGrid[uint3(pixel,j)]=float4(a.rgb,a.path);
        last=end;
    }
}
#endif
