// Soma 2.2. A separate stream for facial actions. All frames use the same layout.
// The vertex and pixel programs share one interpolated pose, including on shutter samples.
#pragma once
struct ExpressionTrack {
    struct Pose {float action[16];};
    static_assert(sizeof(Pose)==64,"Expression register layout");
    vector<Pose> data;
    ComPtr<ID3D11Buffer> cb;
    void read(istringstream& ss,int first,int last,const string& where){
        int slot=-1;
        string path,extra;
        require(data.empty()&&first>=0&&last>=first&&last-first<500000 &&
                bool(ss>>slot>>path)&&slot==2&&!(ss>>extra),where+" expected one expression 2 file after range");
        ss.clear();
        ifstream in(path,ios::binary|ios::ate);
        size_t count=size_t(last-first)+1;
        require(in&&in.tellg()==streamoff(count*sizeof(Pose)),where+" expression data must have 16 floats per frame");
        data.resize(count);
        in.seekg(0);
        require(bool(in.read(reinterpret_cast<char*>(data.data()),count*sizeof(Pose))),where+" expression read failed");
        for(const auto& pose:data)
            for(float p:pose.action)
                require(isfinite(p)&&p>=0.f&&p<=1.f,where+" expression weight outside 0..1");
    }
    // Harmonic-mean slopes preserve an exact hold or a local maximum, including a closed lid.
    static float slope(float a,float b){
        return a*b>0.f?2.f*a*b/(a+b):0.f;
    }
    void sample(ID3D11DeviceContext* context,float t)const{
        int end=int(data.size())-1;
        t=clamp(t,0.f,float(end));
        int i=int(t);
        const Pose& p=data[max(0,i-1)];
        const Pose& a=data[i];
        const Pose& b=data[min(i+1,end)];
        const Pose& n=data[min(i+2,end)];
        float f=t-i,h=f*f*(3.f-2.f*f),s=f*(1.f-f);
        Pose out;
        for(int j=0;j<16;++j){
            float x=a.action[j],y=b.action[j],d=y-x;
            float left=slope(x-p.action[j],d),right=slope(d,n.action[j]-y);
            out.action[j]=clamp(x+h*d+s*((1.f-f)*left-f*right),min(x,y),max(x,y));
        }
        context->UpdateSubresource(cb.Get(),0,nullptr,&out,0,0);
    }
};
