// Soma Flight. Specialization of Soma's native Direct3D 11 renderer.
#include "d3d.h"
#include <io.h>
#include <fcntl.h>
#include <numeric>
#include "shots.h"

struct Mesh {
    UINT count=0,vertices=0;
    ComPtr<ID3D11Buffer> vb,ib;
    void read(Render& r,const char* file){
        ifstream f(file,ios::binary);
        if(!f.read((char*)&vertices,4)||!f.read((char*)&count,4)||!vertices||vertices>3500000||!count||count>12000000||count%3)
            throw runtime_error(string("Missing or invalid mesh ")+file);
        vector<float> vertex(12*vertices);
        vector<UINT> idx(count);
        if(!f.read((char*)vertex.data(),48*vertices)||!f.read((char*)idx.data(),4*count)
           || *max_element(idx.begin(),idx.end())>=vertices || f.peek()!=EOF)
            throw runtime_error(string("Incorrect mesh size ")+file);
        vb=r.buffer(48*vertices,D3D11_BIND_VERTEX_BUFFER,vertex.data());
        ib=r.buffer(4*count,D3D11_BIND_INDEX_BUFFER,idx.data());
        cerr<<file<<"   vertices "<<vertices<<"   triangles "<<count/3<<"\n";
    }
    void draw(ID3D11DeviceContext *c){
        UINT stride=48,off=0;
        c->IASetVertexBuffers(0,1,vb.GetAddressOf(),&stride,&off);
        c->IASetIndexBuffer(ib.Get(),DXGI_FORMAT_R32_UINT,0);
        c->DrawIndexed(count,0,0);
    }
};
struct Flight:Render{
    Mesh wing,scales,strings,body,wide,hand;
    AtgGpu atg;
    ComPtr<ID3D11VertexShader> vs,quad;
    ComPtr<ID3D11PixelShader> ps,xray,lens,integrate,resolve,bloom;
    ComPtr<ID3D11RasterizerState> raster;
    ComPtr<ID3D11BlendState> plus;
    ComPtr<ID3D11SamplerState> linear;
    ComPtr<ID3D11InputLayout> layout;
    ComPtr<ID3D11Buffer> cb;
    ComPtr<ID3D11Texture2D> copy;
    ComPtr<ID3D11Query> interval,begin,end;
    string device;
    Image tex[5],sample,depth,accum,glow;
    #include "texture.inc"
    void init(UINT width,bool verify){
        W=width;H=width*9/16;
        D3D_FEATURE_LEVEL level=D3D_FEATURE_LEVEL_11_0;
        ok(D3D11CreateDevice(nullptr,D3D_DRIVER_TYPE_HARDWARE,nullptr,0,&level,1,D3D11_SDK_VERSION,&d,nullptr,&c),"D3D11");
        ComPtr<IDXGIDevice> dx;ok(d.As(&dx),"DXGI");
        ComPtr<IDXGIAdapter> adapter;ok(dx->GetAdapter(&adapter),"Adapter");
        DXGI_ADAPTER_DESC desc{};ok(adapter->GetDesc(&desc),"Description");
        wstring name=desc.Description;device.assign(name.begin(),name.end());
        cerr<<device<<"  "<<W<<"x"<<H<<"\n";
        auto vertex=[&](const char* fn,ComPtr<ID3D11VertexShader>& shader){
            auto code=compile(fn,"vs_5_0");
            ok(d->CreateVertexShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),fn);
            return code;
        };
        auto pixel=[&](const char* fn,ComPtr<ID3D11PixelShader>& shader){
            auto code=compile(fn,"ps_5_0");
            ok(d->CreatePixelShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader),fn);
        };
        auto code=vertex("surfaceVS",vs);vertex("screenVS",quad);
        pixel("shadePS",ps);pixel("rayPS",xray);pixel("irisPS",lens);
        pixel("accumulatePS",integrate);pixel("resolvePS",resolve);pixel("brightPS",bloom);
        D3D11_INPUT_ELEMENT_DESC attrs[]={
            {"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D11_INPUT_PER_VERTEX_DATA,0},
            {"NORMAL",0,DXGI_FORMAT_R32G32B32_FLOAT,0,12,D3D11_INPUT_PER_VERTEX_DATA,0},
            {"TEXCOORD",0,DXGI_FORMAT_R32G32_FLOAT,0,24,D3D11_INPUT_PER_VERTEX_DATA,0},
            {"TEXCOORD",1,DXGI_FORMAT_R32G32B32A32_FLOAT,0,32,D3D11_INPUT_PER_VERTEX_DATA,0}};
        ok(d->CreateInputLayout(attrs,4,code->GetBufferPointer(),code->GetBufferSize(),&layout),"Layout");
        D3D11_RASTERIZER_DESC r{};r.CullMode=D3D11_CULL_NONE;r.FillMode=D3D11_FILL_SOLID;r.DepthClipEnable=TRUE;
        ok(d->CreateRasterizerState(&r,&raster),"Rasterizer");
        D3D11_SAMPLER_DESC samp{};samp.Filter=D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        samp.AddressU=samp.AddressV=samp.AddressW=D3D11_TEXTURE_ADDRESS_CLAMP;
        samp.ComparisonFunc=D3D11_COMPARISON_NEVER;samp.MaxLOD=D3D11_FLOAT32_MAX;
        ok(d->CreateSamplerState(&samp,&linear),"Sampler");
        D3D11_BLEND_DESC b{};auto& a=b.RenderTarget[0];a.BlendEnable=true;
        a.SrcBlend=a.SrcBlendAlpha=a.DestBlend=a.DestBlendAlpha=D3D11_BLEND_ONE;
        a.BlendOp=a.BlendOpAlpha=D3D11_BLEND_OP_ADD;
        a.RenderTargetWriteMask=D3D11_COLOR_WRITE_ENABLE_ALL;
        ok(d->CreateBlendState(&b,&plus),"Accumulation");
        color=make(W,H,DXGI_FORMAT_R8G8B8A8_UNORM);
        sample=make(W,H,DXGI_FORMAT_R16G16B16A16_FLOAT);
        accum=make(W,H,DXGI_FORMAT_R16G16B16A16_FLOAT);
        glow=make(W/4,H/4,DXGI_FORMAT_R11G11B10_FLOAT);
        depth=make(W,H,DXGI_FORMAT_R32_TYPELESS,true,false);
        one=staging(1,1);copy=staging(W,H);
        cb=buffer(sizeof(Shot),D3D11_BIND_CONSTANT_BUFFER,nullptr);
        D3D11_QUERY_DESC q{};q.Query=D3D11_QUERY_TIMESTAMP_DISJOINT;
        ok(d->CreateQuery(&q,&interval),"Clock");q.Query=D3D11_QUERY_TIMESTAMP;
        ok(d->CreateQuery(&q,&begin),"Clock");ok(d->CreateQuery(&q,&end),"Clock");
        wing.read(*this,"wing.bin");body.read(*this,"body.bin");hand.read(*this,"hand.bin");
        scales.read(*this,"scales.bin");strings.read(*this,"leads.bin");wide.read(*this,"body_wide.bin");
        atg.init(d.Get(),c.Get(),"camber.atg","atg.hlsl",verify?"camber.rgba":nullptr,wing.vertices);
        if(!verify)atg.expand(d.Get(),c.Get(),"atg.hlsl");
        cerr<<"ATG1 wing records "<<atg.vertexCount<<"   verified "<<atg.verified<<"   factors "<<atg.factorCount<<"\n";
        const wchar_t* names[]={L"wing1.jpg",L"wing2.jpg",L"wing3.jpg",L"wing4.jpg",L"title.png"};
        for(int i=0;i<5;i++)tex[i]=texture(names[i],false);
        ID3D11ShaderResourceView* flat[]={tex[0].srv.Get(),tex[1].srv.Get(),tex[2].srv.Get(),tex[3].srv.Get(),tex[4].srv.Get()};
        c->PSSetShaderResources(0,4,flat);
        c->PSSetShaderResources(10,1,flat+4);
        c->VSSetConstantBuffers(0,1,cb.GetAddressOf());
        c->PSSetConstantBuffers(0,1,cb.GetAddressOf());
        c->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        c->PSSetSamplers(0,1,linear.GetAddressOf());c->RSSetState(raster.Get());
        atg.bind(c.Get());
    }
    void fullscreen(ID3D11PixelShader* shader){
        c->IASetInputLayout(nullptr);
        c->VSSetShader(quad.Get(),nullptr,0);c->PSSetShader(shader,nullptr,0);c->Draw(3,0);
    }
    void blend(bool enabled){c->OMSetBlendState(enabled?plus.Get():nullptr,nullptr,~0u);}
    void draw(int frame,int samples){
        const int scene=cut(frame);
        const bool scan=scene==5;
        if(scene==9||frame<7)samples=1;
        const float empty[4]={};
        ID3D11ShaderResourceView* none[3]={};
        c->PSSetShaderResources(7,3,none);
        c->ClearRenderTargetView(accum.rtv.Get(),empty);
        viewport(W,H);
        for(int j=0;j<samples;j++){
            Shot s=pose(frame,j,samples,W,H);
            c->UpdateSubresource(cb.Get(),0,nullptr,&s,0,0);
            if(scene==9||frame<7)break;
            if(scene==3){
                c->OMSetRenderTargets(1,accum.rtv.GetAddressOf(),nullptr);blend(true);
                fullscreen(lens.Get());blend(false);continue;
            }
            c->PSSetShaderResources(7,1,none);
            if(scan){
                c->OMSetRenderTargets(1,accum.rtv.GetAddressOf(),nullptr);blend(true);
            }else{
                c->OMSetRenderTargets(1,sample.rtv.GetAddressOf(),depth.dsv.Get());
                c->ClearRenderTargetView(sample.rtv.Get(),empty);
                c->ClearDepthStencilView(depth.dsv.Get(),D3D11_CLEAR_DEPTH,1,0);
            }
            c->IASetInputLayout(layout.Get());c->VSSetShader(vs.Get(),nullptr,0);
            c->PSSetShader(scan?xray.Get():ps.Get(),nullptr,0);
            if(scene==7||scene==8)hand.draw(c.Get());
            if(scene!=7){
                if(scene!=1)(scene==6?body:wide).draw(c.Get());
                if(scene!=6)wing.draw(c.Get());
                if(scene==1)scales.draw(c.Get());
                if(scene==0||scene==2||scene==4)strings.draw(c.Get());
            }
            if(!scan){
                c->OMSetRenderTargets(1,accum.rtv.GetAddressOf(),nullptr);
                c->PSSetShaderResources(7,1,sample.srv.GetAddressOf());
                blend(true);fullscreen(integrate.Get());
            }
            blend(false);
        }
        Shot fixed=pose(frame,0,1,W,H);fixed.viewport.w=1.f/samples;
        c->UpdateSubresource(cb.Get(),0,nullptr,&fixed,0,0);
        c->OMSetRenderTargets(1,glow.rtv.GetAddressOf(),nullptr);
        c->PSSetShaderResources(8,1,accum.srv.GetAddressOf());
        viewport(W/4,H/4);fullscreen(bloom.Get());
        c->OMSetRenderTargets(1,color.rtv.GetAddressOf(),nullptr);
        c->PSSetShaderResources(9,1,glow.srv.GetAddressOf());
        viewport(W,H);fullscreen(resolve.Get());
    }
    void send(vector<unsigned char>& data){
        fetchRows(color.tex.Get(),copy.Get(),0,H,data.data());
        if(fwrite(data.data(),1,data.size(),stdout)!=data.size())throw runtime_error("Video pipe closed");
    }
    template<class T> T query(ID3D11Query* q){
        T v{};double start=now();
        while(true){auto h=c->GetData(q,&v,sizeof(v),0);ok(h,"GPU time");
            if(h==S_OK)return v;if(now()-start>10)throw runtime_error("Timer expired");Sleep(1);}
    }
    void bench(int n,int k){
        draw(n,k);sync();draw(n,k);sync();
        for(int j=0;j<3;j++){
            double start=now();c->Begin(interval.Get());c->End(begin.Get());draw(n,k);
            c->End(end.Get());c->End(interval.Get());sync();double elapsed=(now()-start)*1e3;
            auto clock=query<D3D11_QUERY_DATA_TIMESTAMP_DISJOINT>(interval.Get());
            auto a=query<UINT64>(begin.Get()),b=query<UINT64>(end.Get());
            if(clock.Disjoint||a>=b)throw runtime_error("GPU timing invalid");
            cout<<n<<","<<k<<","<<j<<","<<elapsed<<","<<1e3*(b-a)/clock.Frequency<<"\n";
        }
    }
};
int main(int argc,char**argv)try{
    ok(CoInitializeEx(nullptr,COINIT_MULTITHREADED),"COM");
    if(argc<2){cerr<<"Use --frames width spp 36 69 143 ... | --film width spp [start end] | --bench width spp | --matched width\n";return 1;}
    string mode=argv[1];int w=argc>2?stoi(argv[2]):1920,k=argc>3?stoi(argv[3]):0;
    if(w<320||w>8192||w%16||k<0||k>512)throw runtime_error("Width must be a multiple of 16 in 320..8192. Use 0..512 samples.");
    double start=now();Flight engine;engine.init(w,mode!="--film");
    cerr<<"Setup "<<now()-start<<" s\n";start=now();
    if(mode=="--bench"||mode=="--matched"){
        cout<<"frame,spp,run,wall_ms,gpu_ms\n"<<fixed<<setprecision(5);
        int baseline[]={24,16,24,16,32,16,24,32,24,16},i=0;
        for(auto n:{36,69,121,143,169,195,224,255,298,331})
            engine.bench(n,mode=="--matched"?baseline[i++]:(k?k:budget(n)));
    }else if(mode=="--frames"){
        for(int j=4;j<argc;j++){
            int n=stoi(argv[j]);if(n<0||n>=370)throw runtime_error("Frame out of range");
            engine.draw(n,k?k:budget(n));engine.sync();
            engine.save("frame"+to_string(n)+".png");
        }
    }else if(mode=="--film"){
        int a=argc>4?stoi(argv[4]):0,b=argc>5?stoi(argv[5]):369;
        if(a<0||b>369||b<a)throw runtime_error("Invalid frame range");
        _setmode(_fileno(stdout),_O_BINARY);
        vector<unsigned char> data(engine.W*engine.H*4);
        double total=0,transfer=0;
        for(int n=a;n<=b;n++){
            double z=now();
            if(n<=339||n==a){
                engine.draw(n,k?k:budget(n));engine.sync();total+=now()-z;
            }
            z=now();engine.send(data);transfer+=now()-z;
            if(n%24==0)cerr<<"frame "<<n<<"  elapsed "<<now()-start<<" s\n";
        }
        cerr<<"draw_s "<<total<<"  readback_and_pipe_s "<<transfer<<"\n";
    }else throw runtime_error("Unknown command");
    cerr<<"elapsed_s "<<now()-start<<"\n";
    return 0;
}catch(const exception& e){cerr<<e.what()<<"\n";return 2;}
