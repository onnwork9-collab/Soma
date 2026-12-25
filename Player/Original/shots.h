// Camera, body and articulation tracks. Frame zero is the first frame at 24 Hz.
struct Shot{
    F position,right,up,forward;
    F center,rotX,rotY,rotZ;
    F flap,hand,viewport,jitter;
};
int cut(int n){return n<43?0:n<115?1:n<132?2:n<154?3:n<177?4:n<217?5:n<247?6:n<282?7:n<339?8:9;}
int budget(int f){constexpr int count[]={40,56,40,40,72,64,128,160,64,1};return count[cut(f)];}
float ease(float a,float b,float x){
    float s=clamp((x-a)/(b-a),0.f,1.f);return s*s*(3-2*s);
}
float curve(float t,initializer_list<float> v){
    auto f=v.begin();int last=v.size()-2;
    if(t<f[0])return f[1];if(t>=f[last])return f[last+1];
    int j=0;while(j+2<last&&t>=f[j+2])j+=2;
    float dt=f[j+2]-f[j],u=(t-f[j])/dt,m=(f[j+3]-f[j+1])/dt;
    float a=(j>0)?(f[j+1]-f[j-1])/(f[j]-f[j-2]):0;
    float b=(j+2<last)?(f[j+5]-f[j+3])/(f[j+4]-f[j+2]):0;
    a=(a*m>0)?2.f*a*m/(a+m):0;b=(b*m>0)?2.f*b*m/(b+m):0;
    return f[j+1]+dt*u*(a+u*(3*m-2*a-b+u*(a+b-2*m)));
}
float halton(int i,int b){
    float r=0,div=1;while(i){div/=b;r+=div*(i%b);i/=b;}return r;
}
float dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
Shot pose(int frame,int j,int count,int width,int height){
    Shot s{};float pi=3.14159265359f;
    int id=cut(frame);
    float r=sqrtf((j+.5f)/count),ang=2.3999632f*j+.11f;
    if(count==1) s.jitter={};
    else s.jitter={{halton(j+1,2)-.5f,halton(j+1,3)-.5f,r*cosf(ang)},r*sinf(ang)};
    float dt=count==1?0:((j+.5f)/count-.5f);
    float n=frame+dt*(id==5?1.55f:id==3?.37f:id==4?.68f:id==8?.47f:.51f);
    auto k=[&](initializer_list<float> keys){return curve(n,keys);};
    s.viewport={{float(width),float(height),float(id)},1.f/count};
    auto camera=[&](V target,V direction,float w,float f,float aperture,float bias,float roll,bool vertical=false){
        V z=direction.unit(),x=(vertical?V{0,1,0}:V{0,0,1}).cross(z).unit(),y=z.cross(x).unit();
        float dist=w*f;
        s.position={target+z*dist,w};
        s.right={x*cosf(roll)+y*sinf(roll),dist};
        s.up={y*cosf(roll)-x*sinf(roll),dist+bias};
        s.forward={z*(-1),aperture};
    };
    auto rot=[&](float pitch,float bank,float yaw){
        float a=cosf(yaw),b=sinf(yaw),c=cosf(bank),d=sinf(bank),e=cosf(pitch),g=sinf(pitch);
        s.rotX.v={a*c,b*c,-d};s.rotY.v={a*d*g-b*e,b*d*g+a*e,c*g};
        s.rotZ.v={a*d*e+b*g,b*d*e-a*g,c*e};
    };
    rot(0,0,0);
    s.center.w=n;s.flap.w=.56f;
    if(id==0||id==2){
        float w=id==0?k({7,16,13,15.35,22,13.62,26,12.8,42,12.96}):k({114,13.49,120,14.82,127,13.52,131,14.2});
        float y=id==0?k({5,-15,8,-8.05,9,-6.38,11,-4.97,13,-3.21,16,-1.34,19,-.46,23,-.04,29,-.012,36,.015,42,-.04}):k({115,.15,120,.32,125,-.16,128,.01,131,1.16});
        s.center.v={0,y,0};
        float f=id==0?k({8,-.04,12,-.908,14,-.876,19,-.454,25,-.051,32,.02,40,.16,43,.27}):k({114,.46,120,-.57,126,.12,132,.978});
        float flex=id==0?k({9,-.88,14,-.55,20,-.27,27,-.06,35,.028,40,.114}):k({114,.57,119,-.57,126,.19,133,.48});
        s.flap.v={f,flex,0};
        rot(.037f*sinf(n*.34f),.057f*sinf(n*.425f),.01f*sinf(n*.335f));
        camera({0,-2.22,0},{0,0,1},w,3.18,.153f,0,0,true);
    }else if(id==1){
        float u=(n-43)/71;
        float x=2.356f+.172f*u,y=.05f+.031f*u,z=.134f+.0065f*u+.016f*u*u;
        camera({x,y,z},{.21f+.059f*u,.43f-.1f*u,1},.661f-.023f*u,1.71,.035f,.004f+.005f*cosf(5.72f*u+.94f),.147f+.053f*u,true);
    }else if(id==4||id==5){
        float w=k({154,16.43,160,12.71,166,9.43,172,9.57,177,8.1,183,6.84,191,4.51,195,3.37,205,2.81,216,2.58});
        float f=k({154,-.078,156,.314,160,1.282,162,1.32,169,-.558,172,-.59,177,1.15,181,1.38,185,1.01,191,1.14,194,1.019,198,.64,204,.317,211,.124,217,.52});
        rot(k({154,.17,162,.26,168,.059,172,.09,178,.335,187,.294,193,.162,211,.069,217,.107}),
            k({154,-.681,161,-.319,169,.48,176,-.21,186,-.06,191,.11,195,.372,199,.89,211,1.038,217,.969}),-pi/2+.092f*sinf(.258f*n)+.23f*ease(193,201,n));
        // Integrate a second, time-offset exposure as the lens passes over the insect.
        if(id==5 && j%5<2){
            float q=ease(180,200,n)*(.64f+.18f*cosf(.36f*n)+.24f*sinf(j*4.49f));
            f+=.583f*q;
            s.center.v={-.11f*q,.018f,.203f*q};
            auto tilt=[&](V a){float t=q*.32f;return V{a.x*cosf(t)-a.z*sinf(t),a.y,a.x*sinf(t)+a.z*cosf(t)};};
            s.rotX.v=tilt(s.rotX.v);s.rotY.v=tilt(s.rotY.v);s.rotZ.v=tilt(s.rotZ.v);
        }
        s.flap.v={f,.53f*sinf(.36f*(n-159)),0};
        float yn=k({154,-.021,161,.045,166,-.037,169,-.113,172,-.054,179,.014,189,.071,196,-.022,206,.021,217,.018});
        float xn=k({154,-.128,161,-.155,166,-.185,171,-.144,179,-.12,190,-.104,195,-.073,216,-.027});
        float aperture=k({154,.45,157,1.18,160,.68,165,.36,172,.17,183,.16,194,.223,205,.174,216,.163});
        float bias=k({154,-.6,157,-9.8,161,-.33,164,2.74,166,-.27,172,-.3,178,-.05,190,0});
        camera({w*xn,0,w*yn},{.121f*cosf(n*.17f),-1,.28f+.13f*sinf(n*.2f)+.188f*ease(190,203,n)},w,2.12,aperture,bias,0);
    }else if(id==6){
        float u=(n-217)/29;
        float w=.173f-.019f*u, radius=.0941f;
        V eyeCenter={.135f,.415f,.026f};
        V dir=V{.91f,.33f-.23f*u,.19f+.06f*u}.unit();
        camera(eyeCenter,dir,w,2.39,.016f,0,-.26f+.065f*u);
        float x=.041f-.019f*u,y=.061f+.012f*u;
        V glint=eyeCenter+s.right.v*x+s.up.v*y+dir*sqrtf(radius*radius-x*x-y*y);
        s.position.v=glint + dir*s.right.w - s.right.v*(w*(.208f-.633f*u))+s.up.v*(w*.5625f*(-.087f+.636f*u));
    }else if(id==7){
        float u=(n-247)/34;
        float w=4.92f-1.62f*u;
        camera({0,0,0},{-.51f+.19f*u,-1,-.97f},w,1.86f,.378f,-.379f,1.888f-.08f*u);
        s.position.v=V{-.28f,0,-.33f} - s.right.v*((.064f+.141f*u)*w) + s.up.v*((-.02f+.162f*u*u)*w) - s.forward.v*s.right.w;
    }else if(id==8){
        float a=ease(282,307,n),rest=ease(312,317,n);
        float dip=k({315,0,318,-.059,321,.011,327,0});
        s.hand={{dip,.34f*(1-a),1-rest},a};
        float x=k({282,-3.34,288,-3.124,293,-2.66,298,-1.712,302,-1.232,307,-.808,311,-.436,315,-.076,317,0});
        float z=k({282,1.99,288,2.13,293,1.942,298,1.574,304,.874,308,.843,312,.916,315,.352,316,.319});
        s.center.v={x,0,z+dip};
        s.flap={{k({282,-.709,290,-.861,294,-.507,299,.973,304,-.136,307,-.23,309,.073,313,.756,316,.977,319,.982,324,1.053,332,.984,338,.951}),k({282,-.39,289,-.6,294,.81,300,-.24,307,-.48,311,.51,315,-.19,321,.17,331,-.075,338,-.035}),ease(313,320,n)},.56f+.09f*ease(308,316,n)};
        rot(k({282,.293,292,.217,299,.174,304,.183,310,.217,314,.116,316,0}),k({282,-.11,290,-.071,299,-.076,304,-.063,309,-.053,317,0}),-pi/2+k({282,-.033,289,.054,294,-.187,299,-.213,303,-.132,308,-.19,314,.09,317,.104,324,.073,332,.095,338,.106}));
        float lift=k({288,0,298,.613,305,0,312,.274,317,.024});
        camera({-1.98f+1.184f*a,0,.625f+.033f*a+lift*.923f},{-.116f*(1-a),-1,.112f-.077f*a},14.8f-2.4f*a+1.26f*lift,2.45f,2.14f-1.37f*a-.361f*rest,-.237f,0);
    }
    return s;
}
