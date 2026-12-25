// Homogeneous RGB coefficients in inverse metres. Light can vary along the ray.
// The two sets of rates are independent (Akkaynak & Treibitz, CVPR 2018).
#ifndef SY_VOLUME
#define SY_VOLUME
cbuffer SyMedium:register(b3) {
    float3 syDirectRate; float syGridRange;
    float3 syVeilRate; float syPhaseG;
    float3 syAmbientWater; float syBeamGain;
};
struct SyIntegral {
    float3 rgb;
    float3 remaining;
    float path;
};
SyIntegral syVacuum() {
    SyIntegral a;
    a.rgb=0.;a.remaining=1.;a.path=0.;
    return a;
}
// Both vectors point toward the scene, one along the view ray and one to the
// source. Multiply HG by 4*pi so the source gain is one in an isotropic medium.
float syPhase(float mu,float g) {
    float q=max(1.e-5,1.+g*g-2.*g*clamp(mu,-1.,1.));
    return (1.-g*g)*rsqrt(q)/q;
}
void syAccumulate(inout SyIntegral a,float ds,float3 light) {
    a.path+=max(0.,ds);
    float3 tr=exp(-syVeilRate*a.path);
    // Integral of beta*exp(-beta*s) over this interval. Includes beta=0.
    a.rgb+=(a.remaining-tr)*max(light,0.);
    a.remaining=tr;
}
float syEndpoint(uint i,uint slices) {
    float u=(float)i/(slices-1);
    return syGridRange*u*u;
}
float3 syApplyVolume(Texture3D<float4> field,SamplerState bilinear,float2 uv,float metres,float3 surface) {
    uint w,h,n;field.GetDimensions(w,h,n);
    float u=sqrt(saturate(metres/syGridRange));
    float z=(u*(n-1)+.5)/n;
    float4 layer=field.SampleLevel(bilinear,float3(uv,z),0);
    // Alpha contains actual wet path length. Do not attenuate an air pocket.
    return max(0.,surface)*exp(-syDirectRate*layer.a)+layer.rgb;
}
#endif
