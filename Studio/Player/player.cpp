// The scene player reuses the original Soma Flight runtime below.
// Reuse its mesh, texture, D3D, ATG, readback, blend and full-screen functions.
#define main originalFlightEntry
#include "Original/native.cpp"
#undef main
#include <map>
#include <set>
#include <cstring>
#include <tuple>
#include <numeric>
using namespace std;
struct Key {float v[48];};
struct Exposure {Key left,center,right;};
struct Op {
    string color,z,vert,pix,action;
    vector<string> objects;
    vector<pair<int,string>> inputs;
    // Keep the first color output separate for compatibility with the inspection API.
    vector<string> secondary;
};
struct Group{
    int first,last,limit;
    string track,rate;
    vector<Op> commands;
    bool done=false;
};
struct Output {
    Image image;
    int w=0,h=0;
    ComPtr<ID3D11UnorderedAccessView> volume;
    bool mipChain=false;
};
vector<char> bytes(const string &file){
    ifstream f(file,ios::binary|ios::ate);
    auto n=f.tellg();if(n<=0||n>67108864)throw runtime_error("Read "+file);
    vector<char> a((size_t)n);f.seekg(0);
    if(!f.read(a.data(),a.size()))throw runtime_error("Cannot load "+file);
    return a;
}
void require(bool test,const string &message){if(!test)throw runtime_error(message);}
#include "../Native/cgi.h"
#include "../Native/adaptive.h"
#include "../Native/skin.h"
#include "../Native/expression.h"
#include "../Native/ray_mesh.h"
#include "../Native/creases.h"
static bool useProxy=false;
struct Player: Flight {
    soma_ray::Refit refit;
    map<string,motion::Skin> skins;
    map<string,soma_crease::Mesh> creaseMeshes;
    ComPtr<ID3D11ComputeShader> poseShader,dualShader;
    ExpressionTrack expressions;
    float poseTime=0;
    float shutter=.5f;
    bool stratifiedLens=false, indexedSamples=false;
    soma_cgi::Packet look;
    soma_adaptive::Schedule adaptive;
    soma_cgi::LegacyGrade compatibility;
    ComPtr<ID3D11Buffer> lookBuffer;
    bool integrated=false;
    void prepareLook(){
        if(integrated){
            look.aspect=float(W)/H;
            if(look.has(5))soma_cgi::Dome().bind(*this,look);
            if(look.has(9))look.particles=soma_cgi::gain("SOMA_PARTICLES");
            if(look.has(10))look.fog=soma_cgi::gain("SOMA_FOG");
            lookBuffer=buffer(sizeof(look),D3D11_BIND_CONSTANT_BUFFER,nullptr);
            c->VSSetConstantBuffers(4,1,lookBuffer.GetAddressOf());
            c->PSSetConstantBuffers(4,1,lookBuffer.GetAddressOf());
        }else if(look.has(12))compatibility.prepare(*this);
        adaptive.prepare(*this,look.bits!=0);
        cerr<<"CGI mask "<<look.bits<<(integrated?" integrated":" compatibility")<<"\n";
    }
    ComPtr<ID3D11Buffer> lightingControls;
    #include "../Native/volume.h"
    void transportControls(istringstream& ss, const string& where){
        require(!lightingControls,where+" duplicate transport controls");
        float scale[4]={};
        for(float& x:scale){
            ss>>x;
            require(bool(ss)&&isfinite(x)&&x>=0.f&&x<=2.f,where+" transport expected four gains in 0..2");
        }
        string extra;
        require(!(ss>>extra),where+" too many transport controls");
        ss.clear();
        lightingControls=buffer(sizeof(scale),D3D11_BIND_CONSTANT_BUFFER,scale);
        c->PSSetConstantBuffers(1,1,lightingControls.GetAddressOf());
        cerr<<"Transport scatter "<<scale[0]<<" contact "<<scale[1]<<" bounce "<<scale[2]<<" optics "<<scale[3]<<"\n";
    }
    ComPtr<ID3D11SamplerState> depthComparison;
    void shadowSampler(int slot){
        require(slot>=1 && slot<16,"Comparison sampler must use s1..s15");
        if(!depthComparison){
            D3D11_SAMPLER_DESC q{};
            q.Filter=D3D11_FILTER_COMPARISON_MIN_MAG_LINEAR_MIP_POINT;
            q.AddressU=q.AddressV=q.AddressW=D3D11_TEXTURE_ADDRESS_BORDER;
            q.BorderColor[0]=q.BorderColor[1]=q.BorderColor[2]=q.BorderColor[3]=1.f;
            q.ComparisonFunc=D3D11_COMPARISON_LESS_EQUAL;
            q.MaxLOD=D3D11_FLOAT32_MAX;
            ok(d->CreateSamplerState(&q,&depthComparison),"Comparison sampler");
        }
        c->PSSetSamplers(slot,1,depthComparison.GetAddressOf());
    }
    // All attachments share one visibility test. Reject ambiguous passes before submission.
    void validateTargets(Op& op,const string& where){
        size_t pos=op.color.find('+');
        if(pos!=string::npos){
            string list=op.color;
            op.color=list.substr(0,pos);
            require(op.color!="-",where+" missing primary color");
            while(pos!=string::npos){
                size_t next=list.find('+',pos+1);
                op.secondary.push_back(list.substr(pos+1,next-pos-1));
                pos=next;
            }
        }
        require(op.secondary.size()<D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT,where+" too many color targets");
        set<string> used;
        int w=0,h=0;
        auto attachment=[&](const string& key,bool depth){
            require(outputs.count(key)!=0&&used.insert(key).second,where+" unknown or duplicate target "+key);
            const auto& a=outputs.at(key);
            require(depth ? a.image.dsv.Get()!=nullptr : a.image.rtv.Get()!=nullptr,where+" wrong target type "+key);
            if(w==0){w=a.w;h=a.h;}
            require(w==a.w&&h==a.h,where+" attachment size mismatch at "+key);
        };
        if(op.color!="-")attachment(op.color,false);
        for(const string& k:op.secondary)attachment(k,false);
        if(op.z!="-")attachment(op.z,true);
        require(!used.empty(),where+" no targets");
        for(auto& input:op.inputs)
            require(!used.count(input.second),where+" cannot sample and write "+input.second);
    }
    bool guide=useProxy;
    int first=-1,last=-1,startFrame,stopFrame;
    map<string,Mesh> shapes;
    map<string,Image> textures;
    map<string,Output> outputs;
    map<string,ComPtr<ID3D11VertexShader>> verts;
    map<string,ComPtr<ID3D11PixelShader>> pixels;
    map<string,vector<Exposure>> tracks;
    map<int,int> samples;
    vector<Group> groups;
    vector<string> programs;
    vector<tuple<int,int,string,string>> assets;
    string cache;
    SIZE_T videoMemory=0;
    bool software=false;
    void deviceSetup(int width,int height=0){
        W=width;H=height?height:width*9/16;
        const char* mode=getenv("SOMA_DEVICE");
        software=mode&&_stricmp(mode,"warp")==0;
        require(!mode||software||_stricmp(mode,"hardware")==0,"Set SOMA_DEVICE to hardware or warp");
        D3D_FEATURE_LEVEL level=D3D_FEATURE_LEVEL_11_0;
        ok(D3D11CreateDevice(nullptr,software?D3D_DRIVER_TYPE_WARP:D3D_DRIVER_TYPE_HARDWARE,0,0,&level,1,D3D11_SDK_VERSION,&d,nullptr,&c),"Direct3D 11");
        ComPtr<IDXGIDevice> dx;ok(d.As(&dx),"DXGI");
        ComPtr<IDXGIAdapter> adapter;ok(dx->GetAdapter(&adapter),"Adapter");
        DXGI_ADAPTER_DESC desc{};ok(adapter->GetDesc(&desc),"Description");
        videoMemory=desc.DedicatedVideoMemory;
        char utf8[640]{};
        WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,utf8,sizeof(utf8),nullptr,nullptr);
        device=utf8;
        for(char& ch:device)if((unsigned char)ch<32)ch=' ';
        cerr<<device<<"  "<<W<<"x"<<H<<"\n";
        cb=buffer(sizeof(Key),D3D11_BIND_CONSTANT_BUFFER,nullptr);
        c->VSSetConstantBuffers(0,1,cb.GetAddressOf());c->PSSetConstantBuffers(0,1,cb.GetAddressOf());
        D3D11_RASTERIZER_DESC r{};r.CullMode=D3D11_CULL_NONE;r.FillMode=D3D11_FILL_SOLID;r.DepthClipEnable=TRUE;
        ok(d->CreateRasterizerState(&r,&raster),"Rasterizer");c->RSSetState(raster.Get());
        D3D11_SAMPLER_DESC sampler{};sampler.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        sampler.ComparisonFunc=D3D11_COMPARISON_NEVER;sampler.MaxLOD=D3D11_FLOAT32_MAX;
        ok(d->CreateSamplerState(&sampler,&linear),"Sampler");c->PSSetSamplers(0,1,linear.GetAddressOf());
        D3D11_BLEND_DESC descBlend{};auto& a=descBlend.RenderTarget[0];
        a.BlendEnable=TRUE;a.SrcBlend=a.SrcBlendAlpha=a.DestBlend=a.DestBlendAlpha=D3D11_BLEND_ONE;
        a.BlendOp=a.BlendOpAlpha=D3D11_BLEND_OP_ADD;a.RenderTargetWriteMask=D3D11_COLOR_WRITE_ENABLE_ALL;
        ok(d->CreateBlendState(&descBlend,&plus),"Additive blend");
        c->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        color=make(W,H,DXGI_FORMAT_R8G8B8A8_UNORM);one=staging(1,1);copy=staging(W,H);
        outputs["display"]={color,(int)W,(int)H};
    }
    void shader(const string &kind,const string &name,const string &file){
        auto raw=bytes(file);
        if(kind=="compute")ok(d->CreateComputeShader(raw.data(),raw.size(),0,&volumeKernels[name]),name.c_str());
        else if(kind=="pixel")ok(d->CreatePixelShader(raw.data(),raw.size(),0,&pixels[name]),name.c_str());
        else if(kind=="quad")ok(d->CreateVertexShader(raw.data(),raw.size(),0,&quad),name.c_str());
        else{
            ok(d->CreateVertexShader(raw.data(),raw.size(),0,&verts[name]),name.c_str());
            if(!layout){
                D3D11_INPUT_ELEMENT_DESC fields[]={
                    {"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D11_INPUT_PER_VERTEX_DATA,0},
                    {"NORMAL",0,DXGI_FORMAT_R32G32B32_FLOAT,0,12,D3D11_INPUT_PER_VERTEX_DATA,0},
                    {"TEXCOORD",0,DXGI_FORMAT_R32G32_FLOAT,0,24,D3D11_INPUT_PER_VERTEX_DATA,0},
                    {"TEXCOORD",1,DXGI_FORMAT_R32G32B32A32_FLOAT,0,32,D3D11_INPUT_PER_VERTEX_DATA,0}};
                ok(d->CreateInputLayout(fields,4,raw.data(),raw.size(),&layout),"Mesh layout");
            }
        }
    }
    void createTarget(string alias,string fmt,int w,int h){
        if(w<=0)w=W/max(1,-w);if(h<=0)h=H/max(1,-h);
        require(w>0&&h>0&&w<=16384&&h<=16384,"Target dimensions");
        DXGI_FORMAT format=fmt=="unorm"?DXGI_FORMAT_R8G8B8A8_UNORM:fmt=="z"?DXGI_FORMAT_R32_TYPELESS:fmt=="float"?DXGI_FORMAT_R32G32B32A32_FLOAT:fmt=="half"?DXGI_FORMAT_R16G16B16A16_FLOAT:fmt=="rgb"?DXGI_FORMAT_R11G11B10_FLOAT:DXGI_FORMAT_UNKNOWN;
        require(format!=DXGI_FORMAT_UNKNOWN,"Unknown format "+fmt);
        outputs[alias]={make(w,h,format,fmt=="z",true),w,h};
    }
    // Reflection sources are ordinary color attachments at level zero. Their
    // shader views span every mip, including the last texel for odd dimensions.
    void createProbe(istringstream& in,const string& where){
        string name,extra;
        int w=0,h=0;
        require(bool(in>>name>>w>>h)&&!(in>>extra)&&name!="-"&&
                name.find_first_of("+=")==string::npos&&!outputs.count(name)&&
                w>0&&h>0&&w<=16384&&h<=16384,
                where+" expected probe unique_name width[1..16384] height[1..16384]");
        in.clear();
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width=w;desc.Height=h;desc.MipLevels=0;
        desc.ArraySize=desc.SampleDesc.Count=1;
        desc.Format=DXGI_FORMAT_R16G16B16A16_FLOAT;
        desc.BindFlags=D3D11_BIND_RENDER_TARGET|D3D11_BIND_SHADER_RESOURCE;
        desc.MiscFlags=D3D11_RESOURCE_MISC_GENERATE_MIPS;
        UINT support=0;
        ok(d->CheckFormatSupport(desc.Format,&support),"Probe support");
        require((support&D3D11_FORMAT_SUPPORT_MIP_AUTOGEN)!=0,where+" RGBA16F mip generation unavailable");
        Output probe{};
        probe.w=w;probe.h=h;probe.mipChain=true;
        auto& im=probe.image;
        ok(d->CreateTexture2D(&desc,nullptr,&im.tex),"Probe texture");
        ok(d->CreateRenderTargetView(im.tex.Get(),nullptr,&im.rtv),"Probe color view");
        ok(d->CreateShaderResourceView(im.tex.Get(),nullptr,&im.srv),"Probe sample view");
        outputs.emplace(name,move(probe));
    }
    void parse(const string &file,int minFrame,int maxFrame,bool verify){
        look.bits=soma_cgi::mask();
        startFrame=minFrame;stopFrame=maxFrame;
        ifstream f(file);require(f.good(),"Scene not found: "+file);
        string line,word;int lineNumber=0;
        map<int,string> sources,fields;
        set<int> colorSlots;
        map<string,motion::Spec> rigs;
        map<string,string> guides;
        set<string> declared,animatedSources;
        map<string,string> raySources;
        vector<tuple<string,UINT,UINT,bool,bool,bool>> rayRequests;
        map<string,pair<float,vector<UINT>>> creaseRequests;
        map<int,tuple<int,string,string,string>> weights;
        set<int> inputSlots;
        string lookup,packed,decoder,ref;
        while(getline(f,line)){
            ++lineNumber;
            istringstream ss(line);
            if(line=="# soma_cgi 1")integrated=true;
            if(line=="# soma_adaptive 1")adaptive.declared=true;
            if(!(ss>>word)||word[0]=='#')continue;
            string error=file+" line "+to_string(lineNumber);
            if(word=="range"){
                require(expressions.data.empty(),error+" range after expression");
                ss>>first>>last;require(first>=0&&first<=minFrame&&last>=maxFrame&&last-first<500000,error+" frame out of range");
            }else if(word=="samples"){
                int p,q,n;ss>>p>>q>>n;require(n>0&&n<=512&&p>=first&&q<=last,error+" sample range");
                for(int i=p;i<=q;i++)samples[i]=n;
            }else if(word=="track"){
                string k,p;ss>>k>>p;require(first>=0,error);
                auto& v=tracks[k];v.resize(1+last-first);
                if(p!="-"){
                    ifstream in(p,ios::binary);
                    require(bool(in.read((char*)v.data(),v.size()*sizeof(Exposure)))&&in.peek()==EOF,error+" bad track "+p);
                }else for(int i=first;i<=last;i++){
                    Key key{};key.v[19]=float(i);v[i-first]={key,key,key};
                }
            }else if(word=="mesh"){
                int a=-1,b=-1;string k,p;ss>>a>>b>>k>>p;require(bool(ss)&&a>=first&&b>=a&&b<=last,error+" mesh range");declared.insert(k);
                if(!raySources.emplace(k,p).second) animatedSources.insert(k);
                if(a<=maxFrame&&b>=minFrame)assets.emplace_back(a,b,k,p);
            }else if(word=="raymesh"||word=="rayrig"){
                error+=" "+word;
                string k,extra;long long start=-1,count=-1;
                ss>>k>>start>>count;
                require(bool(ss)&&declared.count(k)&&start>=0&&start<4000000&&count>=0&&count<=1000000,
                        error+" raymesh requires a declared mesh, first triangle and count");
                require(rayRequests.size()<16,error+" raymesh accepts up to 16 trees");
                bool smooth=false,attributes=false;
                if(!ss.eof()){
                    require(isspace((unsigned char)ss.peek()),error+" raymesh count");
                    if(ss>>extra){
                        attributes=extra=="attributes";
                        require((extra=="smooth"||attributes) && !(ss>>extra),error+" raymesh expects smooth or attributes");
                        smooth=true;
                    }
                }
                ss.clear();
                rayRequests.emplace_back(k,UINT(start),UINT(count),smooth,attributes,word=="rayrig");
            }else if(word=="creases"){
                string k,part;float angle=0;
                ss>>k>>angle;
                require(bool(ss)&&angle>=1&&angle<=179&&declared.count(k)&&!creaseRequests.count(k),
                        error+" creases needs a unique declared mesh and an angle from 1 to 179");
                vector<UINT> starts;
                while(ss>>part){
                    require(part.size()<=7&&part.find_first_not_of("0123456789")==string::npos,
                            error+" creases expects triangle offsets");
                    UINT first=UINT(stoul(part));
                    require(first>0&&first<1000000&&(starts.empty()||first>starts.back())&&starts.size()<1023,
                            error+" creases needs ascending, positive triangle offsets");
                    starts.push_back(first);
                }
                ss.clear();
                creaseRequests.emplace(k,make_pair(angle,move(starts)));
            }else if(word=="rig"){
                string k;ss>>k;
                require(!k.empty()&&!rigs.count(k)&&!guides.count(k),error+" duplicate rig or proxy");
                rigs[k].read(ss);
            }else if(word=="skinning"){
                string k,method,extra;
                require(bool(ss>>k>>method)&&method=="dual"&&!(ss>>extra),
                        error+" expected skinning <mesh> dual");
                ss.clear();
                auto it=rigs.find(k);
                require(it!=rigs.end(),error+" skinning requires a previous rig declaration for "+k);
                require(!it->second.dual,error+" duplicate skinning for "+k);
                it->second.dual=true;
            }else if(word=="proxy"){
                string k,p;ss>>k>>p;
                require(!guides.count(k)&&!rigs.count(k),error+" duplicate proxy");
                guides[k]=p;
            }else if(word=="expression"){
                expressions.read(ss,first,last,error);
                expressions.cb=buffer(sizeof(ExpressionTrack::Pose),D3D11_BIND_CONSTANT_BUFFER,nullptr);
                c->VSSetConstantBuffers(2,1,expressions.cb.GetAddressOf());
                c->PSSetConstantBuffers(2,1,expressions.cb.GetAddressOf());
                cerr<<"Expression b2, 16 actions, "<<expressions.data.size()<<" frames\n";
            }else if(word=="transport"){
                transportControls(ss,error);
            }else if(word=="medium"){
                readMedium(ss,error);
            }else if(word=="volume"){
                createVolume(ss,error);
            }else if(word=="integrate"){
                scheduleVolume(ss,error,inputSlots);
                continue;
            }else if(word=="sampler"){
                string type;int slot=-1;ss>>type>>slot;
                require(type=="pcf",error+" unknown sampler");
                shadowSampler(slot);
            }else if(word=="sampling"){
                string mode;ss>>mode;
                require(mode=="indexed"||mode=="legacy",error+" bad sampling mode");
                indexedSamples=mode=="indexed";
            }else if(word=="lens"){
                string mode;ss>>mode;
                require(mode=="stratified"||mode=="legacy",error+" bad lens sequence");
                stratifiedLens=(mode=="stratified");
            }else if(word=="shutter"){
                ss>>shutter;require(shutter>=0&&shutter<=1,error+" shutter outside 0..1");
            }else if(word=="atg")ss>>lookup>>packed>>decoder>>ref;
            else if(word=="weights"){
                int slot,rows;string packedFile,gpuFile,testFile;
                ss>>slot>>rows>>packedFile>>gpuFile>>testFile;
                require(slot>=32&&slot<=47&&rows>0&&rows<=3500000&&!weights.count(slot),error+" invalid or duplicate weight slot");
                weights[slot]=make_tuple(rows,packedFile,gpuFile,testFile);
            }else if(word=="field"){
                int slot;string p;ss>>slot>>p;
                require(slot>=32 && slot<=47 && !fields.count(slot),error+" invalid or duplicate field slot");
                fields[slot]=p;
            }else if(word=="texture"||word=="texture_srgb"){
                int slot=-1;string p;ss>>slot>>p;require(bool(ss)&&slot>=0&&slot<64,error+" slot");sources[slot]=p;
                if(word=="texture_srgb") colorSlots.insert(slot); else colorSlots.erase(slot);
            }else if(word=="probe"){
                createProbe(ss,error);
            }else if(word=="target"){
                string k,fmt;int w,h;ss>>k>>fmt>>w>>h;
                require(bool(ss)&&(!outputs.count(k)||(!outputs.at(k).volume&&!outputs.at(k).mipChain)),error+" invalid target or volume/probe name collision");
                if(integrated && !look.has(7) && (k=="cgiMirror"||k=="cgiZ"))w=h=1;
                createTarget(k,fmt,w,h);
            }else if(word=="program"){
                string kind,k,path;ss>>kind>>k>>path;shader(kind,k,path);
            }else if(word=="group"){
                Group g;ss>>g.first>>g.last>>g.rate>>g.limit>>g.track;
                require(g.limit>=0&&g.limit<=512&&tracks.count(g.track),error+" bad group");
                require(g.rate=="fixed"||g.rate=="sample"||g.rate=="once",error+" group rate");
                groups.push_back(g);
            }else if(word=="pass"){
                require(!groups.empty(),error);Op op;
                ss>>op.color>>op.z>>op.action>>op.vert>>op.pix;
                require(bool(ss),error);
                string k;
                while(ss>>k){
                    auto pos=k.find('=');
                    if(pos==string::npos){op.objects.push_back(k);continue;}
                    int slot=stoi(k.substr(0,pos));require(slot>=0&&slot<64,error);
                    auto key=k.substr(pos+1);require(outputs.count(key),error+" source "+key);
                    inputSlots.insert(slot);op.inputs.emplace_back(slot,key);
                }
                if(integrated && !look.has(7) && op.color=="cgiMirror")continue;
                validateTargets(op,error);
                groups.back().commands.push_back(move(op));continue;
            }else throw runtime_error(error+" unknown keyword "+word);
            require(bool(ss),error);
        }
        prepareLook();
        for(auto& [k,spec]:creaseRequests){
            require(!animatedSources.count(k)&&!rigs.count(k)&&!(guide&&guides.count(k)),
                    "creases requires one rigid mesh without a proxy override: "+k);
            creaseMeshes[k].load(d.Get(),raySources.at(k),spec.first,spec.second);
        }
        set<string> movingKeys;
        for(auto& [k,start,count,smooth,attributes,dynamic]:rayRequests){
            if(dynamic){
                require(!animatedSources.count(k)&&rigs.count(k)&&!guide,
                        "rayrig requires a single rigged mesh in detail mode: "+k);
                auto entry=find_if(assets.begin(),assets.end(),[&](const auto& a){return get<2>(a)==k;});
                require(entry!=assets.end()&&get<0>(*entry)<=minFrame&&get<1>(*entry)>=maxFrame,
                        "rayrig requires a mesh covering the render range: "+k);
                movingKeys.insert(k);
            }else require(!animatedSources.count(k)&&!rigs.count(k),"raymesh requires one rigid source mesh: "+k);
        }
        auto loadTrees=[&](){
            soma_ray::Scene ray;
            for(auto& [k,start,count,smooth,attributes,dynamic]:rayRequests){
                ray.append(raySources.at(k),start,count,smooth,attributes,dynamic?&refit:nullptr,k,
                           dynamic?&skins.at(k).dominant:nullptr);
            }
            ray.bind(d.Get(),c.Get(),refit);
            cerr<<"Ray meshes "<<rayRequests.size()<<" in pixel slots 96-99 and optional 101\n";
        };
        if(!rayRequests.empty()&&movingKeys.empty())loadTrees();
        // Optional additional ATG1 channels for a rig. Expand once per load,
        // bind just the decoded cache to an independent vertex shader slot.
        for(auto& [slot,spec]:weights){
            require(!fields.count(slot)&&!sources.count(slot)&&!inputSlots.count(slot),"Conflicting weight slot "+to_string(slot));
            auto& [rows,file,cs,raw]=spec;
            AtgGpu layer;
            layer.init(d.Get(),c.Get(),file.c_str(),cs.c_str(),verify?raw.c_str():nullptr,rows);
            if(!verify)layer.expand(d.Get(),c.Get(),cs.c_str());
            c->VSSetShaderResources(slot,1,layer.views[2].GetAddressOf());
            cerr<<"ATG weights "<<slot<<" rows "<<rows<<" verified "<<layer.verified<<"\n";
        }
        // A field is persistent float4 data for mesh or material programs.
        // One immutable buffer is bound to both stages without a per-frame copy.
        for(auto& [slot,path]:fields){
            require(!sources.count(slot)&&!inputSlots.count(slot),"Texture or pass overlaps a field in slot "+to_string(slot));
            const auto raw=bytes(path);
            require(!raw.empty()&&raw.size()%16==0,"Field requires whole float4 rows: "+path);
            ComPtr<ID3D11ShaderResourceView> resource;
            soma_atg::makeBuffer(d.Get(),UINT(raw.size()/16),16,raw.data(),resource.GetAddressOf());
            c->VSSetShaderResources(slot,1,resource.GetAddressOf());
            c->PSSetShaderResources(slot,1,resource.GetAddressOf());
            // Both D3D bindings retain references for the lifetime of the scene.
            cerr<<"Field slot "<<slot<<" rows "<<raw.size()/16<<" bytes "<<raw.size()<<"\n";
        }
        for(auto& [k,r]:rigs){
            require(declared.count(k),"Rig for undeclared mesh "+k);
            if(guide)guides[k]=r.guide;
        }
        for(auto& [k,g]:guides){
            require(declared.count(k),"Proxy for undeclared mesh "+k);
            require(!guide||lookup!=k,"Legacy per-vertex ATG lookup needs a matching proxy field");
        }
        for(auto& asset:assets){
            string k=get<2>(asset);
            string path=guide&&guides.count(k)?guides.at(k):get<3>(asset);
            shapes[k].read(*this,path.c_str());
        }
        for(auto& [k,spec]:rigs)if(shapes.count(k)){
            auto& shader=spec.dual?dualShader:poseShader;
            if(!shader)shader=motion::program(d.Get(),spec.dual);
            auto& skin=skins[k];skin.shader=shader;skin.init(*this,shapes.at(k),spec,guide,verify,movingKeys.count(k)!=0);
            require(skin.skeleton.frames==last-first+1,"Clip duration must equal the scene range");
        }
        if(!movingKeys.empty()){
            loadTrees();
            for(const auto& k:movingKeys)vector<unsigned char>().swap(skins.at(k).dominant);
            refit.prepare(d.Get(),shapes);
        }
        if(!lookup.empty()&&shapes.count(lookup)){
            atg.init(d.Get(),c.Get(),packed.c_str(),decoder.c_str(),verify?ref.c_str():nullptr,shapes.at(lookup).vertices);
            if(!verify)atg.expand(d.Get(),c.Get(),decoder.c_str());
            atg.bind(c.Get());
            cerr<<"ATG1 records "<<atg.vertexCount<<" verified "<<atg.verified<<"\n";
        }
        for(auto& [slot,path]:sources){
            textures[path]=texture(fs::path(path).c_str(),colorSlots.count(slot)!=0);
            c->PSSetShaderResources(slot,1,textures[path].srv.GetAddressOf());
            if(!volumeKernels.empty())volumeTextures[slot]=textures[path].srv;
        }
    }
    void submit(const Op& op,int frame,int idx){
        if(op.vert=="@volume"){integrateVolume(op);return;}
        Output *rt=op.color=="-"?nullptr:&outputs.at(op.color),*z=op.z=="-"?nullptr:&outputs.at(op.z);
        auto target=rt?rt:z;require(target!=nullptr,"Pass without targets");
        viewport(target->w,target->h);
        ID3D11RenderTargetView* views[D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT]={};
        UINT count=0;
        if(rt)views[count++]=rt->image.rtv.Get();
        for(auto& key:op.secondary)views[count++]=outputs.at(key).image.rtv.Get();
        c->OMSetRenderTargets(count,views,z?z->image.dsv.Get():nullptr);
        if(op.action=="clear"||(op.action=="sum"&&!idx)){
            float zero[4]={};
            for(UINT i=0;i<count;i++)c->ClearRenderTargetView(views[i],zero);
            if(z)c->ClearDepthStencilView(z->image.dsv.Get(),D3D11_CLEAR_DEPTH,1,0);
        }
        for(auto& [slot,key]:op.inputs)c->PSSetShaderResources(slot,1,outputs.at(key).image.srv.GetAddressOf());
        blend(op.action=="sum"||op.action=="add");
        auto* pixel=op.pix=="-"?nullptr:pixels.at(op.pix).Get();
        ID3D11ShaderResourceView* emptyCrease=nullptr;
        if(op.vert=="quad"){
            if(creaseMeshes.size()==1) creaseMeshes.begin()->second.bind(c.Get());
            fullscreen(pixel);
        }
        else if(op.vert!="-"){
            c->IASetInputLayout(layout.Get());c->VSSetShader(verts.at(op.vert).Get(),nullptr,0);c->PSSetShader(pixel,nullptr,0);
            for(auto& key:op.objects)for(auto& asset:assets)if(key==get<2>(asset)&&frame>=get<0>(asset)&&frame<=get<1>(asset)){
                if(!skins.empty()){
                    auto it=skins.find(key);
                    if(it!=skins.end())it->second.apply(c.Get(),poseTime);
                    if(integrated){
                        auto* bindPose=it==skins.end()?nullptr:it->second.input.Get();
                        c->VSSetShaderResources(102,1,&bindPose);
                    }
                }
                if(!creaseMeshes.empty()){
                    auto it=creaseMeshes.find(key);
                    if(it!=creaseMeshes.end()) it->second.bind(c.Get());
                    else c->PSSetShaderResources(100,1,&emptyCrease);
                }
                shapes.at(key).draw(c.Get());break;
            }
        }
        if(!creaseMeshes.empty()) c->PSSetShaderResources(100,1,&emptyCrease);
        c->OMSetRenderTargets(0,nullptr,nullptr);
        ID3D11ShaderResourceView* none=nullptr;
        for(auto& [slot,key]:op.inputs)c->PSSetShaderResources(slot,1,&none);
        // Regenerate only after the last render target binding was removed.
        // A later pass in the same group can immediately use SampleLevel.
        if(rt&&rt->mipChain)c->GenerateMips(rt->image.srv.Get());
        for(const auto& key:op.secondary){
            const auto& out=outputs.at(key);
            if(out.mipChain)c->GenerateMips(out.image.srv.Get());
        }
        blend(false);
    }
    void renderFrame(int frame,int overrideCount){
        int n=overrideCount?overrideCount:samples.at(frame);
        if(lookBuffer){
            if(!skins.empty())look.fps=skins.begin()->second.skeleton.fps;
            look.frame=float(frame);look.samples=float(n);
            c->UpdateSubresource(lookBuffer.Get(),0,0,&look,0,0);
        }
        for(Group& g:groups){
            if(frame<g.first||frame>g.last||(g.rate=="once"&&g.done))continue;
            auto& e=tracks.at(g.track).at(frame-first);
            int cnt=g.limit?min(n,g.limit):n;
            int repeat=g.rate=="sample"?cnt:1;
            int step=1;
            if(stratifiedLens&&repeat>1){
                step=max(1,int(.381966f*repeat+.5f));
                while(std::gcd(step,repeat)!=1)++step;
            }
            // Retire bounded batches of Studio samples without changing sample
            // positions or the floating-point accumulation targets.
            const int batch=std::clamp(int(6000000ull/(uint64_t(W)*H)),1,16);
            ComPtr<ID3D11Query> completion;
            if(indexedSamples && repeat>batch){
                D3D11_QUERY_DESC desc={D3D11_QUERY_EVENT,0};
                ok(d->CreateQuery(&desc,completion.GetAddressOf()),"Create sample fence");
            }
            const auto* schedule=adaptive.begin(repeat,step,stratifiedLens);
            for(int i=0;i<repeat;i++){
                if(schedule)c->UpdateSubresource(adaptive.cb.Get(),0,nullptr,schedule+i,0,0);
                Key k=e.center;
                float p=2.f*((i+.5f)/repeat-.5f);
                // A softly closing shutter favours the middle of the exposure.
                // Sample both camera and rig at that same instant. One sample
                // is always centred. Never enlarge the authored exposure.
                if(look.has(11) && repeat>1 && shutter>0.f)p*=.83f+.17f*p*p;
                poseTime=float(frame-first)+shutter*(.5f*p);
                if(repeat>1){
                    for(int b=0;b<40;b++){
                        float d1=e.right.v[b]-e.left.v[b],d2=e.right.v[b]+e.left.v[b]-2*k.v[b];
                        k.v[b]+=.5f*p*(d1+p*d2);
                    }
                    float radius=sqrtf((i+.5f)/repeat),a=2.3999632f*i+.11f;
                    k.v[44]=halton(i+1,2)-.5f;k.v[45]=halton(i+1,3)-.5f;
                    // Permute the radial strata only. The legacy disk always opened
                    // from the center to the edge as the shutter advanced.
                    if(stratifiedLens){
                        int radial=(i*step+repeat/2)%repeat;
                        radius=sqrtf((radial+.5f)/repeat);
                        a=6.283185307f*halton(i+1,5)+.247f;
                    }
                    k.v[46]=radius*cosf(a);k.v[47]=radius*sinf(a);
                }
                if(indexedSamples)k.v[42]=float(i);
                k.v[40]=float(W);k.v[41]=float(H);k.v[43]=1.f/cnt;
                if(expressions.cb)expressions.sample(c.Get(),poseTime);
                refit.update(c.Get(),skins,poseTime);
                c->UpdateSubresource(cb.Get(),0,0,&k,0,0);
                for(auto& op:g.commands)submit(op,frame,i);
                if(completion && (i+1)%batch==0 && i+1<repeat){
                    c->End(completion.Get());
                    c->Flush();
                    HRESULT hr=S_FALSE;
                    while((hr=c->GetData(completion.Get(),nullptr,0,0))==S_FALSE)Sleep(1);
                    ok(hr,"Retire Studio sample batch");
                }
            }
            g.done=true;
        }
        if(compatibility.ps)compatibility.apply(*this);
    }
};
int referenceMain(int argc,char**argv)try{
    if(argc<6)throw runtime_error("ScenePlayer path.scene --frames|--film|--bench width samples frame [frames ...]");
    auto path=fs::absolute(fs::u8path(argv[1]));fs::current_path(path.parent_path());
    string mode=argv[2];int w=stoi(argv[3]),n=stoi(argv[4]);
    require(w>=320&&w<=8192&&w%16==0&&n>=0&&n<=512,"Invalid resolution or sample count");
    require(mode=="--film"||mode=="--frames"||mode=="--bench","Unknown mode");
    vector<int> frames;
    if(mode=="--film"){
        require(argc==7,"Expected first and last frame");int a=stoi(argv[5]),b=stoi(argv[6]);
        require(a>=0&&b>=a&&b<500000,"Invalid range");for(int j=a;j<=b;j++)frames.push_back(j);
        _setmode(_fileno(stdout),_O_BINARY);
    }else for(int i=5;i<argc;i++)frames.push_back(stoi(argv[i]));
    ok(CoInitializeEx(nullptr,COINIT_MULTITHREADED),"COM");Player player;
    double t=now();
    player.deviceSetup(w);player.parse(path.filename().string(),*min_element(frames.begin(),frames.end()),*max_element(frames.begin(),frames.end()),mode!="--film");
    cerr<<"Setup "<<now()-t<<" s\n";t=now();
    vector<unsigned char> data(player.W*player.H*4);double draw=0,transfer=0;
    for(int f:frames){
        if(mode=="--bench"){
            for(int k=0;k<5;k++){double t0=now();player.renderFrame(f,n);player.sync();if(k>1)cout<<f<<","<<k-2<<","<<1000.*(now()-t0)<<"\n";}
            continue;
        }
        double a=now();player.renderFrame(f,n);player.sync();draw+=now()-a;a=now();
        if(mode=="--film")player.send(data);else player.save("frame"+to_string(f)+".png");
        transfer+=now()-a;
        if(f%24==0)cerr<<"frame "<<f<<" elapsed "<<now()-t<<" s\n";
    }
    cerr<<"draw_s "<<draw<<" readback_and_pipe_s "<<transfer<<"\n";
    return 0;
}catch(const exception& e){cerr<<"ScenePlayer: "<<e.what()<<"\n";return 2;}
