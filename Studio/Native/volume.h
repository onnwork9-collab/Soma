// Members of Player. An optional 3D lighting integral, computed once per view.
// Every XY thread integrates a ray. A later fragment pass reads the prefix at depth.
ComPtr<ID3D11Buffer> mediumControls;
map<string,ComPtr<ID3D11ComputeShader>> volumeKernels;
map<int,ComPtr<ID3D11ShaderResourceView>> volumeTextures;
uint64_t volumeBytes=0;

void readMedium(istringstream& in,const string& where){
    require(!mediumControls,where+" duplicate medium");
    // sigmaD RGB, range, sigmaB RGB, g, ambient RGB, directional gain
    const float hi[]={4,4,4,2000,4,4,4,.95f,32,32,32,32};
    float values[12]{};
    for(unsigned i=0;i<12;i++){
        const float lo=i==3?.1f:i==7?-.95f:0.f;
        in>>values[i];
        require(bool(in)&&isfinite(values[i])&&values[i]>=lo&&values[i]<=hi[i],
                where+" invalid medium field "+to_string(i));
    }
    string extra;require(!(in>>extra),where+" extra medium parameter");in.clear();
    mediumControls=buffer(sizeof(values),D3D11_BIND_CONSTANT_BUFFER,values);
    c->PSSetConstantBuffers(3,1,mediumControls.GetAddressOf());
}

void createVolume(istringstream& in,const string& where){
    string key,extra;
    int pitch=0,depth=0;
    require(bool(in>>key>>pitch>>depth)&&!(in>>extra)&&!outputs.count(key)&&key!="-"
            &&key.find('+')==string::npos&&pitch>=2&&pitch<=128&&depth>=4&&depth<=256,
            where+" expected volume name pixel_pitch[2..128] planes[4..256]");
    in.clear();
    // Stay within both Direct3D's 3D texture dimensions and a per-scene budget.
    // For very large output sizes automatically reduce only the XY density.
    constexpr uint64_t budget=256ull<<20;
    int w=0,h=0;
    for(;pitch<=128;pitch++){
        w=(W+pitch-1)/pitch;h=(H+pitch-1)/pitch;
        if(w<=2048&&h<=2048&&volumeBytes+uint64_t(w)*h*depth*8<=budget)break;
    }
    require(pitch<=128,where+" volume storage limit");
    D3D11_TEXTURE3D_DESC a{};
    a.Width=w;a.Height=h;a.Depth=depth;a.MipLevels=1;
    a.Format=DXGI_FORMAT_R16G16B16A16_FLOAT;
    a.BindFlags=D3D11_BIND_SHADER_RESOURCE|D3D11_BIND_UNORDERED_ACCESS;
    ComPtr<ID3D11Texture3D> data;
    ok(d->CreateTexture3D(&a,nullptr,&data),"3D light grid");
    Output& target=outputs[key];target.w=w;target.h=h;
    ok(d->CreateShaderResourceView(data.Get(),nullptr,&target.image.srv),"3D sampling");
    ok(d->CreateUnorderedAccessView(data.Get(),nullptr,&target.volume),"3D integration");
    const uint64_t storage=uint64_t(w)*h*depth*8;
    volumeBytes+=storage;
    cerr<<"Volume "<<key<<" "<<w<<"x"<<h<<"x"<<depth<<" pitch "<<pitch<<" bytes "<<storage<<"\n";
}

void scheduleVolume(istringstream& in,const string& where,set<int>& inputSlots){
    Op op;
    require(!groups.empty()&&mediumControls&&bool(in>>op.color>>op.pix)
            &&outputs.count(op.color)&&outputs.at(op.color).volume&&volumeKernels.count(op.pix),
            where+" integrate needs a group, medium, volume and compute kernel");
    op.vert="@volume";op.z="-";op.action="integrate";
    set<int> used;
    string token;
    while(in>>token){
        size_t eq=token.find('=');
        require(eq!=string::npos&&eq>0&&eq<=2&&token.substr(0,eq).find_first_not_of("0123456789")==string::npos,
                where+" expected slot=source");
        int slot=stoi(token.substr(0,eq));string source=token.substr(eq+1);
        require(slot<64&&used.insert(slot).second&&source!=op.color&&outputs.count(source)
            &&outputs.at(source).image.srv,where+" invalid volume source "+token);
        inputSlots.insert(slot);op.inputs.emplace_back(slot,source);
    }
    groups.back().commands.push_back(move(op));
}

void integrateVolume(const Op& op){
    auto& target=outputs.at(op.color);
    c->CSSetShader(volumeKernels.at(op.pix).Get(),nullptr,0);
    c->CSSetConstantBuffers(0,1,cb.GetAddressOf());
    c->CSSetConstantBuffers(3,1,mediumControls.GetAddressOf());
    c->CSSetSamplers(0,1,linear.GetAddressOf());
    for(auto& [slot,srv]:volumeTextures)c->CSSetShaderResources(slot,1,srv.GetAddressOf());
    for(auto& [slot,key]:op.inputs)c->CSSetShaderResources(slot,1,outputs.at(key).image.srv.GetAddressOf());
    c->CSSetUnorderedAccessViews(0,1,target.volume.GetAddressOf(),nullptr);
    c->Dispatch((target.w+7)/8,(target.h+7)/8,1);
    // Release the bindings shared with the pose kernel and subsequent raster passes.
    ID3D11UnorderedAccessView* nil=nullptr;
    ID3D11ShaderResourceView* unused[64]={};
    ID3D11Buffer* empty=nullptr;
    c->CSSetUnorderedAccessViews(0,1,&nil,nullptr);
    c->CSSetShaderResources(0,64,unused);
    c->CSSetConstantBuffers(0,1,&empty);
    c->CSSetConstantBuffers(3,1,&empty);
    c->CSSetShader(nullptr,nullptr,0);
}
