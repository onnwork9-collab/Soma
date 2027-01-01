// All data in linear RGB. Each object uses the same eight rows.
StructuredBuffer<float4> SurfaceData:register(t32);
Texture2D<float4> Atlas:register(t0);
Texture2D<float4> NormalAtlas:register(t4);
Texture2D<float4> OrmAtlas:register(t5);
SamplerState sm:register(s0);
struct Finish {
    float3 base,emit,axis; float metal,rough,eta,transmit,coat,ao,brush;
};
float hash31(float3 p){
    p=frac(p*float3(.1031,.11369,.13787));
    p+=dot(p,p.yzx+19.19);
    return frac((p.x+p.y)*p.z);
}
float noise3(float3 x){
    float3 p=floor(x),f=frac(x);f=f*f*(3.-2.*f);
    float4 a=float4(hash31(p),hash31(p+float3(1,0,0)),hash31(p+float3(0,1,0)),hash31(p+float3(1,1,0)));
    p.z++;
    float4 b=float4(hash31(p),hash31(p+float3(1,0,0)),hash31(p+float3(0,1,0)),hash31(p+float3(1,1,0)));
    float4 c=lerp(a,b,f.z);float2 k=lerp(c.xz,c.yw,f.x);
    return lerp(k.x,k.y,f.y);
}
float textureGrain(float3 p,int code,float2 uv){
    float result=.5;
    if(code==4){
        float2 k=uv*float2(402.,278.);
        float2 a=sin(k*6.2831853);
        result=.38+.29*(a.x*a.y)+.23*noise3(p*65.);
    }else{
    float a=noise3(p*2.8);
    float b=noise3(p*10.3+2.4*a);
    float c=noise3(p*53.+4.*b);
    if(code==3){
        float3 w=p*float3(.34,2.4,2.4);
        float r=length(w.yz+float2(2.1,-.34))+.06*noise3(w*1.45)+.07*noise3(w*4.);
        float v=frac(6.*r);
        result=.47*noise3(w*float3(2.,57.,28.))+.32*smoothstep(.12,.51,v)+.21*b;
    }
    else if(code==5)result= .25*a+.2*b+.55*c-.75*smoothstep(.815,.94,c);
    else if(code==6)result= .18*a+.23*b+.28*c+.31*noise3(p*225.)-1.3*smoothstep(.74,.92,c);
    else result=.33*a+.35*b+.32*c-.5*pow(saturate(1.-abs(2.*b-.9)),16.);
    }
    return result;
}
// Leather relief follows the cells of a pebbled surface. The first and
// second nearest seeds determine both the recessed line and its slope.
float3 leatherRelief(float2 uv){
    float2 shape=uv*float2(94.,128.);
    float2 cell=floor(shape),part=frac(shape);
    float first=9.,second=9.;float2 v1=0.,v2=0.;
    [unroll]for(int y=-1;y<=1;y++)[unroll]for(int x=-1;x<=1;x++){
        float2 k=float2(x,y),id=cell+k;
        float2 jitter=float2(hash31(float3(id,1.)),hash31(float3(id,7.)));
        float2 vec=k+.15+.7*jitter-part;
        float ds=dot(vec,vec);
        if(ds<first){second=first;v2=v1;first=ds;v1=vec;}
        else if(ds<second){second=ds;v2=vec;}
    }
    float diff=sqrt(second)-sqrt(first);
    float edge=1.-smoothstep(.015,.17,diff);
    float2 slope=lerp(v1,(v2-v1)*1.35,edge);
    float fine=noise3(float3(shape*3.7,2.4))-.5;
    float pebble=.26*(.32-first)-.53*edge+.18*fine;
    return float3(pebble,slope*float2(.51,.65));
}
Finish finishAt(SomaHit h,float3 world,inout float3 n){
    uint i=(uint)(h.material+.5)*8;
    float4 c=SurfaceData[i],f=SurfaceData[i+1],e=SurfaceData[i+2],s=SurfaceData[i+3];
    uint flags=(uint)(SurfaceData[i+7].z+.5);
    Finish m;m.base=c.rgb;m.metal=c.w;m.rough=f.x;m.eta=f.y;m.transmit=f.z;m.coat=f.w;m.emit=e.xyz;
    m.ao=1.;m.brush=0.;m.axis=0.;
    // Orient the tangent frame using the mesh UV derivatives. Discard the
    // component parallel to the shading normal to permit smoothed normals.
    float3 T=h.tangent-n*dot(n,h.tangent);
    bool framed=dot(T,T)>1.e-20 && dot(h.bitangent,h.bitangent)>1.e-20;
    if(framed) T=normalize(T);
    else T=normalize(cross(abs(n.z)<.999?float3(0,0,1):float3(0,1,0),n));
    float3 B=cross(n,T);
    if(dot(B,h.bitangent)<0.)B=-B;
    if(s.z>=0.){
        float2 uv=frac(h.texcoord);
        uv.y=1.-uv.y;
        // Sample from pixel centre to pixel centre. No bilinear leaks at seams.
        uv=lerp(.5/1024.,1.-.5/1024.,uv);
        float2 cell=float2(fmod(s.z,s.w),floor(s.z/s.w));
        uv=(uv+cell)/s.w;
        if((flags&1u)!=0u)m.base*=Atlas.SampleLevel(sm,uv,0).rgb;
        if((flags&2u)!=0u && framed){
            float3 slope=NormalAtlas.SampleLevel(sm,uv,0).xyz;
            slope.xy=clamp((255.*slope.xy-128.)/127.,-1.,1.);
            slope.z=max(.001,slope.z*2.-1.);
            n=normalize(T*slope.x+B*slope.y+n*slope.z);
        }
        if((flags&28u)!=0u){
            float3 orm=OrmAtlas.SampleLevel(sm,uv,0).rgb;
            if((flags&4u)!=0u)m.rough=clamp(orm.g,.025,1.);
            if((flags&8u)!=0u)m.metal=orm.b;
            if((flags&16u)!=0u)m.ao=orm.r;
        }
    }
    if(e.w>.5 && s.y>0.){
        float4 p=float4(world,1.);
        float3 q=float3(dot(p,SurfaceData[i+4]),dot(p,SurfaceData[i+5]),dot(p,SurfaceData[i+6]))*s.x;
        float2 uv=framed?h.texcoord*s.x:q.xy;
        float grain;float3 perturb;
        [branch]if(e.w==7.){
            float3 leather=leatherRelief(uv);
            grain=leather.x;
            perturb=leather.y*T+leather.z*B;
        }else if(e.w==1.){
            float3 strokes=float3(uv*float2(5.,682.),.65);
            grain=.68*noise3(strokes)+.32*noise3(strokes*float3(1.9,.31,1.))-.5;
            float slope=noise3(strokes+float3(0.,.4,0.))-noise3(strokes-float3(0.,.4,0.));
            perturb=B*slope*.41;
            m.brush=framed?saturate(s.y*4.5):0.;
        }else{
            grain=textureGrain(q,(int)e.w,uv)-.5;
            perturb=(grain*T+(noise3(q*113.)-.5)*B)*.32;
        }
        if((flags&1u)==0u)m.base=saturate(m.base*(1.+2.15*s.y*grain));
        if((flags&4u)==0u)m.rough=clamp(m.rough+grain*s.y*(e.w==7.?-.52:.77),.025,1.);
        if((flags&2u)==0u)n=normalize(n+perturb*s.y);
        m.axis=normalize(T-dot(T,n)*n);
    }
    return m;
}
// Direct anisotropic GGX distribution and correlated Smith masking. The two
// roughness axes follow and cross the brush marks of the mesh UV frame.
float brushSpec(Finish m,float3 n,float3 h,float3 v,float3 l,float nl,float nv,float nh,float alpha,float angle){
    float aspect=lerp(1.,.45,m.brush);
    float2 a2=max(1.e-6,alpha*alpha*float2(aspect,1./aspect)+.15*angle*angle);
    float3 axisB=cross(n,m.axis);
    float2 H=float2(dot(m.axis,h),dot(axisB,h));
    float2 V=float2(dot(m.axis,v),dot(axisB,v));
    float2 L=float2(dot(m.axis,l),dot(axisB,l));
    float denom=dot(H,H/a2)+nh*nh;
    float D=1./max(1.e-8,3.14159265*sqrt(a2.x*a2.y)*denom*denom);
    float mask=nl*sqrt(nv*nv+dot(V,V*a2))+nv*sqrt(nl*nl+dot(L,L*a2));
    return D*.5/max(mask,.0001);
}
float3 fresnel(float3 f0,float v){float x=1.-saturate(v);float xx=x*x;return f0+(1.-f0)*xx*xx*x;}
float3 baseF(Finish m){float f=(1.-m.eta)/(1.+m.eta);return lerp(f*f,m.base,m.metal);}
float distribution(float nh,float a2){float w=nh*nh*(a2-1.)+1.;return a2/(3.14159265*w*w+1e-9);}
float visibility(float nl,float nv,float a2){
    float v=nl*sqrt(nv*nv*(1.-a2)+a2),l=nv*sqrt(nl*nl*(1.-a2)+a2);
    return .5/max(v+l,.0001);
}
// Approximate the source's projected solid angle in the specular lobe.
float3 brdf(Finish m,float3 n,float3 v,float3 l,float angle,float lampFraction){
    float3 h=normalize(v+l);
    float nl=saturate(dot(n,l)),nv=max(.0001,dot(n,v)),nh=saturate(dot(n,h)),vh=saturate(dot(v,h));
    float a=max(m.rough*m.rough,.002),a2=min(1.,a*a+.15*angle*angle);
    float3 F=fresnel(baseF(m),vh);
    float3 diff=(1.-m.metal)*(1.-m.transmit)*m.base*(1.-F)/3.14159265;
    float3 spec=F*distribution(nh,a2)*visibility(nl,nv,a2);
    if(m.brush>0.)spec=F*brushSpec(m,n,h,v,l,nl,nv,nh,a,angle);
    float acoat=.0012+.18*angle*angle;
    float clear=m.coat*fresnel(.04,vh).x;
    return nl*((1.-clear)*(diff+spec*lampFraction)+clear*distribution(nh,acoat)*visibility(nl,nv,acoat));
}
