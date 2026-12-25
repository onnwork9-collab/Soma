#pragma once
// Rest-space skeletal animation for the stock twelve-float scene vertex.
// Column-vector convention. Rotate X, Y and Z in that order, then inherit parent.
#include "../Codec/atg.h"
namespace motion {
inline void ensure(bool b,const string &why){if(!b) throw runtime_error("Motion: "+why);}
template<typename T> T get(istream &s) {T x{};ensure(bool(s>>x),"missing or malformed value");return x;}
inline int between(istream& s,int lo,int hi){int x=get<int>(s);ensure(x>=lo&&x<=hi,"integer outside supported range");return x;}
inline float scalar(istream& s,float bound=1e6f){float x=get<float>(s);ensure(isfinite(x)&&abs(x)<=bound,"invalid scalar");return x;}
inline V vec(istream& s,float bound=1e6f){return {scalar(s,bound),scalar(s,bound),scalar(s,bound)};}
inline void finish(istream& s){string extra;ensure(!(s>>extra),"unexpected extra data");}
inline float dotPose(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
inline V product(V a,V b){return {a.x*b.x,a.y*b.y,a.z*b.z};}
struct Matrix {
    F r[3]{{{1,0,0},0},{{0,1,0},0},{{0,0,1},0}};
    V rotate(V a) const{return {dotPose(r[0].v,a),dotPose(r[1].v,a),dotPose(r[2].v,a)};}
    V point(V a) const{return rotate(a)+V{r[0].w,r[1].w,r[2].w};}
    Matrix operator*(const Matrix& b) const {
        Matrix m;
        for(unsigned i=0;i<3;i++){
            V v=r[i].v;
            m.r[i].v=b.r[0].v*v.x+b.r[1].v*v.y+b.r[2].v*v.z;
            m.r[i].w=r[i].w+v.x*b.r[0].w+v.y*b.r[1].w+v.z*b.r[2].w;
        }
        return m;
    }
};
static_assert(sizeof(Matrix)==48);
inline Matrix about(V pivot,V e,V translation){
    e=e*rad;
    float x=sinf(e.x),X=cosf(e.x),y=sinf(e.y),Y=cosf(e.y),z=sinf(e.z),Z=cosf(e.z);
    Matrix m;
    m.r[0].v={Z*Y,Z*y*x-z*X,Z*y*X+z*x};
    m.r[1].v={z*Y,z*y*x+Z*X,z*y*X-Z*x};
    m.r[2].v={-y,Y*x,Y*X};
    V d=pivot-m.rotate(pivot)+translation;
    m.r[0].w=d.x; m.r[1].w=d.y; m.r[2].w=d.z;
    return m;
}
struct Knot {float frame;V rotation,shift;};
struct Bone {
    string name,channel;
    int parent;
    V pivot,tip,lo,hi,gain;
    float travel;
    vector<Knot> keys;
    Matrix value(float t) const{
        if(keys.empty())return {};
        auto b=lower_bound(keys.begin(),keys.end(),t,[](const Knot& a,float v){return a.frame<v;});
        if(b==keys.end())--b;
        auto a=b==keys.begin()?b:b-1;
        float u=a==b?0.f:clamp((t-a->frame)/(b->frame-a->frame),0.f,1.f);
        V angles=product(gain,a->rotation*(1-u)+b->rotation*u);
        angles={clamp(angles.x,lo.x,hi.x),clamp(angles.y,lo.y,hi.y),clamp(angles.z,lo.z,hi.z)};
        return about(pivot,angles,(a->shift*(1-u)+b->shift*u)*travel);
    }
};
struct Skeleton {
    int frames=0;
    float fps=0;
    vector<Bone> bones;
    vector<Matrix> transforms;
    void read(const string& file,const string& motionFile){
        ifstream s(file),c(motionFile);
        ensure(s.good(),"cannot open "+file);ensure(c.good(),"cannot open "+motionFile);
        ensure(get<string>(s)=="SRIG2","invalid rig header");
        int count=between(s,1,256);
        bones.resize(count);transforms.resize(count);
        set<string> names;
        map<string,vector<int>> channels;
        for(int i=0;i<count;i++){
            auto& b=bones[i];
            b.name=get<string>(s); b.parent=between(s,-1,i-1);b.channel=get<string>(s);
            ensure(names.insert(b.name).second,"duplicate bone "+b.name);
            b.pivot=vec(s);b.tip=vec(s);b.lo=vec(s,100000);b.hi=vec(s,100000);
            ensure(b.lo.x<=b.hi.x&&b.lo.y<=b.hi.y&&b.lo.z<=b.hi.z,"reversed joint limits");
            b.gain=vec(s,100);b.travel=scalar(s,10000);
            if(b.channel!="-")channels[b.channel].push_back(i);
        }
        finish(s);
        ensure(get<string>(c)=="SCLIP2","invalid motion header");
        frames=between(c,1,500000);fps=scalar(c,240);ensure(fps>0,"invalid rate");
        int tracks=between(c,1,256);
        size_t knots=0;
        set<string> seen;
        for(int i=0;i<tracks;i++){
            string key=get<string>(c);int n=between(c,1,frames);
            ensure(seen.insert(key).second,"duplicate channel "+key);
            ensure(channels.count(key),"no mapping for "+key);
            knots+=size_t(n)*channels.at(key).size();ensure(knots<=8000000,"too many keys");
            vector<Knot> v;
            for(int j=0;j<n;j++){
                int f=between(c,0,frames-1);
                ensure(!j||f>v.back().frame,"keys must be strictly increasing");
                v.push_back({float(f),vec(c,100000),vec(c)});
            }
            for(int id:channels.at(key))bones[id].keys=v;
        }
        finish(c);
    }
    const vector<Matrix>& evaluate(float t){
        for(size_t i=0;i<bones.size();i++){
            const auto& b=bones[i];
            Matrix local=b.value(t);
            transforms[i]=b.parent<0?local:transforms[b.parent]*local;
        }
        return transforms;
    }
};
struct Spec {
    string rig,clip,ids,weights,guide,gids,gweights,decoder;
    void read(istream &ss){
        ensure(bool(ss>>rig>>clip>>ids>>weights>>guide>>gids>>gweights>>decoder),"bad rig declaration");
        string extra;ensure(!(ss>>extra),"unexpected rig option");
        ss.clear();
    }
};
// Choose the shortest lossless representation for any four-channel 8-bit stream.
inline void pack(const char* source,const char* dest){
    auto raw=soma_atg::readFile(source,3500000*4);
    ensure(raw.size()%4==0,"packed field needs 4 bytes per row");
    size_t n=raw.size()/4,tiles=(n+63)/64;
    vector<atg::U> rows(tiles*64);
    for(size_t i=0;i<n;i++){uint32_t x;memcpy(&x,&raw[4*i],4);rows[i]=x;}
    atg::Stats a,b;
    auto first=atg::encode(rows,8,8*tiles,a,false);
    auto second=atg::encode(rows,8,8*tiles,b,true);
    const auto& best=first.size()<second.size()?first:second;
    ensure(atg::decode(best,8,8*tiles)==rows,"ATG1 round trip failed");
    bool packed=best.size()<raw.size();
    const auto& out=packed?best:raw;
    ensure(!fs::exists(dest),"destination already exists");
    ofstream file(dest,ios::binary);
    ensure(bool(file.write(reinterpret_cast<const char*>(out.data()),out.size()).flush()),"write field");
    cout<<"{\"format\":\""<<(packed?"atg":"rgba")<<"\",\"rows\":"<<n<<",\"original\":"<<raw.size()<<",\"bytes\":"<<out.size()<<",\"verified\":true}\n";
}
}
