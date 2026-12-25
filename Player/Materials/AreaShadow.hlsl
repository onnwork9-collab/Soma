// Orthographic area shadows in meters. The scene supplies light-space basis,
// world-space extent, depth scale and the selected comparison sampler.
#ifndef SOMA_AREA_SHADOW
#define SOMA_AREA_SHADOW
float2 syTurn(float2 v,float2 r){return float2(v.x*r.x-v.y*r.y,v.x*r.y+v.y*r.x);}
float2 syRotation(float phase){float si,co;sincos(6.2831853*phase,si,co);return float2(co,si);}
float sySoftShadow(Texture2D<float> zmap, SamplerState linearClamp, SamplerComparisonState pcf,
    float3 ndc, float spanM, float depthPerM, float angularRadius, float biasM, float phase){
    float2 uv=ndc.xy*float2(.5,-.5)+.5;
    float z=ndc.z-biasM*depthPerM;
    float bound=max(abs(ndc.x),abs(ndc.y));
    if(bound>=1. || z<0. || z>1.)return 1.;
    uint w,h; zmap.GetDimensions(w,h);
    float texel=1./w;
    float2 ray=syRotation(phase);
    float sep=0.,mass=0.;
    float delta=max(0.,z-zmap.SampleLevel(linearClamp,uv,0))/depthPerM;
    // Search the neighborhood for occluders. Contact shadows are sharper.
    float search=max(texel*2.,min(.035,(.018+min(delta,.22))*angularRadius/spanM));
    [unroll]for(int j=0;j<6;++j){
        float2 xy=uv+ray*(search*sqrt((j+.22)/6.));
        float dz=(z-zmap.SampleLevel(linearClamp,xy,0))/depthPerM;
        float weight=smoothstep(.001,.004,dz);
        sep+=weight*clamp(dz,0.,.4);mass+=weight;
        ray=syTurn(ray,float2(-.73736888,.675490294));
    }
    float dist=(sep+min(delta,.4)*.65)/(mass+.65);
    float radius=clamp(texel*1.14+angularRadius*dist/spanM,texel, .033);
    float light=0.;
    [unroll]for(int i=0;i<9;++i){
        float2 offset=ray*sqrt((i+.49)/9.);
        // The hardware compares four depth samples before filtering their visibility.
        light+=zmap.SampleCmpLevelZero(pcf,uv+offset*radius,z);
        ray=syTurn(ray,float2(-.73736888,.675490294));
    }
    return lerp(light*(1./9.),1.,smoothstep(.91,1.,bound));
}
#endif
