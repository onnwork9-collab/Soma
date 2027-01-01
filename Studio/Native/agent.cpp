// Additional inspection mode for agents. Keep existing color and film modes intact.
#define main classicTransport
#include "transport.cpp"
#undef main

namespace measurement {
constexpr int slot = 64;  // Scene texture/pass slots end at 63.
constexpr char label[] = "__soma_measure_depth24";
constexpr char source[] = R"hlsl(
Texture2D<float> depthField : register(t64);
float4 encode(float4 pos : SV_POSITION) : SV_TARGET {
    float depth = depthField.Load(int3(int2(pos.xy),0));
    uint value = (uint)round(saturate(depth) * 16777215.0);
    return float4(depth < 1.0 ? 255.0 : 0.0,
                  value & 255u, (value >> 8) & 255u, (value >> 16) & 255u) / 255.0;
}
)hlsl";

void encoder(Player& p) {
    require(!p.pixels.count(label), "Reserved shader name in scene");
    ComPtr<ID3DBlob> code, errors;
    HRESULT hr = D3DCompile(source, strlen(source), "Soma measurement pass", nullptr,
                            nullptr, "encode", "ps_5_0", D3DCOMPILE_OPTIMIZATION_LEVEL3,
                            0, &code, &errors);
    if (FAILED(hr) && errors) throw runtime_error((const char*)errors->GetBufferPointer());
    ok(hr, "Compile depth encoder");
    ok(p.d->CreatePixelShader(code->GetBufferPointer(), code->GetBufferSize(),
                              nullptr, &p.pixels[label]), "Create depth encoder");
}

bool cameraDraw(Player& p, const Op& op, const string& mesh) {
    if (op.color == "-" || op.z == "-" || op.vert == "quad" || op.vert == "-")
        return false;
    if (find(op.objects.begin(), op.objects.end(), mesh) == op.objects.end())
        return false;
    const auto& z = p.outputs.at(op.z);
    return z.image.dsv && z.image.srv && z.w == int(p.W) && z.h == int(p.H);
}

// Keep all passes that write the selected mesh to its camera depth surface.
// Follow their inputs backwards to retain e.g. shadow mapping and separate fins.
// Remove other geometry from the camera depth test, including co-drawn floors.
// Actual scene pixel shaders run, so discard and SV_Depth remain effective.
string prepare(Player& p, const string& mesh) {
    require(p.shapes.count(mesh), "No mesh named " + mesh + " in the selected range");
    require(p.quad.Get() != nullptr, "Measurement needs a fullscreen quad shader");
    string depth;
    for (auto& group : p.groups) {
        if (group.last < p.startFrame || group.first > p.stopFrame) continue;
        for (auto& op : group.commands) {
            if (!cameraDraw(p,op,mesh)) continue;
            require(depth.empty() || op.z == depth, "Multiple camera depths for " + mesh);
            depth = op.z;
        }
    }
    require(!depth.empty(), "Need a full-resolution camera depth pass for " + mesh);
    set<string> needed;
    for (auto g = p.groups.rbegin(); g != p.groups.rend(); ++g) {
        vector<Op> keep;
        if (g->last >= p.startFrame && g->first <= p.stopFrame) {
            for (auto o = g->commands.rbegin(); o != g->commands.rend(); ++o) {
                Op draw = *o;
                if (cameraDraw(p,draw,mesh)) {
                    draw.objects = {mesh};
                } else {
                    const bool auxiliary=any_of(draw.secondary.begin(),draw.secondary.end(),
                        [&](const string& name){return needed.count(name)>0;});
                    if (!needed.count(draw.color) && !needed.count(draw.z) && !auxiliary) continue;
                    if (draw.z == depth) draw.z = "-";
                    if (draw.color == "-" && draw.z == "-") continue;
                }
                for (auto& input : draw.inputs) needed.insert(input.second);
                keep.push_back(move(draw));
            }
        }
        g->commands.assign(keep.rbegin(), keep.rend());
    }
    auto& groups = p.groups;
    groups.erase(remove_if(groups.begin(),groups.end(),
        [](const Group& g){return g.commands.empty();}),groups.end());
    encoder(p);
    Op output{"display", "-", "quad", label, "write", {}, {{slot, depth}}};
    groups.push_back({p.startFrame, p.stopFrame, 0, p.tracks.begin()->first,
                      "fixed", {output}, false});
    return depth;
}

