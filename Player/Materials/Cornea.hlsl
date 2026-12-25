// Soma eye material. All directions are in an orthonormal eye frame.
// The +Z axis points out of the head. XY distances use one iris radius.
#ifndef SOMA_CORNEA_HLSL
#define SOMA_CORNEA_HLSL
struct SomaEye {
    float2 position;     // Corneal surface relative to the center of the eye opening.
    float2 gaze;         // Projected position of the iris center.
    float2 aperture;     // Lid coordinates, inner to outer and bottom to top.
    float3 view;
    float pupil;         // Radius relative to the iris.
    float3 pigment;      // Linear color at the lightest part of the iris.
    float3 sclera;
    float3 coolDir, warmDir, fillDir;
    float3 cool, warm, fill;   // Incident light, in linear RGB.
};
float seHash(float2 v){
    float3 q=frac(v.xyx*float3(.1341,.1339,.1453));
    q+=dot(q,q.yzx+25.37);
    return frac(q.z*(q.x+q.y));
}
float seNoise(float2 v){
    float2 p=floor(v),t=frac(v);
    t=t*t*(3.-2.*t);
    return lerp(lerp(seHash(p),seHash(p+float2(1.,0.)),t.x),
                lerp(seHash(p+float2(0.,1.)),seHash(p+1.),t.x),t.y);
}
float3 somaCornea(SomaEye e){
    float2 q=e.position-e.gaze;
    float3 V=e.view;
    // Refract a ray into a spherical cap and intersect a recessed iris plane.
    // The finite cap merges into the outer globe near the limbus.
    float2 cap=(e.position-e.gaze*.59)*.596;
    float3 N=normalize(float3(cap,sqrt(max(.056,1.-dot(cap,cap)))));
    float3 ray=refract(-V,N,.728);
    float dz=.235*max(0.,1.-dot(q,q)*.88);
    float2 iris=q+ray.xy*(dz/max(.36,-ray.z));
    iris+=e.gaze*(.119*dot(iris,e.gaze));
    float r=max(.0001,length(iris));
    float aa=clamp(.48*fwidth(r),.012,.12);
    float pupil=1.-smoothstep(e.pupil-.016-aa,e.pupil+.016+aa,r);
    float edge=1.-smoothstep(.962-aa,1.015+aa,r);
    // Continuous iris fibers across the angular seam.
    float2 polar=iris/r;
    float strands=seNoise(polar*30.+iris*2.31);
    float broad=seNoise(polar*7.7+iris*1.84);
    float folds=seNoise(polar*17.15-iris*4.09);
    float fiber=(.45*broad+.31*folds+.24*strands);
    fiber=lerp(fiber,.5,smoothstep(.034,.105,aa));
    float collarette=exp2(-130.*pow(abs(r-e.pupil-.105-.13*(broad-.5)),2.));
    float3 body=e.pigment*(.13+1.19*fiber*fiber+.22*collarette);
    float irisLight=saturate(.45-dot(iris,float2(.21,.98))*.74);
    body*=.11+irisLight*.88;
    body=lerp(body,float3(.012,.0049,.0031),smoothstep(.709,1.018,r));
    body=lerp(body,float3(.0023,.0017,.0024),pupil);
    float x=e.aperture.x,y=e.aperture.y;
    float corners=min(x,1.-x);
    float3 white=lerp(float3(.412,.151,.099),e.sclera,smoothstep(.005,.32,corners));
    float3 scleraN=normalize(float3(.44*e.position,1.));
    white*=.289+.46*e.cool*saturate(.19+.81*dot(scleraN,e.coolDir))+
             .44*e.warm*saturate(.19+.81*dot(scleraN,e.warmDir));
    float3 c=lerp(white,body,edge);
    float lid=1.-smoothstep(.03,.65,1.-y);
    float socket=smoothstep(.008,.34,corners);
    c*=lerp(float3(.316,.206,.163),1.,socket)*lerp(1.,float3(.34,.244,.237),lid);
    c*=.76+.24*smoothstep(.007,.168,y);
    // Reflect the wide window and a second, smaller warm light in the wet surface.
    float3 R=reflect(-V,N);
    float fresnel=.021+.979*pow(saturate(1.-dot(V,N)),5.);
    float3 W=e.coolDir;
    float3 side=normalize(cross(abs(W.y)<.98?float3(0.,1.,0.):float3(0.,0.,1.),W));
    float3 top=cross(W,side);
    float2 uv=float2(dot(R,side),dot(R,top));
    float pane=smoothstep(.57,.91,dot(R,W))*
        (1.-smoothstep(.33,.56,abs(uv.x)))*(1.-smoothstep(.17,.34,abs(uv.y)));
    float divider=smoothstep(.016,.084,abs(uv.x+.118));
    float shine=exp2(178.*(dot(R,W)-1.));
    float bulb=exp2(157.*(dot(R,e.warmDir)-1.));
    float warmHalo=exp2(13.*(dot(R,e.warmDir)-1.));
    float fillHit=dot(R,e.fillDir);
    float3 reflected=e.cool*(4.6*pane*(.21+.79*divider)+68.*shine)+e.warm*(25.*bulb+1.7*warmHalo);
    reflected+=e.fill*(37.*exp2(233.*(fillHit-1.))+1.32*exp2(19.*(fillHit-1.)));
    float wet=smoothstep(.016,.196,1.-y)*smoothstep(0.,.139,y)*smoothstep(.02,.22,corners);
    c+=reflected*wet*min(.068,fresnel);
    float meniscus=exp2(-pow(abs(y-.046)*40.,2.))*sin(x*3.141593);
    c+=meniscus*e.warm*(.027+.083*saturate(.25+R.x));
    return max(0.,c);
}
#endif
