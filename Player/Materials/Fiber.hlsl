// Directional fiber BSDF for strand ribbons, locks and dense fur.
// V and L point toward the eye and the emitter. Use linear RGB irradiance.
// This is an analytic three-lobe approximation, without strand intersections.
#ifndef SOMA_FIBER_INCLUDED
#define SOMA_FIBER_INCLUDED

struct SomaFiber {
    float3 tangent;       // root to tip, world space
    float3 normal;        // exterior of the bundle
    float3 pigment;       // diffuse reflectance under white light
    float roughness;      // longitudinal standard deviation in radians
    float tilt;           // cuticle tilt in radians
    float loose;          // 0 for a solid bundle, 1 for an individual strand
};

// A finite emitter widens the distribution and lowers the peak.
// Each lobe has a separate width for its additional internal scattering.
float3 somaFiberLobes(float halfSin,float rough,float tilt,float sourceBlur){
    float3 widths=rough*float3(1.,1.46,2.05);
    float3 variance=widths*widths+sourceBlur*sourceBlur;
    float3 d=halfSin+tilt*float3(2.,-1.,-4.);
    return exp2(-.72134752*d*d/variance)*(.39894228*rsqrt(variance));
}

float3 somaFiberLight(SomaFiber m,float3 V,float3 L,float3 irradiance,float sourceBlur){
    float3 N=m.normal,T=m.tangent;
    float sv=clamp(dot(V,T),-.9999,.9999),sl=clamp(dot(L,T),-.9999,.9999);
    float cv=sqrt(1.-sv*sv),cl=sqrt(1.-sl*sl);
    // The mean elevation angle, independent of the azimuth around the fiber.
    float sinH=(sl+sv)*rsqrt(max(.0001,2.+2.*(cl*cv+sl*sv)));
    float phi=clamp((dot(V,L)-sv*sl)/max(.0001,cv*cl),-1.,1.);
    float ct=sqrt(saturate(.5+.5*phi));
    float3 lobes=somaFiberLobes(sinH,max(m.roughness,.055),m.tilt,sourceBlur);
    float nL=dot(N,L),nV=saturate(dot(N,V));
    float front=saturate(.19+.81*nL);
    float edge=1.-nV;
    float f=1.-ct*sqrt(cl*cv);
    float fresnel=.046+.28*f*f*f*f*f;
    // Surface reflection, then transmission and a broad colored internal reflection.
    float refl=fresnel*lobes.x*(.098+.22*ct)*front;
    float back=.5-.5*phi;
    float trans=lobes.y*back*back*(.095+.305*m.loose)*(.22+.78*edge*edge);
    float internal=lobes.z*(.032+.065*ct)*front;
    float3 dye=sqrt(saturate(m.pigment));
    float3 reflected=refl*(.74+.26*m.loose)+dye*internal;
    // Longer paths inside dense hair absorb more blue and green light.
    float3 absorb=lerp(.27+.73*dye,1.,saturate(m.loose));
    float3 transmitted=dye*trans*absorb;
    float3 volume=m.pigment*(.055+.263*front);
    return irradiance*(cl*(reflected+transmitted)+volume*(.3+.7*cl));
}
#endif
