#pragma once
// Native per-shot calibration for the RGBA8 display target. Include after Player.
#include <deque>
#include <locale>

namespace soma_quality {

// Each group examines a 32 x 32 tile. Four independent copies of the local
// histogram reduce contention on zero, the most frequent channel error.
static constexpr char histogramSource[] = R"HLSL(
Texture2D<float4> baseline : register(t0);
Texture2D<float4> candidate : register(t1);
RWStructuredBuffer<uint> totals : register(u0);
groupshared uint tile[1024];
[numthreads(16,16,1)]
void main(uint3 threadId:SV_DispatchThreadID, uint index:SV_GroupIndex) {
    [unroll] for (uint k=0;k<4;k++) tile[index+k*256]=0;
    GroupMemoryBarrierWithGroupSync();
    uint w,h;
    baseline.GetDimensions(w,h);
    uint offset=(index&3u)*256u;
    [unroll] for (uint y=0;y<2;y++) {
        [unroll] for (uint x=0;x<2;x++) {
            uint2 p=threadId.xy*2+uint2(x,y);
            if (p.x<w && p.y<h) {
                float3 delta=abs(baseline.Load(int3(p,0)).rgb-candidate.Load(int3(p,0)).rgb);
                uint3 error=uint3(round(delta*255.0));
                InterlockedAdd(tile[offset+error.x],1u);
                InterlockedAdd(tile[offset+error.y],1u);
                InterlockedAdd(tile[offset+error.z],1u);
            }
        }
    }
    GroupMemoryBarrierWithGroupSync();
    uint n=tile[index]+tile[index+256]+tile[index+512]+tile[index+768];
    if (n!=0) InterlockedAdd(totals[index],n);
}
)HLSL";

struct Limits {double mae,rmse,p99;};
struct Metrics {
    double mae,rmse;
    int p99;
    bool passes(const Limits& limits) const {
        return mae<=limits.mae && rmse<=limits.rmse && p99<=limits.p99;
    }
    double risk(const Limits& limits) const {
        return std::max({mae/std::max(1.e-10,limits.mae),
                         rmse/std::max(1.e-10,limits.rmse),
                         p99/std::max(1.e-10,limits.p99)});
    }
};

struct Snapshot {
    ComPtr<ID3D11Texture2D> texture;
    ComPtr<ID3D11ShaderResourceView> view;
};

class Evaluator {
    Player& p;
    const int reference;
    const size_t capacity;
    std::map<int,Snapshot> cache;
    std::deque<int> order;
    Snapshot candidate;
    ComPtr<ID3D11ComputeShader> shader;
    ComPtr<ID3D11Buffer> counts,staging;
    ComPtr<ID3D11UnorderedAccessView> writeView;

    void capture(Snapshot& target,int frame,int samples) {
        if (!target.texture) {
            D3D11_TEXTURE2D_DESC desc{};
            p.color.tex->GetDesc(&desc);
            require(desc.Format==DXGI_FORMAT_R8G8B8A8_UNORM,"Expected an RGBA8 display target");
            desc.BindFlags=D3D11_BIND_SHADER_RESOURCE;
            desc.MiscFlags=0;
            ok(p.d->CreateTexture2D(&desc,nullptr,&target.texture),"Quality snapshot");
            ok(p.d->CreateShaderResourceView(target.texture.Get(),nullptr,&target.view),"Quality snapshot view");
        }
        // A group marked once must be valid at every independently sampled frame.
        for(auto& g:p.groups) g.done=false;
        p.renderFrame(frame,samples);
        p.c->CopyResource(target.texture.Get(),p.color.tex.Get());
        ++calls;
    }

