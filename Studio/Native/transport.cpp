// Native Astra controls for Soma. This file follows player.cpp in build.py.
// All D3D calls stay on the owner thread. Each copy is queued after its draw,
// and before the next draw can replace the color buffer. No frame skipping.
#include <charconv>
#include "quality.h"
#include "metrics.h"
namespace {
int number(const string& s,int lo,int hi) {
    int n=0;auto end=s.data()+s.size();auto r=from_chars(s.data(),end,n);
    if(r.ec!=errc()||r.ptr!=end||n<lo||n>hi)throw runtime_error("Out of range integer: "+s);
    return n;
}
struct Pipe {
    Player& p;
    vector<ComPtr<ID3D11Texture2D>> ring;
    HANDLE fd=GetStdHandle(STD_OUTPUT_HANDLE);
    size_t head=0,pending=0,sent=0;
    soma_metrics::Job* metrics;
    vector<int> submitted;
    Pipe(Player& player,int slots,soma_metrics::Job* job=nullptr)
        :p(player),metrics(job && job->enabled ? job : nullptr),submitted(metrics?slots:0){
        ring.push_back(p.copy);
        for(int j=1;j<slots;++j)ring.push_back(p.staging(p.W,p.H));
    }
    void sendBytes(const unsigned char* ptr,DWORD n){
        while(n){
            DWORD written=0;
            if(!WriteFile(fd,ptr,n,&written,nullptr)||!written)throw runtime_error("Video output closed");
            ptr+=written;n-=written;
        }
    }
    void drain(){
        if(!pending)return;
        if(metrics)metrics->current=submitted[head];
        auto slot=ring[head].Get();
        D3D11_MAPPED_SUBRESOURCE m{};
        // Map waits for this frame. Frames in later slots can still be drawing.
        ok(p.c->Map(slot,0,D3D11_MAP_READ,0,&m),"Map video frame");
        try{
            const unsigned char* v=static_cast<const unsigned char*>(m.pData);
            DWORD row=p.W*4;
            if(row==m.RowPitch)sendBytes(v,row*p.H);
            else for(unsigned y=0;y<p.H;y++)sendBytes(v+y*m.RowPitch,row);
        }catch(...){p.c->Unmap(slot,0);throw;}
        p.c->Unmap(slot,0);head=(head+1)%ring.size();pending--;sent++;
        if(metrics)metrics->delivered();
    }
    void enqueue(int f,int n){
        require(pending<ring.size(),"Full frame queue");
        if(metrics)submitted[(head+pending)%ring.size()]=metrics->current=f;
        p.renderFrame(f,n);
        p.c->CopyResource(ring[(head+pending)%ring.size()].Get(),p.color.tex.Get());
        ++pending;
        if(pending==ring.size())drain();
    }
    void finish(){while(pending)drain();}
};
}
#include "mask_command.h"
int main(int argc,char**argv)try{
    soma_cgi::options(argc,argv);
    if(argc==1||(argc==2&&(string(argv[1])=="--help"||string(argv[1])=="--version"))){
        cout<<"Soma 3.0.0-beta.23 by Neuronn\n";
        if(argc==1||string(argv[1])=="--help")
            cout<<"Soma.exe --device | --capabilities | --version\n"
                <<"Soma.exe --mask-cache FILE|- [TILE:BIT ...]  (binary rows in, JSON out)\n"
                <<"Soma.exe --pack INPUT.rgba OUTPUT\n"
                <<"Soma.exe --unpack INPUT.atg VERTEX_COUNT  (binary RGBA)\n"
                <<"Soma.exe file.scene --snapshot WIDTH[xHEIGHT] SAMPLES FRAME OUTPUT.png\n"
                <<"Soma.exe file.scene --bench WIDTH SAMPLES FRAME [FRAME ...]\n"
                <<"Soma.exe file.scene --film WIDTH[xHEIGHT] SAMPLES FIRST LAST  (binary RGBA)\n"
                <<"Soma.exe file.scene --batch WIDTH[xHEIGHT] SAMPLES FRAME[:SAMPLES] ...\n"
                <<"Set SOMA_METRICS=1 for a job summary on stderr or frames for output intervals.\n"
                <<"CGI is on by default. Append --no-cgi after the other arguments to opt out.\n"
                <<"Use --no-adaptive for the full lighting budget. CGI stays on.\n"
                <<"For software rendering, set SOMA_DEVICE=warp.\n";
        return 0;
    }
    if(argc==2&&string(argv[1])=="--device"){
        ok(CoInitializeEx(nullptr,COINIT_MULTITHREADED),"COM");
        Player p;p.deviceSetup(320,180);
        cout<<"{\"adapter\":"<<quoted(p.device)<<",\"device\":\""<<(p.software?"warp":"hardware")
            <<"\",\"feature_level\":\"11.0\",\"dedicated_bytes\":"<<p.videoMemory<<"}\n";
        return 0;
    }
    if(argc>=2&&string(argv[1])=="--mask-cache")return soma_mask::command(argc,argv);
    if(argc==4&&string(argv[1])=="--pack"){motion::pack(argv[2],argv[3]);return 0;}
    // Reuse the reference ATG1 decoder for private geometry edits. Emit the
    // four original joint or weight bytes per vertex, with no tile padding.
    if(argc==4&&string(argv[1])=="--unpack"){
        const int count=number(argv[3],1,3500000),tiles=(count+63)/64;
        auto raw=soma_atg::readFile(argv[2],16u+961u*tiles);
        auto rows=atg::decode(raw,8,8*tiles);
        vector<uint32_t> out(count);
        for(int i=0;i<tiles*64;i++){
            if(i<count){
                require(!(rows[i]>>32),"Non-RGBA ATG1 row");
                out[i]=static_cast<uint32_t>(rows[i]);
            }else require(!rows[i],"Nonzero ATG1 tail padding");
        }
        _setmode(_fileno(stdout),_O_BINARY);
        cout.write(reinterpret_cast<const char*>(out.data()),4*count);
        require(bool(cout),"Unpack output closed");return 0;
    }
    if(argc>1&&string(argv[argc-1])=="--proxy"){
        useProxy=true;--argc;
        soma_cgi::options(argc,argv);
    }
    if(argc==2&&string(argv[1])=="--capabilities"){
        cout<<R"({"renderer":"Soma","version":"3.0.0-beta.23","publisher":"Neuronn","indexed_samples":true,"devices":["hardware","warp"],"cgi":{"default":true,"stages":12,"slot":4,"hdri":"RGBE","opt_out":"--no-cgi"},"adaptive":{"default":true,"slot":5,"minimum_samples":12,"opt_out":"--no-adaptive"},"medium_slot":3,"volume_integration":true,"max_volume_planes":256,"expression_channels":16,"expression_slot":2,"protocol":2,"metrics":{"schema":1,"env":"SOMA_METRICS","values":["1","frames"],"modes":["film","batch"],"stream":"stderr","prefix":"SOMA_METRICS ","local_memory":"DXGI sampled process bytes"},"max_color_attachments":8,"comparison_sampler":true,"srgb_textures":true,"probe":{"format":"rgba16f","mip_chain":"full","automatic":true,"max_dimension":16384},"rayrig":{"gpu_refit":true,"per_sample":true,"proxy":false},"raymesh":{"trees":16,"triangles":1000000,"space":"local","slots":[96,97,98,99],"smooth_normals":true,"attributes":true,"attribute_slot":101},"creases":{"slot":100,"triangles":1000000,"angle_degrees":[1,179]},"stratified_lens":true,"transport_controls":["scatter","contact","bounce","optics"],"dual_quaternion":true,"joints":256,"influences":4,"proxy":true,"codec":"ATG1","mask_cache":{"policy":"smallest_index","layouts":["plane","dictionary","factor"],"tile_rows":64,"bits":32,"max_queries":512},"gpu":"D3D11","video":"rgba8","modes":["snapshot","film","live","batch","bench","frames","tune","mask-cache","pack","unpack","vertices"],"width":[320,8192],"height":[180,8192],"samples":[0,512]})"<<"\n";return 0;
    }
    if(argc<6)throw runtime_error("Soma file.scene --film|--live WIDTH[xHEIGHT] SAMPLES FIRST LAST or --batch WIDTH SAMPLES FRAME[:SAMPLES] ...");
    string mode=argv[2];
    if(mode=="--bench"||mode=="--frames")return referenceMain(argc,argv);
    const bool live=mode=="--live",film=mode=="--film",batch=mode=="--batch";
    const bool tune=mode=="--tune",vertices=mode=="--vertices";
    const bool snapshot=mode=="--snapshot";
    require(live||film||batch||tune||vertices||snapshot,"Unknown mode");
    fs::path dest;
    if(snapshot){
        require(argc==7,"Expected --snapshot size samples frame output.png");
        dest=fs::absolute(fs::u8path(argv[6]));
        require(_wcsicmp(dest.extension().c_str(),L".png")==0,"Choose a PNG file");
        require(!fs::exists(dest),"Output already exists. Choose a new file.");
    }
    auto path=fs::absolute(fs::u8path(argv[1]));fs::current_path(path.parent_path());
    string size=argv[3];size_t x=size.find('x');int w=number(size.substr(0,x),320,8192);
    int h=x==string::npos?w*9/16:number(size.substr(x+1),180,8192);
    require(x!=string::npos||w%16==0,"16:9 width must be a multiple of 16");
    bool automatic=film&&string(argv[4])=="auto";
    int count=automatic?0:number(argv[4],0,512),first=499999,last=0;
    vector<pair<int,int>> jobs;
    if(snapshot){
        first=last=number(argv[5],0,499999);
    }else if(tune){
        require(argc>=7,"Expected --tune size reference first last [n ...] [--limits mae rms p99]");
        first=number(argv[5],0,499999);last=number(argv[6],first,499999);
    }else if(vertices){
        require(argc==7||argc==8,"Expected --vertices width 0 first mesh [last]");
        first=number(argv[5],0,499999);last=argc==8?number(argv[7],first,499999):first;
    }else if(batch){
        for(int i=5;i<argc;i++){
            string a=argv[i];auto colon=a.find(':');
            int f=number(a.substr(0,colon),0,499999);
            int n=colon==string::npos?count:number(a.substr(colon+1),0,512);
            jobs.emplace_back(f,n);first=min(first,f);last=max(last,f);
        }
    }else{
        require(argc==7,"Expected a first and last frame");
        first=number(argv[5],0,499999);last=number(argv[6],first,499999);
    }
    soma_metrics::Job job(film,batch,first,last,jobs.size());
    ok(CoInitializeEx(nullptr,COINIT_MULTITHREADED),"COM");
    _setmode(_fileno(stdout),_O_BINARY);
    const double start=now();
    Player p;p.deviceSetup(w,h);
    job.attach(p);
    try{p.parse(path.filename().string(),first,last,!film);}
    catch(...){
        if(job.enabled && p.first>=0 && p.last>=p.first){
            if(batch){
                for(const auto& item:jobs)if(item.first<p.first || item.first>p.last){
                    job.current=item.first;break;
                }
            }else if(first<p.first || first>p.last)job.current=first;
            else if(last>p.last)job.current=p.last+1;
        }
        throw;
    }
    if(snapshot){
        p.renderFrame(first,count);p.sync();
        fs::create_directories(dest.parent_path());
        auto stage=dest;
        stage+=L".soma-"+to_wstring(GetCurrentProcessId())+L".tmp";
        require(!fs::exists(stage),"Temporary file exists. Choose another name.");
        try{
            p.save(stage);
            if(!MoveFileW(stage.c_str(),dest.c_str()))throw runtime_error("Cannot save output. Check permissions and file name.");
        }catch(...){DeleteFileW(stage.c_str());throw;}
        cerr<<"Saved "<<dest.u8string()<<"\n";
        return 0;
    }
    if(vertices){
        string name=argv[6];auto& mesh=p.shapes.at(name);
        for(int frame=first;frame<=last;frame++){
            p.skins.at(name).apply(p.c.Get(),float(frame-p.first));
        auto out=motion::cpuCopy(p,mesh.vb.Get(),mesh.vertices*48);
        cout.write((const char*)out.data(),out.size());require(bool(cout),"Vertex output closed");
        }
        return 0;
    }
    if(tune||automatic){
        vector<int> levels;
        double limits[3]={.95,2.,8.};
        int reference=automatic?48:count;
        for(int k=7;k<argc;k++){
            if(string(argv[k])=="--limits"){
                require(k+4==argc,"Need three limits");
                for(int i=0;i<3;i++){
                    string v=argv[++k];size_t pos=0;
                    limits[i]=stod(v,&pos);require(pos==v.size()&&isfinite(limits[i])&&limits[i]>=0,"Invalid limits");
                }
            }else levels.push_back(number(argv[k],1,512));
        }
        if(levels.empty())for(int n:{4,8,12,16,24,32})if(n<reference)levels.push_back(n);
        count=chooseSamples(p,first,last,reference,levels,tune?cout:cerr,path.filename().string(),limits[0],limits[1],limits[2]);
        if(tune)return 0;
        for(auto& g:p.groups)g.done=false;
    }
    // Use the same draw order and sample positions as the reference renderer.
    int slots=live?1:(size_t(w)*h>10000000?2:3);
    if(film)slots=min(slots,last-first+1);
    if(batch)slots=min(slots,(int)jobs.size());
    Pipe pipe(p,slots,&job);
    const double ready=now();
    job.begin(ready);
    cerr<<"Setup "<<ready-start<<" s slots "<<slots<<"\n";
    auto independent=[&](int f,int n){
        // 'once' buffers can depend on the frame at the start of a new shot.
        for(auto& g:p.groups)g.done=false;
        pipe.enqueue(f,n);
    };
    if(live){
        string line;
        while(getline(cin,line)&&line!="quit"){
            istringstream in(line);string frame,samples,extra;
            if(!(in>>frame))throw runtime_error("Expected frame [samples]");
            int f=number(frame,first,last);
            int n=in>>samples?number(samples,0,512):count;
            require(!(in>>extra),"Extra field");
            independent(f,n);pipe.finish();
        }
    }else if(batch){
        for(auto [f,n]:jobs)independent(f,n);
    }else{
        for(int f=first;f<=last;++f)pipe.enqueue(f,count);
    }
    pipe.finish();
    job.success=true;
    cerr<<"frames "<<pipe.sent<<" render_and_output_s "<<now()-ready<<"\n";
    return 0;
}catch(const exception& e){cerr<<"Soma: "<<e.what()<<"\n";return 2;}

