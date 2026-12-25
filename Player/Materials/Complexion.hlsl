// Soma. Surface properties in linear RGB, independent of the scene or lights.
// The chart is in millimetres on a resting surface. Call from the pixel shader.
#ifndef SOMA_COMPLEXION
#define SOMA_COMPLEXION
struct SyComplexion {
    float3 color;
    float3 normal;
    float roughness;
    float scatterMeters;
};
float syDermHash(float2 id){
    float3 a=frac(id.xyx*float3(.12317,.13791,.10389));
    a+=dot(a,a.yzx+21.79);
    return frac((a.x+a.y)*a.z);
}
// Cubic interpolation and the two derivatives in chart space. Zero mean.
float3 syDermBand(float2 p,float pitch,float pixelMM){
    float2 g=p/pitch,b=floor(g),f=frac(g),u=f*f*(3.-2.*f);
    float x=syDermHash(b),y=syDermHash(b+float2(1.,0.));
    float z=syDermHash(b+float2(0.,1.)),w=syDermHash(b+1.);
    float h=lerp(lerp(x,y,u.x),lerp(z,w,u.x),u.y);
    float2 slope=6.*f*(1.-f)*float2(lerp(y-x,w-z,u.y),lerp(z-x,w-y,u.x));
    return float3(h-.5,slope)*(1.-smoothstep(.47,1.26,pixelMM/pitch));
}
// A pigment deposit is a soft elliptical spot. Widen it for a distant camera
// and reduce its amplitude by the original to filtered area ratio.
float syPigmentSpot(float2 p,float pitch,float pixelMM){
    float2 cell=floor(p/pitch);
    float q=syDermHash(cell+7.3);
    float2 center=.19+.62*float2(syDermHash(cell+.153),syDermHash(cell+23.9));
    float2 v=(frac(p/pitch)-center)*pitch;
    v.x+=v.y*.26;
    v.y*=1.+.29*(q-.5);
    float sigma=pitch*(.028+.068*syDermHash(cell+52.8));
    float a=sigma*sigma;
    float f=a+.17*pixelMM*pixelMM;
    return smoothstep(.63,.962,q)*a/f*exp(-.5*dot(v,v)/f)*(1.-smoothstep(.14,.38,pixelMM/pitch));
}
// Inputs t and b are orthonormal tangent directions in the space of N.
// Flush, pigment and oil are masks. The pigment mask controls freckles.
SyComplexion syComplexion(float2 chart,float3 N,float3 t,float3 b,float3 base,
                         float flush,float pigment,float oil,float detail,float radiusMeters){
    SyComplexion o;
    float2 dx=ddx(chart),dy=ddy(chart);
    float footprint=sqrt(max(dot(dx,dx),dot(dy,dy)));
    float3 broad=syDermBand(chart+31.,19.5,footprint);
    float2 st=chart+1.57*broad.yz;
    float3 mid=syDermBand(st-8.,6.23,footprint);
    float3 fine=syDermBand(chart+5.,1.94,footprint);
    float3 pores=syDermBand(chart-12.,.54,footprint);
    float freckle=syPigmentSpot(st,6.31,footprint)+.56*syPigmentSpot(chart+2.78,3.86,footprint);
    float red=saturate(flush*(1.+.49*mid.x+.18*fine.x)+.063*broad.x);
    float melanin=detail*(.24*broad.x+.117*mid.x+.094*fine.x+.062*pores.x);
    float3 attenuation=exp2(-float3(.73,1.,1.22)*(melanin+.83*saturate(pigment)*freckle));
    o.color=base*attenuation*lerp(1.,float3(1.093,.68,.71),red);
    float2 slope=detail*(.016*mid.yz+.033*fine.yz+.071*pores.yz);
    o.normal=normalize(N-t*slope.x-b*slope.y);
    o.roughness=clamp(.623-.157*saturate(oil)+detail*(.059*broad.x+.059*mid.x+.084*fine.x+.091*pores.x),.36,.78);
    o.scatterMeters=radiusMeters*(.94+.16*red);
    return o;
}
#endif
