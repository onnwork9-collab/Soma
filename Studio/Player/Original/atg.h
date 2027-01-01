#pragma once
// Soma ATG1 RGBA vertex lighting. D3D11 feature level 11.0 or higher.
// init() parses factor metadata, uploads the factors and optionally expands a GPU cache.
// No CPU vertex expansion. Validation reads the cache only in verification mode.
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstdint>
#include <vector>
#include <fstream>
#include <cstring>
#include <string>
#include <stdexcept>

namespace soma_atg {
using Bytes = std::vector<uint8_t>;
using Microsoft::WRL::ComPtr;

inline void require(bool ok, const char* why) {
    if(!ok) throw std::runtime_error(std::string("ATG1: ")+why);
}
inline void check(HRESULT hr, const char* why) {
    if(FAILED(hr)) throw std::runtime_error(std::string("ATG1: ")+why+" (HRESULT "+std::to_string(long(hr))+")");
}
inline Bytes readFile(const char* name, size_t limit) {
    std::ifstream in(name,std::ios::binary | std::ios::ate);
    auto size=in.tellg();
    if(size<=0 || size_t(size)>limit) throw std::runtime_error(std::string("ATG1: missing or invalid file ")+name);
    Bytes data(size_t(size),0);
    in.seekg(0);
    require(bool(in.read(reinterpret_cast<char*>(data.data()),size)),"file read failed");
    return data;
}

struct Reader {
    const Bytes& b;
    size_t pos=0;
    uint8_t byte() {
        require(pos<b.size(),"truncated record");
        return b[pos++];
    }
    uint32_t word() {
        require(b.size()-pos>=4,"truncated word");
        uint32_t x;
        std::memcpy(&x,&b[pos],4); // Windows little-endian
        pos+=4;
        return x;
    }
    uint32_t basis(bool sparse) {
        if(sparse) {
            unsigned flags=byte();
            flags|=unsigned(byte())<<8;
            require(flags<=15,"non-RGBA sparse basis");
            return uint32_t(unpack(flags));
        }
        uint32_t x=word();
        for(int j=4;j<15;++j) require(byte()==0,"non-RGBA dense basis");
        return x;
    }
    uint64_t unpack(unsigned flags) {
        uint64_t x=0;
        for(int shift=0; flags; flags>>=1,shift+=8) if(flags&1) {
            uint8_t v=byte();
            require(v!=0,"invalid zero in sparse data");
            x|=uint64_t(v)<<shift;
        }
        return x;
    }
    uint64_t support(bool sparse) {
        if(sparse) return unpack(byte());
        uint64_t lo=word();
        return lo|(uint64_t(word())<<32);
    }
};

struct Factor { uint32_t lo, hi, rgba; };
static_assert(sizeof(Factor)==12,"GPU factor stride");
struct Stream {
    std::vector<uint32_t> start;
    std::vector<Factor> factors;
    Stream(const Bytes& bytes, uint32_t count) {
        require(count>0 && count<=65535u*64,"vertex count exceeds single dispatch");
        uint32_t tiles=(count+63)/64;
        Reader r{bytes};
        require(r.word()==0x31475441 && r.word()==8 && r.word()==tiles*8,"wrong magic or dimensions");
        uint32_t hash=2166136261u;
        for(size_t i=16;i<bytes.size();++i) hash=(hash^bytes[i])*16777619u;
        require(r.word()==hash,"stream checksum mismatch");
        start.reserve(tiles+1);
        factors.reserve(tiles*24);
        auto push=[&](uint32_t value,uint64_t mask) {
            if(value) factors.push_back({uint32_t(mask),uint32_t(mask>>32),value});
        };
        for(uint32_t t=0;t<tiles;++t) {
            start.push_back(uint32_t(factors.size()));
            unsigned mode=r.byte();
            require(mode<=131,"invalid tile mode");
            if(!mode) continue;
            if(mode==1) push(r.basis(false),~uint64_t(0));
            else if(mode==2 || mode==67) {
                // A predictor delta applies to the entire remaining suffix.
                // A raw value applies to a single point.
                for(int j=0;j<64;++j) {
                    uint64_t mask=(mode==67 ? ~uint64_t(0) : uint64_t(1))<<j;
                    push(r.basis(mode==67),mask);
                }
            } else {
                bool sparse=mode>=68;
                unsigned rank=mode-(sparse?67:2);
                for(unsigned j=0;j<rank;++j) {
                    uint32_t basis=r.basis(sparse);
                    uint64_t mask=r.support(sparse);
                    require(mask && basis,"empty factor");
                    push(basis,mask);
                }
            }
        }
        start.push_back(uint32_t(factors.size()));
        require(r.pos==bytes.size(),"trailing data");
        // Only the padding can be inspected here. GPU evaluation handles
        // every actual vertex in both the direct and the cached path.
        for(uint32_t i=count;i<tiles*64;++i) {
            uint32_t pad=0;
            for(uint32_t j=start[tiles-1];j<start[tiles];++j) {
                const auto& f=factors[j];
                if(((i&32)?f.hi:f.lo)&(1u<<(i&31))) pad^=f.rgba;
            }
            require(!pad,"nonzero padding");
        }
    }
};

inline ComPtr<ID3D11Buffer> makeBuffer(ID3D11Device* dev, UINT count, UINT stride, const void* src, ID3D11ShaderResourceView** view) {
    D3D11_BUFFER_DESC b{};
    b.ByteWidth=count*stride;
    b.BindFlags=D3D11_BIND_SHADER_RESOURCE|(src?0:D3D11_BIND_UNORDERED_ACCESS);
    b.StructureByteStride=stride;
    b.MiscFlags=D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
    b.Usage=src?D3D11_USAGE_IMMUTABLE:D3D11_USAGE_DEFAULT;
    D3D11_SUBRESOURCE_DATA data{src,0,0};
    ComPtr<ID3D11Buffer> buf;
    check(dev->CreateBuffer(&b,src?&data:nullptr,buf.GetAddressOf()),"CreateBuffer");
    D3D11_SHADER_RESOURCE_VIEW_DESC desc{};
    desc.ViewDimension=D3D11_SRV_DIMENSION_BUFFER;
    desc.Buffer.NumElements=count;
    check(dev->CreateShaderResourceView(buf.Get(),&desc,view),"CreateShaderResourceView");
    return buf;
}

inline ComPtr<ID3D11ComputeShader> computeShader(ID3D11Device* dev, const char* path) {
    auto src=readFile(path,1024*1024);
    ComPtr<ID3DBlob> code, errors;
    D3D_SHADER_MACRO definitions[]={{"ATG_BUILD_CS","1"},{nullptr,nullptr}};
    HRESULT hr=D3DCompile(src.data(),src.size(),path,definitions,nullptr,"CSMain","cs_5_0",
        D3DCOMPILE_OPTIMIZATION_LEVEL3 | D3DCOMPILE_ENABLE_STRICTNESS,0,
        code.GetAddressOf(),errors.GetAddressOf());
    if(FAILED(hr) && errors.Get()) throw std::runtime_error(static_cast<const char*>(errors->GetBufferPointer()));
    check(hr,"compute shader compilation");
    ComPtr<ID3D11ComputeShader> shader;
    check(dev->CreateComputeShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,shader.GetAddressOf()),"CreateComputeShader");
    return shader;
}
} // namespace soma_atg

