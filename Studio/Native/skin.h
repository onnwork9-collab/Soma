#pragma once
#include "pose.h"
namespace motion {
static const char* kernel=R"shader(
struct Rest {float3 p;float3 n;float2 uv;float4 detail;};
struct Rows {float4 x;float4 y;float4 z;};
StructuredBuffer<Rest> vertex : register(t0);
StructuredBuffer<uint> joint : register(t1);
StructuredBuffer<uint> influence : register(t2);
#ifdef SOMA_DUAL
struct Pair {float4 rot;float4 shift;};
StructuredBuffer<Pair> bones : register(t3);
float3 rotated(float4 q,float3 v) {
    return v+2.*cross(q.xyz,cross(q.xyz,v)+q.w*v);
}
#else
StructuredBuffer<Rows> bones : register(t3);
#endif
RWByteAddressBuffer posed : register(u0);
[numthreads(64,1,1)]
void skin(uint3 thread:SV_DispatchThreadID){
    uint i=thread.x,total,stride;
    vertex.GetDimensions(total,stride);
    if(i>=total)return;
    Rest r=vertex[i];
    uint j=joint[i],w=influence[i];
#ifdef SOMA_DUAL
    float4 q=0,d=0,anchor=0;
    bool found=false;
    [unroll]for(uint k=0;k<4;++k){
        uint weight=(w>>(8*k))&255u;
        if(weight>0u){
            Pair m=bones[(j>>(8*k))&255u];
            if(!found){anchor=m.rot;found=true;}
            // Preserve the canonical signs at (or very near) orthogonality.
            float factor=dot(anchor,m.rot)<-1.e-5?-float(weight):float(weight);
            q+=factor*m.rot;
            d+=factor*m.shift;
        }
    }
    // At least one slot is nonzero. Both parts share the real norm.
    float invNorm=rsqrt(dot(q,q));
    q*=invNorm;
    d*=invNorm;
    d-=q*dot(q,d);
    float3 translation=2.*(q.w*d.xyz-d.w*q.xyz+cross(q.xyz,d.xyz));
    float3 p=rotated(q,r.p)+translation,n=rotated(q,r.n);
#else
    float3 p=0,n=0;
    [unroll]for(uint k=0;k<4;++k){
        uint weight=(w>>(8*k))&255u;
        if(weight>0u){
            Rows m=bones[(j>>(8*k))&255u];
            float4 a=float4(r.p,1);
            float scale=float(weight)/255.;
            p+=float3(dot(m.x,a),dot(m.y,a),dot(m.z,a))*scale;
            n+=float3(dot(m.x.xyz,r.n),dot(m.y.xyz,r.n),dot(m.z.xyz,r.n))*scale;
        }
    }
#endif
    n=dot(n,n)>1e-14?normalize(n):r.n;
    posed.Store3(i*48u,asuint(p));posed.Store3(i*48u+12u,asuint(n));
    posed.Store2(i*48u+24u,asuint(r.uv));posed.Store4(i*48u+32u,asuint(r.detail));
}
)shader";
inline ComPtr<ID3D11ComputeShader> program(ID3D11Device* d,bool dual) {
    ComPtr<ID3DBlob> code,err;
    const D3D_SHADER_MACRO defines[]={{"SOMA_DUAL","1"},{nullptr,nullptr}};
    HRESULT hr=D3DCompile(kernel,strlen(kernel),"native skin",dual?defines:nullptr,nullptr,"skin","cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&err);
    if(FAILED(hr)&&err)throw runtime_error((const char*)err->GetBufferPointer());
    ok(hr,"Compile skin");
    ComPtr<ID3D11ComputeShader> shader;
    ok(d->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),"Create skin");
    return shader;
}
inline vector<unsigned char> cpuCopy(Render& r,ID3D11Resource* src,UINT size){
    D3D11_BUFFER_DESC desc{};desc.ByteWidth=size;desc.Usage=D3D11_USAGE_STAGING;
    desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    ComPtr<ID3D11Buffer> copy;ok(r.d->CreateBuffer(&desc,nullptr,&copy),"Readback buffer");
    r.c->CopyResource(copy.Get(),src);
    vector<unsigned char> out(size);
    D3D11_MAPPED_SUBRESOURCE m{};ok(r.c->Map(copy.Get(),0,D3D11_MAP_READ,0,&m),"Readback");
    memcpy(out.data(),m.pData,size);r.c->Unmap(copy.Get(),0);return out;
}
struct Skin {
    Skeleton skeleton;
    vector<DualQuaternion> pairs;
    ComPtr<ID3D11ComputeShader> shader;
    ComPtr<ID3D11ShaderResourceView> input,ids,weights,palette;
    ComPtr<ID3D11Buffer> matrices;
    ComPtr<ID3D11UnorderedAccessView> result;
    UINT size=0;
    vector<unsigned char> dominant;
    float lastTime=-1e9f;
    ComPtr<ID3D11ShaderResourceView> data(Render &r,const string& path,const string& decoder,bool indices,bool verify,bool groupByBone){
        ComPtr<ID3D11ShaderResourceView> view;
        vector<unsigned char> values;
        if(fs::path(path).extension()==".atg"){
            AtgGpu cache;
            cache.init(r.d.Get(),r.c.Get(),path.c_str(),decoder.c_str(),nullptr,size);
            cache.expand(r.d.Get(),r.c.Get(),decoder.c_str());
            view=cache.views[2];
            ComPtr<ID3D11Resource> buffer;view->GetResource(&buffer);
            values=cpuCopy(r,buffer.Get(),cache.cachedBytes);
            for(size_t i=4*size;i<values.size();i++)ensure(!values[i],"invalid ATG1 tail padding");
            values.resize(4*size);
            if(verify){
                auto raw=soma_atg::readFile(path.c_str(),67108864);
                auto reference=atg::decode(raw,8,8*((size+63)/64));
                for(UINT i=0;i<size;i++){
                    uint32_t value;memcpy(&value,&values[i*4],4);
                    ensure(reference[i]==value,"ATG1 GPU decode mismatch");
                }
            }
        }else{
            ensure(fs::path(path).extension()==".rgba","expected .atg or .rgba");
            values=soma_atg::readFile(path.c_str(),size*4);
            ensure(values.size()==size*4,"wrong field length");
            soma_atg::makeBuffer(r.d.Get(),size,4,values.data(),view.GetAddressOf());
        }
        for(UINT i=0;i<size;i++){
            auto p=values.data()+4*i;
            if(indices){
                if(*max_element(p,p+4)>=skeleton.bones.size())throw runtime_error("Bone index out of range");
            }else if(int(p[0])+p[1]+p[2]+p[3]!=255)throw runtime_error("Weights must sum to 255");
        }
        if(groupByBone){
            if(indices)dominant.swap(values);
            else{
                for(UINT i=0;i<size;++i){
                    auto w=values.data()+4*i;
                    auto k=max_element(w,w+4)-w;
                    dominant[i]=dominant[4*i+k];
                }
                dominant.resize(size);
            }
        }
        return view;
    }
    void init(Render& r,Mesh& mesh,const Spec& file,bool guide,bool verify,bool groupByBone=false){
        skeleton.read(file.rig,file.clip);
        size=mesh.vertices;
        ids=data(r,guide?file.gids:file.ids,file.decoder,true,verify,groupByBone);
        weights=data(r,guide?file.gweights:file.weights,file.decoder,false,verify,groupByBone);
        auto rest=soma_atg::makeBuffer(r.d.Get(),size,48,nullptr,input.GetAddressOf());
        r.c->CopyResource(rest.Get(),mesh.vb.Get());
        if(file.dual)pairs.resize(skeleton.bones.size());
        matrices=soma_atg::makeBuffer(r.d.Get(),(UINT)skeleton.bones.size(),
            file.dual?sizeof(DualQuaternion):sizeof(Matrix),nullptr,palette.GetAddressOf());
        D3D11_BUFFER_DESC desc{};
        desc.ByteWidth=48*size;desc.BindFlags=D3D11_BIND_UNORDERED_ACCESS|D3D11_BIND_VERTEX_BUFFER|D3D11_BIND_SHADER_RESOURCE;
        desc.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_ALLOW_RAW_VIEWS;
        ok(r.d->CreateBuffer(&desc,nullptr,mesh.vb.ReleaseAndGetAddressOf()),"Posed vertices");
        D3D11_UNORDERED_ACCESS_VIEW_DESC u{};
        u.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;u.Format=DXGI_FORMAT_R32_TYPELESS;
        u.Buffer.NumElements=size*12;u.Buffer.Flags=D3D11_BUFFER_UAV_FLAG_RAW;
        ok(r.d->CreateUnorderedAccessView(mesh.vb.Get(),&u,&result),"Pose output");
        cerr<<"Skin "<<file.rig<<" "<<(guide?"proxy":"detail")<<" bones "<<skeleton.bones.size()<<" vertices "<<size<<" clip "<<file.clip<<"\n";
    }
    void apply(ID3D11DeviceContext* c,float frame){
        float t=clamp(frame,0.f,float(skeleton.frames-1));
        if(lastTime==t)return;
        auto& data=skeleton.evaluate(t);
        if(pairs.empty())c->UpdateSubresource(matrices.Get(),0,nullptr,data.data(),0,0);
        else{
            transform(data.begin(),data.end(),pairs.begin(),rigidPair);
            c->UpdateSubresource(matrices.Get(),0,nullptr,pairs.data(),0,0);
        }
        // Never bind the output as a vertex input and as a compute target together.
        ID3D11Buffer* none=nullptr;UINT zero=0;
        c->IASetVertexBuffers(0,1,&none,&zero,&zero);
        ID3D11ShaderResourceView* src[]={input.Get(),ids.Get(),weights.Get(),palette.Get()};
        c->CSSetShader(shader.Get(),nullptr,0);
        c->CSSetShaderResources(0,4,src);
        c->CSSetUnorderedAccessViews(0,1,result.GetAddressOf(),nullptr);
        c->Dispatch((size+63)/64,1,1);
        ID3D11UnorderedAccessView* uav=nullptr;ID3D11ShaderResourceView* clear[4]{};
        c->CSSetUnorderedAccessViews(0,1,&uav,nullptr);
        c->CSSetShaderResources(0,4,clear);c->CSSetShader(nullptr,nullptr,0);
        lastTime=t;
    }
};
}
