#pragma once
// Lighting schedules are local to one player. The number of shutter samples
// and the weights used by the camera integrator never change.
namespace soma_adaptive {
struct Packet {
    UINT index=0, total=1, enabled=0, selected=15;
    float gains[4]={1,1,1,1};
};
static_assert(sizeof(Packet)==32,"Soma adaptive b5 format");

inline bool requested(){
    if(soma_cgi::fullLighting||soma_cgi::measuring)return false;
    if(const char* flag=getenv("SOMA_ADAPTIVE")){
        if(!_stricmp(flag,"off")||!strcmp(flag,"0"))return false;
        require(!_stricmp(flag,"on")||!strcmp(flag,"1"),"Set SOMA_ADAPTIVE to on or off");
    }
    return true;
}

inline UINT mix(UINT x){
    x^=x>>16;x*=0x7feb352du;x^=x>>15;x*=0x846ca68bu;
    return x^(x>>16);
}
// Divide the shutter into equal-count strata. Test deterministic offsets
// within each stratum to avoid locking onto a single phase of the camera
// jitter (e.g. always taking even indices from a base-2 Halton series).
inline vector<UINT> selectTimes(UINT n,UINT keep,UINT step,bool stratified){
    vector<UINT> result,trial(keep);
    uint64_t best=~uint64_t(0);
    auto digit=[](UINT i,UINT base){
        // First two digits after reflection in the radix point.
        return ((i%base)*base+(i/base)%base)*256/(base*base)+128/(base*base);
    };
    for(UINT run=0;run<48;++run){
        int sums[5]={};
        int bins[5][4]{};
        for(UINT j=0;j<keep;++j){
            UINT a=n*j/keep,b=n*(j+1)/keep;
            UINT i=a+mix(0x79a7u*(run+1u)+j+keep*5741u)%(b-a);
            trial[j]=i;
            UINT radius=stratified?(i*step+n/2)%n:i;
            UINT value[5]={((2*i+1)*128)/n,digit(i+1,2),digit(i+1,3),
                           ((2*radius+1)*128)/n,digit(i+1,5)};
            for(int k=0;k<5;++k){
                sums[k]+=int(value[k])-128;
                ++bins[k][value[k]>>6];
            }
        }
        uint64_t score=0;
        for(int k=0;k<5;++k){
            score+=uint64_t(int64_t(sums[k])*sums[k]);
            for(int hits:bins[k]){
                int err=4*hits-int(keep);
                score+=UINT(err*err)*120ull;
            }
        }
        if(score<best){result=trial;best=score;}
    }
    return result;
}
struct Schedule {
    bool declared=false,enabled=false;
    ComPtr<ID3D11Buffer> cb;
    map<UINT,vector<Packet>> cache;
    void prepare(Render& r,bool cgi){
        if(!declared)return;
        enabled=requested()&&cgi;
        D3D11_BUFFER_DESC desc{};
        desc.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        desc.ByteWidth=sizeof(Packet);
        ok(r.d->CreateBuffer(&desc,nullptr,&cb),"Adaptive lighting b5");
        r.c->VSSetConstantBuffers(5,1,cb.GetAddressOf());
        r.c->PSSetConstantBuffers(5,1,cb.GetAddressOf());
        cerr<<"Adaptive lighting "<<(enabled?"on":"off")<<" minimum 12 samples\n";
    }
    const Packet* begin(UINT n,UINT step,bool stratified){
        if(!declared)return nullptr;
        const bool active=enabled && n>=12u;
        UINT key=n+(active?1024u:0u);
        auto& plan=cache[key];
        if(!plan.empty())return plan.data();
        plan.resize(n);
        for(UINT i=0;i<n;++i){
            Packet& p=plan[i];
            p.index=i;p.total=n;
            if(active){p.enabled=1;p.selected=0;}
        }
        if(active){
            const UINT budget[]={max(4u,(n+5)/6),max(5u,(n+2)/3),(n+1)/2,(3*n+3)/4};
            for(UINT level=0;level<4;++level){
                UINT count=budget[level];
                for(auto& p:plan)p.gains[level]=float(n)/float(count);
                for(UINT i:selectTimes(n,count,step,stratified))plan[i].selected|=1u<<level;
            }
        }
        return plan.data();
    }
};
}
