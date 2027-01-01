#pragma once
// GPU refit for D3D11 skinning. Tree topology, triangle ordering, attributes
// and escape links are immutable. Only poses, edges, normals and boxes change.
namespace soma_ray {
struct Refit {
    using Four=array<UINT,4>;
    struct Part {
        string name;
        UINT first, count;
        ComPtr<ID3D11ShaderResourceView> vertices;
    };
    vector<Part> parts;
    vector<Four> work,remap;
    vector<vector<Four>> branches;
    vector<pair<UINT,UINT>> levels;
    ComPtr<ID3D11ComputeShader> leaf,interior;
    ComPtr<ID3D11Buffer> params;
    ComPtr<ID3D11ShaderResourceView> order,indices,read[3];
    ComPtr<ID3D11UnorderedAccessView> write[3];
    float previous=-1.e9f;

    template<class Nodes, class Primitive>
    void add(const string& name, const Nodes& tree, UINT root, UINT firstTri, UINT normalBase,
             const vector<Primitive>& primitives,const vector<UINT>& source){
        UINT base=UINT(remap.size());
        for(const auto& p:primitives){
            UINT j=p.index*3;
            remap.push_back({source[j],source[j+1],source[j+2],0});
        }
        // Each span points either to a leaf or two children in the previous
        // dispatches. A separate dispatch at each height synchronizes UAV writes.
        Part part{name,UINT(work.size()),0,{}};
        vector<UINT> height(tree.size()-root);
        for(UINT i=UINT(tree.size());i-->root;){
            const auto& node=tree[i];
            if(node.first!=0xffffffffu){
                UINT start=(node.first&0xffffffu)-firstTri;
                UINT normals=normalBase==0xffffffffu?normalBase:normalBase+start*3;
                work.push_back({i,base+start,normals,node.first});
            }else{
                UINT left=i+1,right=tree[left].escape;
                UINT h=1+max(height[left-root],height[right-root]);
                height[i-root]=h;
                if(branches.size()<h)branches.resize(h);
                branches[h-1].push_back({i,left,right,0});
            }
        }
        part.count=UINT(work.size())-part.first;
        parts.push_back(std::move(part));
    }
    void upload(ID3D11Device* d, UINT slot, UINT count, const void* src, ComPtr<ID3D11ShaderResourceView>& out){
        if(parts.empty()){
            soma_atg::makeBuffer(d,count,16,src,out.GetAddressOf());
            return;
        }
        D3D11_BUFFER_DESC b{};
        b.ByteWidth=count*16;b.StructureByteStride=16;
        b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
        b.BindFlags=D3D11_BIND_SHADER_RESOURCE|D3D11_BIND_UNORDERED_ACCESS;
        D3D11_SUBRESOURCE_DATA data{};data.pSysMem=src;
        ComPtr<ID3D11Buffer> buffer;
        ok(d->CreateBuffer(&b,&data,&buffer),"Create writable ray buffer");
        ok(d->CreateShaderResourceView(buffer.Get(),nullptr,&out),"Create refit SRV");
        ok(d->CreateUnorderedAccessView(buffer.Get(),nullptr,&write[slot]),"Create refit UAV");
        read[slot]=out;
    }
    void prepare(ID3D11Device* d,map<string,Mesh>& meshes){
        if(parts.empty())return;
        for(auto& p:parts){
            D3D11_SHADER_RESOURCE_VIEW_DESC s{};
            s.ViewDimension=D3D11_SRV_DIMENSION_BUFFEREX;s.Format=DXGI_FORMAT_R32_TYPELESS;
            s.BufferEx.NumElements=meshes.at(p.name).vertices*12;
            s.BufferEx.Flags=D3D11_BUFFEREX_SRV_FLAG_RAW;
            ok(d->CreateShaderResourceView(meshes.at(p.name).vb.Get(),&s,&p.vertices),"rayrig pose view");
        }
        for(const auto& tasks:branches){
            levels.emplace_back(UINT(work.size()),UINT(tasks.size()));
            work.insert(work.end(),tasks.begin(),tasks.end());
        }
        soma_atg::makeBuffer(d,UINT(work.size()),16,work.data(),order.GetAddressOf());
        soma_atg::makeBuffer(d,UINT(remap.size()),16,remap.data(),indices.GetAddressOf());
        cerr<<"Rayrig GPU refit "<<parts.size()<<" trees "<<remap.size()<<" triangles "<<levels.size()<<" levels\n";
        vector<Four>().swap(work);vector<Four>().swap(remap);branches.clear();
        D3D11_BUFFER_DESC cb{};cb.ByteWidth=16;cb.BindFlags=D3D11_BIND_CONSTANT_BUFFER;
        ok(d->CreateBuffer(&cb,nullptr,&params),"rayrig work range");
        const char* source=R"shader(
cbuffer Params:register(b0){uint start,count;uint2 spare;}
ByteAddressBuffer pose:register(t0);
StructuredBuffer<uint4> order:register(t1);
StructuredBuffer<uint4> indices:register(t2);
RWStructuredBuffer<uint4> nodes:register(u0);
RWStructuredBuffer<float4> faces:register(u1);
RWStructuredBuffer<float4> corners:register(u2);
[numthreads(64,1,1)]
void leaves(uint3 tid:SV_DispatchThreadID){
    if(tid.x>=count)return;
    uint4 job=order[start+tid.x];
    float3 lo=3.402823e38,hi=-lo;
    [loop] for(uint i=0;i<(job.w>>24);i++){
        uint3 at=48u*indices[job.y+i].xyz;
        float3 a=asfloat(pose.Load3(at.x)),b=asfloat(pose.Load3(at.y)),c=asfloat(pose.Load3(at.z));
        float3 u=b-a,v=c-a,n=cross(u,v);
        uint index=4*((job.w&0xffffffu)+i);
        faces[index].xyz=a;
        faces[index+1].xyz=u;
        faces[index+2].xyz=v;
        faces[index+3].xyz=dot(n,n)>1.e-30?n*rsqrt(dot(n,n)):float3(0,0,0);
        if(job.z!=0xffffffffu){
            uint row=job.z+3*i;
            corners[row].xyz=asfloat(pose.Load3(at.x+12));
            corners[row+1].xyz=asfloat(pose.Load3(at.y+12));
            corners[row+2].xyz=asfloat(pose.Load3(at.z+12));
        }
        lo=min(lo,min(a,min(b,c)));hi=max(hi,max(a,max(b,c)));
    }
    float3 padding=4.768372e-7*max(1.,max(abs(lo),abs(hi)));
    nodes[job.x*2].xyz=asuint(lo-padding);
    nodes[job.x*2+1].xyz=asuint(hi+padding);
}
[numthreads(64,1,1)]
void mergeBoxes(uint3 tid:SV_DispatchThreadID){
    if(tid.x>=count)return;
    uint3 ids=2*order[start+tid.x].xyz;
    nodes[ids.x].xyz=asuint(min(asfloat(nodes[ids.y].xyz),asfloat(nodes[ids.z].xyz)));
    nodes[ids.x+1].xyz=asuint(max(asfloat(nodes[ids.y+1].xyz),asfloat(nodes[ids.z+1].xyz)));
}
)shader";
        auto compile=[&](const char* name,ComPtr<ID3D11ComputeShader>& shader){
            ComPtr<ID3DBlob> code,error;
            HRESULT hr=D3DCompile(source,strlen(source),"rayrig",nullptr,nullptr,name,"cs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&error);
            if(FAILED(hr)&&error)throw runtime_error((const char*)error->GetBufferPointer());
            ok(hr,"Compile rayrig compute");
            ok(d->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),"Create rayrig shader");
        };
        compile("leaves",leaf);compile("mergeBoxes",interior);
    }
    void update(ID3D11DeviceContext* c,map<string,motion::Skin>& skins,float time){
        if(parts.empty()||time==previous)return;
        for(const auto& p:parts)skins.at(p.name).apply(c,time);
        ID3D11ShaderResourceView* empty[3]{};
        c->PSSetShaderResources(96,2,empty);c->PSSetShaderResources(99,1,empty);
        ID3D11UnorderedAccessView* outputs[]={write[0].Get(),write[1].Get(),write[2].Get()};
        c->CSSetUnorderedAccessViews(0,3,outputs,nullptr);
        ID3D11ShaderResourceView* data[]={order.Get(),indices.Get()};
        c->CSSetShaderResources(1,2,data);
        c->CSSetConstantBuffers(0,1,params.GetAddressOf());
        auto run=[&](UINT first,UINT n){
            Four packet{first,n,0,0};
            c->UpdateSubresource(params.Get(),0,nullptr,packet.data(),0,0);
            c->Dispatch((n+63)/64,1,1);
        };
        c->CSSetShader(leaf.Get(),nullptr,0);
        for(const auto& p:parts){
            c->CSSetShaderResources(0,1,p.vertices.GetAddressOf());
            run(p.first,p.count);
        }
        c->CSSetShader(interior.Get(),nullptr,0);
        for(auto [first,n]:levels)run(first,n);
        ID3D11UnorderedAccessView* off[3]{};ID3D11Buffer* none=nullptr;
        c->CSSetUnorderedAccessViews(0,3,off,nullptr);c->CSSetShaderResources(0,3,empty);
        c->CSSetConstantBuffers(0,1,&none);c->CSSetShader(nullptr,nullptr,0);
        ID3D11ShaderResourceView* views[]={read[0].Get(),read[1].Get(),read[2].Get()};
        c->PSSetShaderResources(96,2,views);c->PSSetShaderResources(99,1,views+2);
        previous=time;
    }
};
}
