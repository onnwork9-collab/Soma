#pragma once
#include <charconv>

// The policy belongs to a Player, never a static D3D context. The command
// line override takes precedence over the process environment.
namespace soma_cgi {
inline bool forceOff=false;
inline bool fullLighting=false;
inline bool measuring=false;
inline void options(int& argc,char** argv) {
    while(argc>2){
        const string flag=argv[argc-1];
        if(flag=="--no-cgi")forceOff=true;
        else if(flag=="--no-adaptive")fullLighting=true;
        else break;
        --argc;
    }
}
inline unsigned mask() {
    if(forceOff || measuring)return 0;
    if(auto s=getenv("SOMA_CGI")){
        if(!_stricmp(s,"off")||!strcmp(s,"0"))return 0;
        require(!_stricmp(s,"on")||!strcmp(s,"1"),"Set SOMA_CGI to on or off");
    }
    if(auto s=getenv("SOMA_CGI_MASK")){
        unsigned n=0;const char* end=s+strlen(s);
        auto r=from_chars(s,end,n);
        require(r.ec==errc() && r.ptr==end && n<4096,"SOMA_CGI_MASK must be an integer from 0 to 4095");
        return n;
    }
    return 4095;
}
inline float gain(const char* key) {
    auto s=getenv(key);if(!s)return 1.f;
    char* end=nullptr;float v=strtof(s,&end);
    require(end!=s && !*end && isfinite(v) && v>=0 && v<=10,string(key)+" must be in 0..10");
    return v;
}
struct Packet {
    unsigned bits=0;
    float frame=0,aspect=1,samples=1,particles=1,fog=1,lod=0,fps=24;
    bool has(unsigned i)const{return (bits & (1u<<(i-1)))!=0;}
};
static_assert(sizeof(Packet)==32,"Soma CGI b4");
// RGBE file reader. Accept the usual Radiance scan-line order, modern RLE
// and flat pixels. Bound headers, run lengths and texture dimensions.
struct Dome {
    using Pixel=array<float,4>;
    UINT w=256,h=128;
    vector<Pixel> pixels;
    void load(const fs::path& file){
        require(file.is_absolute() && fs::is_regular_file(file) && fs::file_size(file)<=64u*1024u*1024u,
                "SOMA_HDRI requires the absolute path to a local Radiance .hdr file (max 64 MiB)");
        ifstream in(file,ios::binary);
        auto line=[&](){
            char buf[1024];require(bool(in.getline(buf,sizeof(buf))),"Invalid HDR header");
            string s(buf); if(!s.empty() && s.back()=='\r')s.pop_back();return s;
        };
        string id=line();require(id=="#?RADIANCE"||id=="#?RGBE","Expected Radiance RGBE image");
        bool format=false;
        for(int k=0;;++k){
            require(k<64,"HDR header too long");
            string s=line();if(s.empty())break;
            if(s=="FORMAT=32-bit_rle_rgbe")format=true;
        }
        string y,x;istringstream size(line());size>>y>>h>>x>>w;
        require(format && bool(size) && y=="-Y" && x=="+X" && w>=8 && h>=4 && w<=4096 && h<=2048,
                "Expected FORMAT=32-bit_rle_rgbe, -Y HEIGHT +X WIDTH, 8x4 to 4096x2048");
        pixels.resize(size_t(w)*h);
        using RGBE=array<unsigned char,4>;
        vector<RGBE> row(w);
        auto byte=[&](){int v=in.get();require(v!=EOF,"Truncated HDR scanline");return unsigned(v);};
        for(UINT j=0;j<h;++j){
            require(bool(in.read((char*)row.data(),4)),"Missing HDR scanline");
            if(row[0][0]==2 && row[0][1]==2 && !(row[0][2]&128)){
                require((unsigned(row[0][2])*256u+row[0][3])==w,"HDR scanline length mismatch");
                for(int c=0;c<4;++c)for(unsigned i=0;i<w;){
                    unsigned code=byte(),count=code>128?code-128:code;
                    require(count>0 && count<=w-i,"Invalid HDR run");
                    unsigned value=code>128?byte():0;
                    for(unsigned k=0;k<count;++k)row[i++][c]=(unsigned char)(code>128?value:byte());
                }
            }else require(bool(in.read((char*)(row.data()+1),4*(w-1))),"Truncated flat HDR scanline");
            for(UINT i=0;i<w;i++){
                auto& p=pixels[size_t(j)*w+i];auto& t=row[i];
                const float s=t[3]?ldexpf(1.f,int(t[3])-136):0.f;
                for(int c=0;c<3;++c)p[c]=min(65000.f,t[c]*s);
                p[3]=1.f;
            }
        }
    }
    void studio(){
        // Original, scene-linear high dynamic range lighting map. Several
        // broad emitters give polished surfaces directional highlights.
        pixels.resize(w*h);
        for(unsigned j=0;j<h;j++){
            float alt=(.5f-(j+.5f)/h)*3.14159265f;
            for(unsigned i=0;i<w;i++){
                float az=((i+.5f)/w-.5f)*6.28318531f;
                V v={cosf(az)*cosf(alt),sinf(alt),sinf(az)*cosf(alt)};
                float up=max(0.f,v.y),belt=expf(-v.y*v.y*42.f);
                V rgb=V{.061f,.066f,.074f}+V{.31f,.41f,.56f}*sqrtf(up)+V{.22f,.197f,.185f}*belt;
                auto lobe=[&](V axis,float s){return expf(-s*max(0.f,1.f-(axis.x*v.x+axis.y*v.y+axis.z*v.z)));};
                rgb=rgb+V{1.f,.82f,.62f}*(17.f*lobe(V{-.58f,1,.57f}.unit(),560.f)
                                         +1.3f*lobe(V{-.58f,1,.57f}.unit(),24.f));
                rgb=rgb+V{.54f,.73f,1.f}*(6.f*lobe(V{.86f,.36f,-.6f}.unit(),105.f));
                pixels[j*w+i]={rgb.x,rgb.y,rgb.z,1.f};
            }
        }
    }
    void bind(Render& r,Packet& packet){
        if(auto file=_wgetenv(L"SOMA_HDRI"))load(fs::path(file));else studio();
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width=w;desc.Height=h;desc.Format=DXGI_FORMAT_R32G32B32A32_FLOAT;
        desc.ArraySize=desc.SampleDesc.Count=1;
        desc.BindFlags=D3D11_BIND_SHADER_RESOURCE|D3D11_BIND_RENDER_TARGET;
        desc.MiscFlags=D3D11_RESOURCE_MISC_GENERATE_MIPS;
        ComPtr<ID3D11Texture2D> tex;ComPtr<ID3D11ShaderResourceView> view;
        ok(r.d->CreateTexture2D(&desc,nullptr,&tex),"CGI lighting texture");
        ok(r.d->CreateShaderResourceView(tex.Get(),nullptr,&view),"CGI lighting view");
        r.c->UpdateSubresource(tex.Get(),0,nullptr,pixels.data(),w*sizeof(Pixel),0);
        r.c->GenerateMips(view.Get());tex->GetDesc(&desc);
        packet.lod=float(desc.MipLevels-1);
        D3D11_SAMPLER_DESC sm{};
        sm.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        sm.AddressU=D3D11_TEXTURE_ADDRESS_WRAP;sm.AddressV=sm.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        sm.ComparisonFunc=D3D11_COMPARISON_NEVER;sm.MaxLOD=D3D11_FLOAT32_MAX;
        ComPtr<ID3D11SamplerState> sampler;
        ok(r.d->CreateSamplerState(&sm,&sampler),"CGI lighting sampler");
        r.c->PSSetSamplers(15,1,sampler.GetAddressOf());
        r.c->PSSetShaderResources(102,1,view.GetAddressOf());
    }
};

// Old compiled scenes own their shading. Apply only a display grade after
// their final pass. Never reinterpret a data buffer as a color image.
struct LegacyGrade {
    Image scratch;
    ComPtr<ID3D11VertexShader> vs;
    ComPtr<ID3D11PixelShader> ps;
    void prepare(Render& r){
        const char* src=R"cg(
            Texture2D<float4> film:register(t103);
            float4 vert(uint k:SV_VertexID):SV_POSITION {
                return float4(float2((k<<1)&2,k&2)*float2(2,-2)+float2(-1,1),0,1);
            }
            float4 grade(float4 p:SV_POSITION):SV_TARGET {
                float4 c=film.Load(int3(p.xy,0));
                float y=dot(c.rgb,float3(.2126,.7152,.0722));
                float h=smoothstep(.29,.82,y);
                float3 tint=lerp(float3(.968,.991,1.027),float3(1.023,1.005,.978),h);
                float3 adjusted=(lerp(y.xxx,c.rgb,1.022)-.39)*1.045+.39;
                return float4(lerp(c.rgb,saturate(adjusted*tint),saturate(6.*min(y,1.-y))),c.a);
            }
        )cg";
        auto compile=[&](const char* entry,const char* model){
            ComPtr<ID3DBlob> code,error;
            auto hr=D3DCompile(src,strlen(src),"Soma compatibility grade",nullptr,nullptr,entry,model,
                               D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&error);
            if(FAILED(hr)&&error)throw runtime_error((const char*)error->GetBufferPointer());
            ok(hr,"Compile CGI compatibility grade");return code;
        };
        auto v=compile("vert","vs_5_0"),p=compile("grade","ps_5_0");
        ok(r.d->CreateVertexShader(v->GetBufferPointer(),v->GetBufferSize(),nullptr,&vs),"CGI grade VS");
        ok(r.d->CreatePixelShader(p->GetBufferPointer(),p->GetBufferSize(),nullptr,&ps),"CGI grade PS");
        scratch=r.make(r.W,r.H,DXGI_FORMAT_R8G8B8A8_UNORM);
    }
    void apply(Render& r){
        r.c->CopyResource(scratch.tex.Get(),r.color.tex.Get());
        r.viewport(r.W,r.H);
        r.c->OMSetRenderTargets(1,r.color.rtv.GetAddressOf(),nullptr);
        r.c->IASetInputLayout(nullptr);r.c->VSSetShader(vs.Get(),nullptr,0);
        r.c->PSSetShader(ps.Get(),nullptr,0);
        r.c->PSSetShaderResources(103,1,scratch.srv.GetAddressOf());
        r.c->Draw(3,0);
        ID3D11ShaderResourceView* none=nullptr;
        r.c->PSSetShaderResources(103,1,&none);r.c->OMSetRenderTargets(0,nullptr,nullptr);
    }
};
}
