// Shared by every declarative Studio project. No generated per-scene code.
#include "Rays.hlsl"
#include "Surface.hlsl"
cbuffer StudioTake : register(b0) {float4 a0,a1,a2,a3,clockData,a5,a6,a7,a8,a9,film,lens;};
StructuredBuffer<float4> Lamps:register(t33);
StructuredBuffer<float4> View:register(t34);
StructuredBuffer<float4> Motion:register(t35);
float fractionTime(){
    float frames=View[5].y;
    return frames>1.?saturate((clockData.w+((film.z+.5)*film.w-.5)*View[8].x)/(frames-1.)):0.;
}
float3 spin(float3 d,float3 a,float s,float c){
    return d*c+cross(a,d)*s+a*dot(a,d)*(1.-c);
}
// A rigid transformation preserves the ray parameter. Each material lookup
// uses rest coordinates, including when viewed through another surface.
SomaHit traceWorld(float3 origin,float3 dir,float bias,float end,bool shadow,out float3 rest){
    SomaHit best=(SomaHit)0;best.distance=end;rest=0.;
    float t=fractionTime();
    [loop] for(uint i=0;i<(uint)View[8].z;i++){
        float4 pivot=Motion[3*i+1],axis=Motion[3*i];
        float3 p=origin,d=dir;
        float s=0.,c=1.;
        if(pivot.w>.5){
            sincos(t*axis.w,s,c);
            p=spin(origin-pivot.xyz-t*Motion[3*i+2].xyz,axis.xyz,-s,c)+pivot.xyz;
            d=spin(dir,axis.xyz,-s,c);
        }
        SomaHit h=somaQuery(i,p,d,bias,best.distance,shadow);
        if(h.distance<best.distance){
            best=h;
            if(shadow)break;
            rest=p+d*h.distance;
            if(pivot.w>.5){
                best.normal=spin(best.normal,axis.xyz,s,c);
                best.smoothNormal=spin(best.smoothNormal,axis.xyz,s,c);
                best.tangent=spin(best.tangent,axis.xyz,s,c);
                best.bitangent=spin(best.bitangent,axis.xyz,s,c);
            }
        }
    }
    return best;
}
Texture2D<float4> Environment:register(t1);
Texture2D<float4> Sum:register(t2);
Texture2D<float4> Guide:register(t3);
struct Quad {float4 pos:SV_Position;float2 uv:TEXCOORD0;};
Quad studioVS(uint id:SV_VertexID){
    Quad q;q.uv=float2((id<<1)&2,id&2);q.pos=float4(q.uv*float2(2,-2)+float2(-1,1),.5,1);return q;
}
static const float PI=3.14159265359;
uint mixBits(uint x){x^=x>>16;x*=0x7feb352du;x^=x>>15;x*=0x846ca68bu;return x^(x>>16);}
float rng(uint x){return (mixBits(x)>>8)*(1./16777216.);}
float2 pairSample(uint seed,uint dim){
    // One low-discrepancy disk per dimension. Rotate, reflect and shift the
    // same well-spaced sequence, without multiplying the angular stride.
    uint j=mixBits(seed+dim*0x9e3779b9u);
    float2 v=(film.z+.5)*float2(.7548776662,.56984029);
    if((j & 1u)!=0u)v=v.yx;
    if((j & 2u)!=0u)v.x=-v.x;
    return frac(float2(rng(j),rng(j+173u))+v);
}
float3 background(float3 d){
    float3 env=lerp(View[3].xyz,View[2].xyz,smoothstep(-.6,.9,d.y));
    if(View[5].w>.5){
        float2 uv=float2(frac(.5+atan2(d.x,d.z)/(2.*PI)+View[8].y),.5-asin(clamp(d.y,-1.,1.))/PI);
        float4 sampleEnv=Environment.SampleLevel(sm,uv,0);
        env=sampleEnv.rgb;
        if(View[5].w>1.5)env*=exp2(round(sampleEnv.a*255.)-128.);
    }
    return env*View[2].w;
}
float3 rotateY(float3 d,float t){
    float s,c;sincos(t,s,c);return float3(c*d.x+s*d.z,d.y,c*d.z-s*d.x);
}
void viewRay(Quad q,out float3 o,out float3 d){
    float4 info=View[5];
    float t=fractionTime();
    float4 cam=lerp(View[0],View[6],t),aim=lerp(View[1],View[7],t);
    o=aim.xyz+rotateY(cam.xyz-aim.xyz,t*info.x);
    float3 f=normalize(aim.xyz-o);
    float3 u=normalize(cross(f,abs(f.y)<.9999?float3(0,1,0):float3(0,0,1)));
    float3 v=cross(u,f);
    float2 px=(q.pos.xy+lens.xy-.5*film.xy)*float2(2.,-2.)/film.y;
    float focus=info.z>0.?info.z:length(o-aim.xyz);
    float3 offset=aim.w*(lens.z*u+lens.w*v);
    d=normalize(f+cam.w*(px.x*u+px.y*v)-offset/focus);
    o+=offset;
}
// Parallel, clear panes use a straight connection to the emitter. Each
// crossing contributes exact unpolarized Fresnel loss for an air/glass
// interface. Tint is the normal-incidence transmission of both faces.
// This shadow estimator excludes focused caustics and participating media.
float transmissionF(float cosAir,float eta){
    float c=max(.00001,saturate(cosAir));
    float g=sqrt(max(0.,eta*eta-1.+c*c));
    float s=(c-g)/(c+g);
    float p=(eta*eta*c-g)/(eta*eta*c+g);
    return 1.-.5*(s*s+p*p);
}
float3 visibilityToLight(float3 p,float3 d,float end,float bias){
    float3 rest=0.;
    float3 weight=1.,result=0.;
    if(View[8].w<.5){
        SomaHit blocker=traceWorld(p,d,bias,end,true,rest);
        result=blocker.distance>=end?1.:0.;
    }else [loop]for(uint crossing=0;crossing<16;crossing++){
        SomaHit s=traceWorld(p,d,bias,end,false,rest);
        if(s.distance>=end){result=weight;break;}
        uint base=(uint)(s.material+.5)*8;
        float4 opt=SurfaceData[base+1],col=SurfaceData[base];
        if(opt.z<=0.)break;
        float3 tint=col.xyz;
        uint flags=(uint)SurfaceData[base+7].z;
        if((flags&9u)!=0u){
            float2 atlas=SurfaceData[base+3].zw;
            float2 uv=frac(s.texcoord);uv.y=1.-uv.y;
            uv=lerp(.5/1024.,1.-.5/1024.,uv);
            uv=(uv+float2(fmod(atlas.x,atlas.y),floor(atlas.x/atlas.y)))/atlas.y;
            if((flags&1u)!=0u)tint*=Atlas.SampleLevel(sm,uv,0).rgb;
            if((flags&8u)!=0u)col.w=OrmAtlas.SampleLevel(sm,uv,0).b;
        }
        weight*=sqrt(saturate(tint*opt.z*(1.-col.w)))*transmissionF(abs(dot(s.smoothNormal,d)),opt.y);
        if(max(weight.x,max(weight.y,weight.z))<.0001)break;
        float jump=s.distance+bias;
        end-=jump;p+=d*jump;
        if(end<=bias){result=weight;break;}
    }
    return result;
}
// Sample the visible GGX normal distribution in the tangent frame.
float3 glossyDir(float3 v,float3 n,float a,float2 xi,out float masking){
    float3 T=normalize(cross(abs(n.y)<.999?float3(0,1,0):float3(0,0,1),n));
    float3 B=cross(n,T);
    float nv=max(.0001,dot(n,v));
    float3 vh=normalize(float3(a*dot(v,T),a*dot(v,B),nv));
    float3 t1=vh.z<.99999?normalize(float3(-vh.y,vh.x,0)):float3(1,0,0);
    float3 t2=cross(vh,t1);
    float s,c;sincos(2.*PI*xi.y,s,c);
    float x=sqrt(xi.x)*c;
    float y=lerp(sqrt(saturate(1.-x*x)),sqrt(xi.x)*s,.5*(1.+vh.z));
    float3 h=x*t1+y*t2+sqrt(saturate(1.-x*x-y*y))*vh;
    float3 micro=normalize(a*(h.x*T+h.y*B)+max(.00001,h.z)*n);
    float3 l=reflect(-v,micro);
    float nl=saturate(dot(n,l));
    masking=2.*nl/max(.00001,nl+sqrt(nl*nl*(1.-a*a)+a*a));
    return l;
}
float3 directLight(float3 p,float3 n,float3 v,Finish m,uint seed,float bias){
    float3 sum=0.;
    [loop] for(uint k=0;k<(uint)View[4].x;k++){
        float4 src=Lamps[k*4],intensity=Lamps[k*4+1];
        float3 r=src.xyz-p;
        float2 uv=pairSample(seed,k+1);
        float3 l;float rr,dist,smear,cosLight=1.,lampFraction=1.;
        if(intensity.w>0.){
            float3 u=Lamps[k*4+2].xyz,w=Lamps[k*4+3].xyz;
            // A narrow glossy lobe is easy to miss with uniform lamp sampling.
            // Integrate that part by sampling a visible microfacet instead.
            // The two estimators of the base specular term have complementary weights.
            lampFraction=smoothstep(.14,.38,m.rough);
            float3 emitN=normalize(cross(u,w));
            if(lampFraction<1. && dot(emitN,r)<0.){
                float masking;
                float3 g=glossyDir(v,n,max(.001,m.rough*m.rough),pairSample(seed,k+14),masking);
                float proj=dot(emitN,g);
                if(proj<-.00001 && masking>0.){
                    float path=dot(emitN,r)/proj;
                    float3 hit=path*g-r;
                    if(abs(dot(hit,u))<dot(u,u)&&abs(dot(hit,w))<dot(w,w)){
                        float3 tr=visibilityToLight(p,g,path-bias,bias);
                        float h=saturate(dot(v,normalize(v+g)));
                        float3 F=fresnel(baseF(m),h);
                        float coat=1.-m.coat*fresnel(.04,h).x;
                        sum+=tr*F*masking*coat*(1.-lampFraction)*intensity.xyz/intensity.w;
                    }
                }
            }
            float3 Q=r+(2.*uv.x-1.)*u+(2.*uv.y-1.)*w;
            rr=max(dot(Q,Q),1.e-8);dist=sqrt(rr);l=Q/dist;
            cosLight=saturate(-dot(l,normalize(cross(u,w))));
            // Angular footprint of one sample, converging to zero.
            smear=min(1.,sqrt(intensity.w*film.w/rr)*.60);
        }else{
            rr=max(dot(r,r),1.e-8);
            float angle=min(.99,src.w*rsqrt(rr));
            float3 center=r*rsqrt(rr);
            if(dot(n,center)<-angle)continue;
            l=somaCone(center,uv,angle);
            dist=sqrt(rr)*dot(l,center);
            smear=angle*sqrt(film.w);
        }
        if(cosLight<=0.||dot(n,l)<=0.||dist<=2.*bias)continue;
        float3 vis=visibilityToLight(p,l,dist-bias,bias);
        if(max(vis.x,max(vis.y,vis.z))<=0.)continue;
        sum+=intensity.xyz*vis*brdf(m,n,v,l,smear,lampFraction)*(cosLight/rr);
    }
    return sum;
}
struct Exposed{float4 hdr:SV_Target0;float4 surface:SV_Target1;};
Exposed studioPS(Quad q){
    Exposed outp;outp.surface=0.;
    float3 o,d;viewRay(q,o,d);
    float3 weight=1.,L=0.;
    uint seed=mixBits(uint(q.pos.x)+uint(q.pos.y)*65537u);
    uint limit=(uint)View[4].y;
    float4 medium=1.;int4 owners=-1;
    float scatter=0.;
    [loop] for(uint depth=0;depth<=limit;depth++){
        float bias=View[4].z;
        float3 rest;
        SomaHit h=traceWorld(o,d,bias,1.e7,false,rest);
        if(h.distance>=1.e7){L+=weight*background(d);break;}
        float3 p=o+d*h.distance;
        float3 n=h.smoothNormal;
        Finish m=finishAt(h,rest,n);
        if(dot(n,d)>-.0001||dot(n,h.normal)<.1)n=h.normal;
        if(depth==0)outp.surface=float4(h.smoothNormal,log2(1.+h.distance));
        float3 front=p+h.normal*bias;
        float3 light=directLight(front,n,-d,m,seed+depth*491u,bias*.4);
        float3 local=m.emit+light;
        if(depth>0){
            // Limit fireflies on increasingly diffuse paths. Preserve hue and
            // leave direct light and sharp mirror paths intact.
            float reduce=1.35+30.65*pow(1.-saturate(scatter),5.);
            float peak=max(local.x,max(local.y,local.z));
            local*=min(1.,reduce/max(peak,.00001));
        }
        L+=weight*local;
        if(depth==limit)break;
        float2 xi=pairSample(seed,depth*12+10);
        float nv=saturate(dot(-d,n));
        bool exiting=owners.x==(int)h.material;
        float etaRatio=medium.x/(exiting?medium.y:m.eta);
        float3 F=fresnel(baseF(m),nv);
        if(m.transmit>0. && etaRatio*etaRatio*(1.-nv*nv)>=1.)F=1.;
        F=lerp(F,1.,m.coat*fresnel(.04,nv).x);
        float specChance=clamp(dot(F,float3(.25,.6,.15)),.11,.88);
        if(m.metal>.97||max(F.x,max(F.y,F.z))>.99)specChance=1.;
        weight*=m.ao;
        float pick=pairSample(seed,depth*12+11).x;
        float rough=m.rough*m.rough;
        o=front;
        if(pick<specChance){
            float attenuation;
            d=glossyDir(-d,n,max(.001,rough),xi,attenuation);
            if(dot(d,h.normal)<=0.)break;
            weight*=F*attenuation/specChance;scatter=max(scatter,m.rough);
        }else{
            weight*=(1.-F)*(1.-m.metal)/max(1.e-5,1.-specChance);
            if(pairSample(seed,depth*12+12).x<m.transmit){
                float3 tr=refract(d,n,etaRatio);
                if(dot(tr,tr)<.5)d=reflect(d,n);
                else{
                    d=somaCone(normalize(tr),xi,rough*.5);
                    if(exiting){medium=float4(medium.yzw,1.);owners=int4(owners.yzw,-1);}
                    else{medium=float4(m.eta,medium.xyz);owners=int4((int)h.material,owners.xyz);}
                    o=p-h.normal*bias;weight*=sqrt(m.base);
                }
            }else{scatter=1.;d=somaDiffuse(n,xi);weight*=m.base;if(dot(d,h.normal)<=0.)break;}
        }
        if(max(weight.x,max(weight.y,weight.z))<.001)break;
    }
    outp.hdr=float4(min(L,256.),1.);return outp;
}
float3 filmic(float3 c){
    c=max(c,0.);
    float peak=max(c.r,max(c.g,c.b));
    // Linear toe, continuous shoulder and highlight desaturation.
    float onset=.64;
    if(peak>onset){
        float compressed=1.-(1.-onset)*(1.-onset)/(peak+1.-2.*onset);
        c*=compressed/peak;
        c=lerp(c,compressed,.27*(1.-exp(-.3*(peak-compressed))));
    }
    return saturate(c);
}
float4 developPS(Quad q):SV_Target{
    int2 xy=int2(q.pos.xy);
    float3 c=Sum.Load(int3(xy,0)).rgb*film.w;
    float4 g=Guide.Load(int3(xy,0))*film.w;
    // Suppress isolated positive outliers only on continuous surfaces.
    if(View[4].w>0.){
        float3 avg=0.;float cnt=0.;float highest=0.;
        [unroll]for(int t=0;t<8;t++){
            int2 tap= int2(t%3-1,t/3-1);
            if(t>=4)tap=int2((t+1)%3-1,(t+1)/3-1);
            int2 pick=clamp(xy+tap,0,int2(film.xy)-1);
            float4 edge=Guide.Load(int3(pick,0))*film.w-g;
            if(dot(edge.xyz,edge.xyz)<.001 && abs(edge.w)<.011){
                float3 a=Sum.Load(int3(pick,0)).xyz*film.w;
                highest=max(highest,dot(a,float3(.25,.6,.15)));avg+=a;cnt++;
            }
        }
        float y=dot(c,float3(.25,.6,.15));
        if(cnt>=6.&&y>1.33*highest+.011)c=lerp(c,avg/cnt,.88);
    }
    float3 sum=c;float den=1.;
    if(View[4].w>0.){
        [loop]for(int j=-2;j<=2;j++)[loop]for(int i=-2;i<=2;i++){
            if(i==0&&j==0)continue;
            int2 px=clamp(xy+int2(i,j),0,int2(film.xy)-1);
            float4 k=Guide.Load(int3(px,0))*film.w-g;
            float3 z=Sum.Load(int3(px,0)).xyz*film.w;
            float3 diff=(c-z)/(.08+c+z);
            float w=exp2(-.58*(i*i+j*j)-50.*dot(k.xyz,k.xyz)-120.*abs(k.w)-3.*dot(diff,diff))*View[4].w;
            sum+=w*z;den+=w;
        }
    }
    float3 hdr=sum/den*exp2(View[3].w);
    float3 mapped=filmic(hdr);
    float3 srgb=mapped<=.0031308?12.92*mapped:1.055*pow(max(mapped,1.e-8),1./2.4)-.055;
    return float4(srgb,1.);
}
