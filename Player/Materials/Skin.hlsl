// Soma skin. The scene provides incident irradiance along each light direction.
// Diffuse energy and surface reflections stay separate through the scattering step.
#ifndef SOMA_SKIN
#define SOMA_SKIN
struct SySkin{
    float3 base,N,V;
    float rough;
    float3 diffuse,specular;
};
SySkin sySkin(float3 albedo,float3 normal,float3 view,float rough,float3 ambient){
    SySkin m;
    m.base=albedo;m.N=normalize(normal);m.V=normalize(view);
    m.rough=clamp(rough,.255,.85);
    m.diffuse=ambient*m.base;
    m.specular=0.;
    return m;
}
float syPow5(float c){float k=c*c;return k*k*c;}
float syGloss(float nh,float nl,float nv,float rough){
    float a=rough*rough,a2=a*a;
    float d=nh*nh*(a2-1.)+1.;
    float g=.5/max(.001,nv*sqrt(nl*nl*(1.-a2)+a2)+nl*sqrt(nv*nv*(1.-a2)+a2));
    return nl*a2*g/(3.14159265*d*d+.000001);
}
void sySkinLight(inout SySkin m,float3 L,float3 power,float visibility,float spread,float translucency){
    float3 N=m.N,V=m.V;
    float3 H=normalize(L+V);
    float raw=dot(N,L);
    float nv=max(.015,dot(N,V)),nl=saturate(raw),nh=saturate(dot(N,H));
    float hv=saturate(dot(H,V));
    float F=.028+.972*syPow5(1.-hv);
    float width=sqrt(m.rough*m.rough+spread*spread);
    float oil=clamp(.66*width,.235,.76);
    float gloss=lerp(syGloss(nh,nl,nv,width),syGloss(nh,nl,nv,oil),.148);
    m.specular+=power*F*gloss*visibility;
    float3 wrap=float3(.125,.069,.045)+spread*.39;
    float3 cosine=saturate((raw+wrap)/(1.+wrap));
    // A soft terminator plus a short transmission term at thin, backlit edges.
    float3 diffuse=cosine*visibility*(1.-F)*.318309886;
    float forward=pow(saturate(dot(-L,V)*.5+.5),4.);
    float edge=saturate(1.-nv);
    float through=translucency*forward*edge*edge*saturate(.35-raw)*(.2+.8*visibility);
    m.diffuse+=power*m.base*(diffuse+float3(.279,.049,.013)*through);
}
float3 syPeachFuzz(float3 N,float3 V,float3 L,float3 color){
    return color*pow(1.-saturate(dot(N,V)),3.3)*saturate(.31+dot(L,N));
}
#endif