    Metrics compare(const Snapshot& baseline) {
        const UINT zero[4]={};
        p.c->ClearUnorderedAccessViewUint(writeView.Get(),zero);
        ID3D11ShaderResourceView* inputs[]={baseline.view.Get(),candidate.view.Get()};
        p.c->CSSetShader(shader.Get(),nullptr,0);
        p.c->CSSetShaderResources(0,2,inputs);
        p.c->CSSetUnorderedAccessViews(0,1,writeView.GetAddressOf(),nullptr);
        p.c->Dispatch((p.W+31)/32,(p.H+31)/32,1);
        ID3D11ShaderResourceView* none[2]={};
        ID3D11UnorderedAccessView* empty=nullptr;
        p.c->CSSetUnorderedAccessViews(0,1,&empty,nullptr);
        p.c->CSSetShaderResources(0,2,none);
        p.c->CSSetShader(nullptr,nullptr,0);
        p.c->CopyResource(staging.Get(),counts.Get());
        D3D11_MAPPED_SUBRESOURCE map{};
        ok(p.c->Map(staging.Get(),0,D3D11_MAP_READ,0,&map),"Read error histogram");
        auto bins=static_cast<const uint32_t*>(map.pData);
        const uint64_t expected=uint64_t(p.W)*p.H*3;
        uint64_t sum=0,squares=0,n=0;
        int p99=-1;
        for (uint64_t k=0;k<256;k++) {
            sum+=k*bins[k];
            squares+=k*k*bins[k];
            n+=bins[k];
            if(p99<0 && 100*n>=99*expected) p99=int(k);
        }
        p.c->Unmap(staging.Get(),0);
        require(n==expected && p99>=0,"Incomplete RGB histogram");
        // Match the five decimal places in the Astra interface before comparing.
        auto precision=[](double x){
            std::ostringstream out;
            out.imbue(std::locale::classic());
            out<<std::fixed<<std::setprecision(5)<<x;
            double rounded;
            std::istringstream in(out.str());
            in.imbue(std::locale::classic());
            in>>rounded;
            return rounded;
        };
        return {precision(double(sum)/n),precision(std::sqrt(double(squares)/n)),p99};
    }

public:
    int calls=0;
    Evaluator(Player& player,int ref):p(player),reference(ref),
        capacity(std::max<size_t>(1,(384ull*1024*1024)/(size_t(p.W)*p.H*4))) {
        ComPtr<ID3DBlob> code,errors;
        HRESULT hr=D3DCompile(histogramSource,sizeof(histogramSource)-1,"quality.h",nullptr,nullptr,
                              "main","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3|D3DCOMPILE_ENABLE_STRICTNESS,
                              0,&code,&errors);
        if(FAILED(hr)&&errors) throw std::runtime_error(static_cast<const char*>(errors->GetBufferPointer()));
        ok(hr,"Compile quality histogram");
        ok(p.d->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),"Quality shader");
        D3D11_BUFFER_DESC desc{};
        desc.ByteWidth=256*sizeof(uint32_t);
        desc.BindFlags=D3D11_BIND_UNORDERED_ACCESS;
        desc.StructureByteStride=sizeof(uint32_t);
        desc.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
        ok(p.d->CreateBuffer(&desc,nullptr,&counts),"Quality histogram");
        D3D11_UNORDERED_ACCESS_VIEW_DESC view{};
        view.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;
        view.Buffer.NumElements=256;
        ok(p.d->CreateUnorderedAccessView(counts.Get(),&view,&writeView),"Quality histogram view");
        desc={};
        desc.ByteWidth=256*sizeof(uint32_t);
        desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        desc.Usage=D3D11_USAGE_STAGING;
        ok(p.d->CreateBuffer(&desc,nullptr,&staging),"Histogram staging");
    }
    Metrics measure(int f,int level) {
        auto it=cache.find(f);
        if (it==cache.end()) {
            Snapshot base;
            if(cache.size()==capacity){
                const int old=order.front();
                order.pop_front();
                base=std::move(cache.at(old));
                cache.erase(old);
            }
            // Compare every candidate to a full-lighting reference.
            bool saved=p.adaptive.enabled;
            p.adaptive.enabled=false;
            capture(base,f,reference);
            p.adaptive.enabled=saved;
            it=cache.emplace(f,std::move(base)).first;
            order.push_back(f);
        }
        capture(candidate,f,level);
        return compare(it->second);
    }
};

inline std::string quote(const std::string& s) {
    std::ostringstream out;
    out<<'"';
    for(unsigned char c:s) {
        if(c=='"'||c=='\\') out<<'\\'<<char(c);
        else if(c<32||c>=127) out<<"\\u00"<<std::hex<<std::setw(2)<<std::setfill('0')<<int(c);
        else out<<char(c);
    }
    out<<'"';
    return out.str();
}
} // namespace soma_quality