int serve(int argc, char** argv) {
    if (argc > 2 && string(argv[argc-1]) == "--proxy") {
        useProxy=true; --argc;
        soma_cgi::options(argc,argv);
    }
    require(argc == 7 || (argc == 9 && string(argv[7]) == "--mesh"),
            "Expected file.scene --measure WIDTHxHEIGHT 1 FIRST LAST [--mesh NAME] [--proxy]");
    string mesh = argc == 9 ? argv[8] : "model";
    string size = argv[3];
    auto x = size.find('x');
    int width = number(size.substr(0,x), 320, 8192);
    require(x != string::npos || width % 16 == 0, "16:9 width must be a multiple of 16");
    int height = x == string::npos ? width * 9/16 : number(size.substr(x+1), 180, 8192);
    require(string(argv[4]) == "1", "Measurement uses one center sample");
    int first = number(argv[5],0,499999);
    int last = number(argv[6],first,499999);
    auto path = fs::absolute(argv[1]);
    fs::current_path(path.parent_path());
    ok(CoInitializeEx(nullptr,COINIT_MULTITHREADED),"COM");
    _setmode(_fileno(stdout),_O_BINARY);
    const double start = now();
    soma_cgi::measuring=true;
    Player p;
    p.deviceSetup(width,height);
    p.parse(path.filename().string(), first,last,true);
    auto depth = prepare(p, mesh);
    auto* dsv = p.outputs.at(depth).image.dsv.Get();
    Pipe pipe(p,1);
    cerr << "Depth " << depth << " mesh " << mesh
         << " setup_s " << now()-start << "\n";
    string line;
    while (getline(cin,line) && line != "quit") {
        istringstream in(line);
        string frame,extra;
        require(bool(in >> frame) && !(in >> extra), "Expected one frame number");
        int f = number(frame, first,last);
        for (auto& g : p.groups) g.done=false;
        p.c->ClearDepthStencilView(dsv,D3D11_CLEAR_DEPTH,1,0);
        pipe.enqueue(f,1);
        pipe.finish();
    }
    cerr << "measured_frames " << pipe.sent << "\n";
    return 0;
}
}

int main(int argc, char** argv) try {
    soma_cgi::options(argc,argv);
    if (argc >= 3 && string(argv[2]) == "--measure") return measurement::serve(argc,argv);
    if (argc == 2 && string(argv[1]) == "--capabilities") {
        cout << R"({"renderer":"Soma","version":"3.0.0-beta.23","publisher":"Neuronn","indexed_samples":true,"devices":["hardware","warp"],"cgi":{"default":true,"stages":12,"slot":4,"hdri":"RGBE","opt_out":"--no-cgi"},"adaptive":{"default":true,"slot":5,"minimum_samples":12,"opt_out":"--no-adaptive"},"medium_slot":3,"volume_integration":true,"max_volume_planes":256,"expression_channels":16,"expression_slot":2,"protocol":2,"metrics":{"schema":1,"env":"SOMA_METRICS","values":["1","frames"],"modes":["film","batch"],"stream":"stderr","prefix":"SOMA_METRICS ","local_memory":"DXGI sampled process bytes"},"max_color_attachments":8,"comparison_sampler":true,"srgb_textures":true,"probe":{"format":"rgba16f","mip_chain":"full","automatic":true,"max_dimension":16384},"raymesh":{"trees":16,"triangles":1000000,"space":"local","slots":[96,97,98,99],"smooth_normals":true,"attributes":true,"attribute_slot":101},"creases":{"slot":100,"triangles":1000000,"angle_degrees":[1,179]},"stratified_lens":true,"transport_controls":["scatter","contact","bounce","optics"],"dual_quaternion":true,"joints":256,"influences":4,"proxy":true,"codec":"ATG1","mask_cache":{"policy":"smallest_index","layouts":["plane","dictionary","factor"],"tile_rows":64,"bits":32,"max_queries":512},"gpu":"D3D11","video":"rgba8","modes":["snapshot","film","live","batch","bench","frames","tune","mask-cache","pack","unpack","vertices","measure"],"width":[320,8192],"height":[180,8192],"samples":[0,512],"measure":{"layout":"mask8_depth24le","samples":1,"default_mesh":"model","mesh_select":true}})" << "\n";
        return 0;
    }
    return classicTransport(argc,argv);
} catch (const exception& e) {
    cerr << "Soma: " << e.what() << "\n";
    return 2;
}
