// Soma head surface. Coordinates and expression deltas are in metres.
// The first 8 float4s per frame hold transforms and performances. The remaining
// float4s store two position and two normal deltas per animated vertex.
#ifndef SY_HEAD
#define SY_HEAD
#ifndef SY_FACE_LANDMARKS
// Defaults for a stand-alone head. Include the character's generated
// landmarks.hlsl first to use its own sculpt and expression anchors.
static const float syLM_eye=41.5, syLM_aperture=18.55;
static const float syLM_mouthX=31.7, syLM_mouthY=-70.6, syLM_nose=-38., syLM_chin=-104.;
#endif
#include "../../Player/Character/Expression.hlsl"
#ifndef SY_HEAD_SLOT
#define SY_HEAD_SLOT t33
#endif
StructuredBuffer<float4> syHeadData:register(SY_HEAD_SLOT);
float4 syReadHead(uint row,float frame,uint count){
    float t=clamp(frame,0.,float(count-1u));
    uint a=uint(t),b=min(a+1u,count-1u);
    float4 x=lerp(syHeadData[a*8u+row],syHeadData[b*8u+row],frac(t));
    if(row==3u)x.xy=float2(syMean(syCorner),syJaw);
    return x;
}
float syHeadPatch(float2 xy,float2 center,float2 width){
    float2 d=(xy-center)/width;
    return exp(-dot(d,d));
}
// Use this on a mesh from Anatomy.sculpt() before its rigid head transform.
void syShapeHead(inout float3 p,inout float3 n,inout float4 attr,float2 uv,float f,uint frames){
    int k=int(attr.x+.5);
    float2 u=float2(abs(p.x),p.y)*1000.;
    float closure=sySide(syLid,p.x,.014);
    float wide=saturate((syReadHead(3u,f,frames).z-1.)/.19)*(1.-closure);
    float lift=sySide(syCheek,p.x,.021);
    float corner=sySide(syCorner,p.x,.017);
    float sneer=sySide(sySneer,p.x,.009);
    if(attr.w>=0.){
        uint base=8u*frames+4u*uint(attr.w+.5);
        float2 w=(k==6||k==7)?float2(corner,syJaw*(1.-.85*syPress)):float2(closure,wide);
        p+=syHeadData[base].xyz*w.x+syHeadData[base+2u].xyz*w.y;
        n+=syHeadData[base+1u].xyz*w.x+syHeadData[base+3u].xyz*w.y;
    }
    if(k>=1&&k<=3){
        float4 gaze=syReadHead(5u,f,frames);
        float2 offset=p.x<0.?gaze.xy:gaze.zw;
        if(k==1)attr.zw=offset;
        float taper=1.-smoothstep(.43*syLM_aperture,syLM_aperture,abs(abs(p.x)*1000.-syLM_eye));
        float track=(offset.y-.00036)*.44*taper;
        if(k==2)track*=1.-smoothstep(.12,.91,uv.y);
        float lower=k==1?1.-uv.y:k==2?(attr.y<0.?1.-uv.y:0.):(attr.y<0.||attr.y>2.5?1.:0.);
        p.y+=track+.00209*lift*taper*lower*(1.-closure);
        p.z+=.048*track+.00046*lift*taper*lower;
    }else if(k==4){
        float inner=sySide(syInnerBrow,p.x,.012)-.16;
        float outer=sySide(syOuterBrow,p.x,.012)-.18;
        float dy=.0128*lerp(inner,outer,smoothstep(.08,.92,uv.x))-.0012*closure;
        p.y+=dy;
        p.x-=.0021*inner*sign(p.x)*(1.-uv.x);
        p.z+=.00071+dy*.064;
    }
    if(k==0||k==6||k==7){
        float face=smoothstep(.016,.076,p.z);
        float2 d=(u-float2(58.,-31.))*float2(.035,.045);
        float cheek=exp(-dot(d,d))*face*(1.-smoothstep(-22.,-7.,u.y));
        float nasolabial=syHeadPatch(u,float2(18.,syLM_nose-8.),float2(12.,15.))*face;
        float lip=syHeadPatch(u,float2(0.,syLM_mouthY-1.5),float2(43.,16.))*face;
        float anchor=syHeadPatch(u,float2(syLM_mouthX+.6,syLM_mouthY-.8),float2(17.,14.))*face;
        float chin=syHeadPatch(u,float2(0.,syLM_chin),float2(35.,20.))*face;
        float jaw=smoothstep(.047,.115,-p.y)*smoothstep(-.056,.068,p.z);
        p.y-=.0108*syJaw*jaw;
        p.z-=.0043*syJaw*jaw;
        p.y+=.0055*lift*cheek+.0035*sneer*nasolabial+.0037*syChin*chin;
        p.z+=.00325*lift*cheek+.0018*sneer*nasolabial+.0011*syChin*chin;
        n.xy+=float2(.231,.34)*lift*cheek*d*float2(sign(p.x),1.);
#ifdef SY_FACE_RESPONSE
        // Soft-tissue correctives. Couple each cheek to its own mouth corner
        // after sampling all 16 actions at the current shutter time.
        float sync=corner*lift;
        float side=sign(p.x);
        float2 smileCenter=float2(syLM_mouthX+10.,syLM_mouthY+10.);
        float2 md=(u-smileCenter)/float2(18.,22.);
        float pad=exp(-dot(md,md))*face;
        p.xy+=float2(side*.00135,.00204)*sync*pad;
        p.z+=.00152*sync*pad;
        n.xy+=float2(.169*side,.138)*md*sync*pad;
        if(k==0){
            // The rising cheek displaces the nasolabial fold and changes its
            // normal. Local millimeters measure depth, width and position.
            float2 offset=u-float2(syLM_mouthX+6.,syLM_mouthY+7.);
            float2 slope=float2((offset.x+.456*offset.y)/5.6,offset.y/16.);
            float fold=exp(-dot(slope,slope))*sync*face;
            p.z-=.00069*fold;
            n.xy-=float2(side*.246*slope.x,.112*slope.x+.086*slope.y)*fold;
            float2 lower=(u-float2(syLM_eye+8.,-19.))/float2(24.,8.);
            float compress=exp(-dot(lower,lower))*lift*face;
            p.z+=.00118*compress;
            n.xy+=float2(.098*side,.295)*lower*compress;
        }
#endif
        // Keep the dimple and the ends of the lips together as the jaw
        // drops. The lip targets already contain width and height changes.
        float parted=syJaw*(1.-.85*syPress);
        if(k==0){
            p.x+=(.00532*corner-.00367*parted)*sign(p.x)*anchor;
            p.y+=(.00814*corner-.00345*parted)*anchor;
            p.z-=(.00171*corner-.00047*parted)*anchor;
            p.x*=1.-syPurse*.182*saturate(lip+.51*anchor);
            p.z+=.0034*syPurse*lip;
        }else{
            p.x*=1.-syPurse*.182;
            p.y+=.0025*sneer*(k==6?saturate(attr.y):saturate(uv.y))*(1.-abs(uv.x));
            p.y+=.0012*syChin*(1.-abs(uv.x))*(k==6?saturate(-attr.y):1.-uv.y);
            p.z+=syPurse*(.0034*lip+.0013*(1.-abs(uv.x)));
            if(k==6){
                p.y-=attr.y*.00126*syPress*(1.-abs(uv.x));
                p.z+=.00158*syPress*(1.-uv.y);
            }
        }
    }
    n=normalize(n);
}
#endif