inline int chooseSamples(Player& p,int first,int last,int reference,const std::vector<int>& levels,
                         std::ostream& report,const std::string& scene="",
                         double maeLimit=.95,double rmsLimit=2.,double p99Limit=8.) {
    using namespace soma_quality;
    const double start=now();
    require(first>=p.startFrame && last<=p.stopFrame && last>=first,"Invalid quality range");
    require(reference>=2 && reference<=512,"Expected a quality reference from 2 through 512");
    for(double limit:{maeLimit,rmsLimit,p99Limit})
        require(std::isfinite(limit)&&limit>=0,"Expected finite nonnegative quality limits");
    const Limits limits{maeLimit,rmsLimit,p99Limit};
    std::set<int> candidates;
    for(int n:levels) {
        require(n>=1 && n<=512,"Expected a sample count from 1 through 512");
        if(n<reference) candidates.insert(n);
    }
    auto positions=[&](std::initializer_list<double> offsets) {
        std::set<int> unique;
        for(double t:offsets) unique.insert(first+int(std::nearbyint((last-first)*t)));
        return std::vector<int>(unique.begin(),unique.end());
    };
    auto probes=positions({0,.24,.52,.78,1});
    auto holds=positions({.125,.36,.37,.66,.90});
    holds.erase(std::remove_if(holds.begin(),holds.end(),[&](int f){
        return std::binary_search(probes.begin(),probes.end(),f);
    }),holds.end());
    // On an articulated shot, also sample the strongest endpoint motion in
    // each quarter. Bound the CPU cost on long scenes. No GPU readback needed.
    std::vector<int> fast;
    if(!p.skins.empty()&&last>first&&p.shutter>0){
        const int quarters=std::min(4,last-first+1);
        for(int q=0;q<quarters;q++){
            int lo=first+(last-first+1)*q/quarters;
            int hi=first+(last-first+1)*(q+1)/quarters;
            int best=-1;double peak=0;
            for(int f=lo;f<hi;f+=std::max(1,(hi-lo+1023)/1024)){
                double score=0;
                for(auto& entry:p.skins){
                    auto& anim=entry.second.skeleton;
                    float t=float(f-p.first);
                    auto a=anim.evaluate(std::max(0.f,t-.5f));
                    auto& b=anim.evaluate(std::min(float(anim.frames-1),t+.5f));
                    for(size_t id=0;id<b.size();++id){
                        V tip=anim.bones[id].tip;
                        V v=b[id].point(tip)-a[id].point(tip);
                        score=std::max(score,double(v.x)*v.x+double(v.y)*v.y+double(v.z)*v.z);
                    }
                }
                if(score>peak){best=f;peak=score;}
            }
            if(best>=0&&std::find(probes.begin(),probes.end(),best)==probes.end()
                &&std::find(holds.begin(),holds.end(),best)==holds.end()){
                fast.push_back(best);holds.push_back(best);
            }
        }
    }
    const bool evaluateLighting=p.adaptive.enabled && reference>=12;
    if(evaluateLighting)candidates.insert(reference);
    bool passed=false;
    int choice=reference,calls=0;
    std::map<std::pair<int,int>,Metrics> tested;
    std::vector<std::pair<int,int>> history;
    if(!candidates.empty()) {
        Evaluator eval(p,reference);
        auto measure=[&](int f,int n){
            auto pair=std::make_pair(f,n);
            auto it=tested.find(pair);
            if(it!=tested.end()) return it->second;
            auto m=eval.measure(f,n);
            history.push_back(pair);
            tested.emplace(pair,m);
            return m;
        };
        std::vector<int> order{probes.front(),probes[probes.size()/2],probes.back()};
        order.erase(std::unique(order.begin(),order.end()),order.end());
        std::map<int,double> risk;
        for(int f:order) risk[f]=measure(f,*candidates.begin()).risk(limits);
        std::stable_sort(order.begin(),order.end(),[&](int a,int b){return risk.at(a)>risk.at(b);});
        for(int f:probes) if(!risk.count(f)) order.push_back(f);
        order.insert(order.end(),fast.begin(),fast.end());
        for(int f:holds) if(std::find(fast.begin(),fast.end(),f)==fast.end())order.push_back(f);
        for(int n:candidates) {
            if(std::all_of(order.begin(),order.end(),[&](int f){return measure(f,n).passes(limits);})){
                choice=n;passed=true;
                break;
            }
        }
        calls=eval.calls;
        for(auto& g:p.groups) g.done=false;
    }
    // If the final candidate fails, use the full reference in auto mode.
    if(evaluateLighting&&!passed)p.adaptive.enabled=false;
    std::ostringstream json;
    json.imbue(std::locale::classic());
    auto list=[&](const auto& frames) {
        json<<'[';
        for(size_t i=0;i<frames.size();++i) json<<(i?",":"")<<frames[i];
        json<<']';
    };
    json<<std::setprecision(16)<<"{\"scene\":"<<quote(scene)<<",\"width\":"<<p.W<<",\"height\":"<<p.H
        <<",\"first\":"<<first<<",\"last\":"<<last<<",\"samples\":"<<choice<<",\"reference\":"<<reference
        <<",\"limits\":{\"mae\":"<<maeLimit<<",\"rmse\":"<<rmsLimit<<",\"p99\":"<<p99Limit
        <<"},\"adaptive_chosen\":"<<(p.adaptive.enabled&&choice>=12?"true":"false")
        <<",\"adaptive_fallback\":"<<(evaluateLighting&&!passed?"true":"false")
        <<",\"calibration_renders\":"<<calls<<",\"policy\":\"early exit\",\"probes\":";
    list(probes);
    json<<",\"confirmation\":";
    list(holds);json<<",\"motion_probes\":";list(fast);
    json<<",\"tests\":["<<std::fixed<<std::setprecision(5);
    bool comma=false;
    for(auto key:history) {
        auto m=tested.at(key);
        json<<(comma?",":"")<<"{\"frame\":"<<key.first<<",\"samples\":"<<key.second
            <<",\"mae\":"<<m.mae<<",\"rmse\":"<<m.rmse<<",\"p99\":"<<m.p99<<"}";
        comma=true;
    }
    json<<"],\"elapsed_s\":"<<std::setprecision(3)<<now()-start
        <<",\"backend\":\"D3D11\",\"histogram_bytes_read\":"<<1024*history.size()<<"}";
    report<<json.str()<<'\n';
    return choice;
}
