// Input is scene-linear light. The four samples approximate the small core of
// a diffusion filter. The other three scales come from linear HDR light buffers.
#ifndef SOMA_FILM
#define SOMA_FILM
// Include Controls.hlsl before this file.
float3 syFilmOptics(Texture2D<float4> linearImage,SamplerState samplerLinear,
        float2 uv,float2 resolution,float invSamples,float3 narrow,float3 medium,float3 broad){
    float2 q=uv-.5;
    float2 r=1./resolution;
    float size=clamp(resolution.y/1080.,.86,2.45);
    float2 dx=float2(size*r.x, .5*size*r.y);
    float2 dy=float2(-.5*size*r.x,size*r.y);
    float3 beam=linearImage.SampleLevel(samplerLinear,uv,0).rgb;
    float3 flanks=linearImage.SampleLevel(samplerLinear,uv+dx,0).rgb+
                  linearImage.SampleLevel(samplerLinear,uv-dx,0).rgb+
                  linearImage.SampleLevel(samplerLinear,uv+dy,0).rgb+
                  linearImage.SampleLevel(samplerLinear,uv-dy,0).rgb;
    float3 light=(.74*beam+.065*flanks)*invSamples;
    float3 glare=.119*narrow+.073*medium+.052*broad;
    float3 halo=float3(.056,.014,.006)*(medium+.28*broad);
    return max(0.,lerp(beam*invSamples,light*.888+glare+halo,syOpticsGain));
}
float3 syFilmResponse(float3 linearColor,float ev,float balance,float2 lensUV,float grain){
    float r2=dot(lensUV,lensUV);
    float vignette=exp2(-1.54*r2-2.046*r2*r2);
    float3 x=max(0.,linearColor*vignette*exp2(ev+balance*float3(.54,0.,-.54)));
    float lum=dot(x,float3(.222,.707,.071));
    // Lower chroma gradually as the medium reaches white.
    float3 color=lerp(lum.xxx,x,.882-.241*smoothstep(.83,5.,lum));
    color*=lerp(float3(.973,1.029,1.041),float3(1.041,1.,.954),smoothstep(.036,.398,lum));
    float3 c=(color*(2.34*color+.031))/(color*(2.27*color+.54)+.152);
    c=pow(saturate(c),.454545);
    c=saturate(1.074*c-.026);
    c+=float3(.015,.034,.046)*(1.-c)*(1.-c);
    return saturate(c*.982+.007+grain*(.008+.011*saturate(1.-lum)));
}
#endif