struct AtgGpu {
    uint32_t vertexCount=0, factorCount=0, verified=0, mismatches=0, factorBytes=0, cachedBytes=0;
    Microsoft::WRL::ComPtr<ID3D11ShaderResourceView> views[3];

    void bind(ID3D11DeviceContext* ctx) const {
        ID3D11ShaderResourceView* resources[]={views[0].Get(),views[1].Get(),views[2].Get()};
        ctx->VSSetShaderResources(4,3,resources);
    }

    // Initialization uses an immediate context. It releases CS bindings after use.
    void init(ID3D11Device* dev, ID3D11DeviceContext* ctx, const char* fieldPath,
              const char* shaderPath, const char* verifyPath=nullptr, uint32_t count=757055) {
        using namespace soma_atg;
        require(dev && ctx && fieldPath && shaderPath,"missing device, context or path");
        require(count>0 && count<=65535u*64,"invalid vertex count");
        vertexCount=count;
        verified=mismatches=0;
        const uint32_t tiles=(count+63)/64;
        Stream s(readFile(fieldPath,16+1473u*tiles),count);
        factorCount=uint32_t(s.factors.size());
        if(s.factors.empty()) s.factors.push_back({}); // D3D buffers cannot have zero size.
        factorBytes=uint32_t(s.start.size()*4+s.factors.size()*sizeof(Factor));
        cachedBytes=tiles*64*4;
        
        makeBuffer(dev,tiles+1,4,s.start.data(),views[0].ReleaseAndGetAddressOf());
        makeBuffer(dev,UINT(s.factors.size()),sizeof(Factor),s.factors.data(),views[1].ReleaseAndGetAddressOf());
        views[2].Reset();
        if(verifyPath) expand(dev,ctx,shaderPath,verifyPath);
    }
    void expand(ID3D11Device* dev,ID3D11DeviceContext* ctx,const char* shaderPath,const char* verifyPath=nullptr){
        using namespace soma_atg;
        const uint32_t count=vertexCount,tiles=(count+63)/64;
        auto shader=computeShader(dev,shaderPath);
        auto cache=makeBuffer(dev,tiles*64,4,nullptr,views[2].ReleaseAndGetAddressOf());
        D3D11_UNORDERED_ACCESS_VIEW_DESC desc{};
        desc.ViewDimension=D3D11_UAV_DIMENSION_BUFFER;
        desc.Buffer.NumElements=tiles*64;
        ComPtr<ID3D11UnorderedAccessView> output;
        check(dev->CreateUnorderedAccessView(cache.Get(),&desc,output.GetAddressOf()),"CreateUnorderedAccessView");
        ID3D11ShaderResourceView* inputs[]={views[0].Get(),views[1].Get()};
        ctx->CSSetShaderResources(4,2,inputs);
        ctx->CSSetUnorderedAccessViews(0,1,output.GetAddressOf(),nullptr);
        ctx->CSSetShader(shader.Get(),nullptr,0);
        ctx->Dispatch(tiles,1,1);
        ID3D11UnorderedAccessView* none=nullptr;
        ctx->CSSetUnorderedAccessViews(0,1,&none,nullptr);
        ID3D11ShaderResourceView* empty[2]={};
        ctx->CSSetShaderResources(4,2,empty);
        ctx->CSSetShader(nullptr,nullptr,0);
        if(!verifyPath) return;

        auto expected=readFile(verifyPath,count*4);
        require(expected.size()==count*4,"wrong verification field length");
        D3D11_BUFFER_DESC staging{};
        staging.Usage=D3D11_USAGE_STAGING;
        staging.ByteWidth=cachedBytes;
        staging.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        ComPtr<ID3D11Buffer> readback;
        check(dev->CreateBuffer(&staging,nullptr,readback.GetAddressOf()),"create verification buffer");
        ctx->CopyResource(readback.Get(),cache.Get());
        D3D11_MAPPED_SUBRESOURCE mapped{};
        check(ctx->Map(readback.Get(),0,D3D11_MAP_READ,0,&mapped),"read verification buffer");
        auto p=static_cast<const uint8_t*>(mapped.pData);
        for(uint32_t i=0;i<count;++i)
            if(std::memcmp(p+4*i,expected.data()+4*i,4)) ++mismatches;
        bool padding=true;
        for(uint32_t i=count*4;i<cachedBytes;++i) if(p[i]) padding=false;
        ctx->Unmap(readback.Get(),0);
        verified=count-mismatches;
        require(padding,"GPU padding mismatch");
        require(!mismatches,"GPU vertex field mismatch");
    }
};
