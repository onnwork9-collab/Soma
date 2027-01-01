#pragma once
// Static and posed triangle queries. Include after the player D3D helpers.
#include "refit.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace soma_ray {
struct Scene {
private:
    static constexpr UINT maxTriangles=1000000, maxTrees=16, bins=12;
    using Vec=std::array<float,3>;
    using Vertex=std::array<float,12>;
    using Corners=std::array<Vec,3>;
    using NormalRow=std::array<float,4>;
    // t101. Three RGB triples, the original triangle number and three UV pairs.
    // The first normal's spare w component stores a 1-based record index.
    // Both the index and source triangle number fit exactly in a float.
    using Surface=std::array<std::array<float,4>,4>;

    // Each row is 16 bytes. Integer fields retain their bits in the float4 views.
    struct Node { Vec lo; UINT first; Vec hi; UINT escape; };
    struct Triangle { Vec p; float material; Vec u; float red; Vec v; float green; Vec normal; float blue; };
    // t98.w is the first t99 row, or 0xffffffff for a flat tree. For a hit on
    // absolute triangle i, read rows w + 3 * (i - first) + {0,1,2} in vertex order.
    struct Tree { UINT root,end,first,normalBase; };
    static_assert(sizeof(NormalRow)==16 && sizeof(Surface)==64,"Soma attribute packing mismatch");
    static_assert(sizeof(Vertex)==48 && sizeof(Node)==32 && sizeof(Triangle)==64 && sizeof(Tree)==16,
                  "Soma mesh or ray buffer packing mismatch");

    struct Box {
        static constexpr float large=std::numeric_limits<float>::max();
        Vec lo{large,large,large},hi{-large,-large,-large};
        void add(const Vec& p){
            for(int k=0;k<3;++k){lo[k]=std::min(lo[k],p[k]);hi[k]=std::max(hi[k],p[k]);}
        }
        void merge(const Box& b){
            for(int k=0;k<3;++k){lo[k]=std::min(lo[k],b.lo[k]);hi[k]=std::max(hi[k],b.hi[k]);}
        }
        double halfArea() const {
            double x=double(hi[0])-lo[0],y=double(hi[1])-lo[1],z=double(hi[2])-lo[2];
            return x*y+x*z+y*z;
        }
    };
    struct Primitive { Box bounds; Vec center; UINT index; UINT cluster=0; };
    struct Bucket {
        Box bounds;
        UINT count=0;
        void add(const Box& b,UINT n=1){bounds.merge(b);count+=n;}
        double cost() const {return count?bounds.halfArea()*count:0;}
    };
    struct Split {
        int axis=-1;
        UINT boundary=0;
        double cost=std::numeric_limits<double>::infinity();
    };

    std::vector<Node> nodes;
    std::vector<Triangle> triangles;
    std::vector<NormalRow> normalRows;
    std::vector<Surface> surfaces;
    std::array<Tree,maxTrees> trees{};
    UINT treeCount=0,uploaded=0;
    ComPtr<ID3D11ShaderResourceView> views[5];
    ID3D11Device* viewDevice=nullptr; // The views retain their device.

    static UINT bin(float x,float lo,double scale){
        return std::min(bins-1,UINT((double(x)-lo)*scale));
    }

    // Binned surface area heuristic. Prefix and suffix costs keep the scan linear.
    static Split choose(const Primitive* p,UINT n,const Box& centers){
        Split best;
        for(int axis=0;axis<3;++axis){
            float lo=centers.lo[axis],hi=centers.hi[axis];
            if(hi<=lo)continue;
            double scale=bins/(double(hi)-lo);
            Bucket bucket[bins]{};
            for(UINT i=0;i<n;++i)
                bucket[bin(p[i].center[axis],lo,scale)].add(p[i].bounds);
            Bucket prefix,suffix;
            double left[bins]{};
            for(UINT j=0;j<bins-1;++j){
                prefix.add(bucket[j].bounds,bucket[j].count);
                left[j]=prefix.cost();
            }
            for(UINT j=bins-1;j>0;--j){
                suffix.add(bucket[j].bounds,bucket[j].count);
                double cost=left[j-1]+suffix.cost();
                if(suffix.count && suffix.count<n && cost<best.cost)
                    best={axis,j,cost};
            }
        }
        return best;
    }

    void build(Primitive* p,UINT n,const Triangle* source,UINT depth,const Corners* corners,
               const Surface* attributes){
        Box bounds,centers;
        for(UINT i=0;i<n;++i){bounds.merge(p[i].bounds);centers.add(p[i].center);}
        UINT node=UINT(nodes.size());
        nodes.push_back({bounds.lo,0xffffffffu,bounds.hi,0});
        // A joint-local bind pose can put every limb at the same origin.
        // Keep triangles with the same dominant bone together before spatial
        // splitting. Otherwise a raised hand can stretch most leaves across
        // the body. Clustering never changes the weights used for skinning.
        if(n>4 && depth<8){
            UINT lo=p[0].cluster,hi=lo;
            for(UINT i=1;i<n;++i){lo=min(lo,p[i].cluster);hi=max(hi,p[i].cluster);}
            if(lo!=hi){
                UINT middle=lo+(hi-lo)/2;
                UINT mid=UINT(partition(p,p+n,[&](const Primitive& t){return t.cluster<=middle;})-p);
                build(p,mid,source,depth+1,corners,attributes);
                build(p+mid,n-mid,source,depth+1,corners,attributes);
                nodes[node].escape=UINT(nodes.size());
                return;
            }
        }
        Split split;
        // Stop pathological unbalanced cuts. Halving limits the remaining depth.
        if(n>4 && depth<32)split=choose(p,n,centers);
        if(n<=4 || (n<=8 && split.cost>=bounds.halfArea()*(n-1))){
            nodes[node].first=(n<<24)|UINT(triangles.size());
            for(UINT i=0;i<n;++i){
                UINT id=p[i].index;
                triangles.push_back(source[id]);
                if(corners){
                    size_t first=normalRows.size();
                    for(const Vec& v:corners[id])normalRows.push_back({v[0],v[1],v[2],0.f});
                    if(attributes){
                        surfaces.push_back(attributes[id]);
                        normalRows[first][3]=float(surfaces.size());
                    }
                }
            }
        }else{
            UINT mid=0;
            if(split.axis>=0){
                int k=split.axis;
                float lo=centers.lo[k];
                double scale=bins/(double(centers.hi[k])-lo);
                for(UINT i=0;i<n;++i)
                    if(bin(p[i].center[k],lo,scale)<split.boundary){
                        if(i!=mid)std::swap(p[i],p[mid]);
                        ++mid;
                    }
            }
            if(!mid || mid==n)mid=n/2; // Includes coincident centers.
            build(p,mid,source,depth+1,corners,attributes);
            build(p+mid,n-mid,source,depth+1,corners,attributes);
        }
        // The next node in preorder is either the sibling or an ancestor's exit.
        nodes[node].escape=UINT(nodes.size());
    }

    static void prepare(const Vertex& a,const Vertex& b,const Vertex& c,
                        Triangle& tri,Primitive& prim,const std::string& error){
        tri.material=a[11];
        for(int k=0;k<3;++k){
            double u=double(b[k])-a[k],v=double(c[k])-a[k];
            if(std::abs(u)>Box::large || std::abs(v)>Box::large)
                throw std::runtime_error(error+" edge exceeds float range");
            tri.p[k]=a[k];tri.u[k]=float(u);tri.v[k]=float(v);
            float lo=std::min({a[k],b[k],c[k]}),hi=std::max({a[k],b[k],c[k]});
            prim.center[k]=float((double(lo)+hi)*0.5);
            // Give zero-thickness faces a slab and cover edge reconstruction rounding.
            double pad=4.0*std::numeric_limits<float>::epsilon()*
                       std::max({1.0f,std::abs(lo),std::abs(hi)});
            prim.bounds.lo[k]=float(std::max(-double(Box::large),lo-pad));
            prim.bounds.hi[k]=float(std::min( double(Box::large),hi+pad));
        }
        auto mean=[&](int k){return float((double(a[k])+b[k]+c[k])/3.0);};
        tri.red=mean(8);tri.green=mean(9);tri.blue=mean(10);
        // Compute in double, from the exact edges that the GPU will use.
        double normal[3],length2=0;
        for(int k=0;k<3;++k){
            int i=(k+1)%3,j=(k+2)%3;
            normal[k]=double(tri.u[i])*tri.v[j]-double(tri.u[j])*tri.v[i];
            length2+=normal[k]*normal[k];
        }
        double scale=length2>0?1.0/std::sqrt(length2):0.0;
        for(int k=0;k<3;++k)tri.normal[k]=float(normal[k]*scale);
    }

public:
    void append(const std::string& meshFile,UINT firstTriangle,UINT count,bool smooth=false,
                bool attributes=false, Refit* moving=nullptr,const string& name="",
                const vector<unsigned char>* bones=nullptr){
        smooth=smooth||attributes;
        const std::string error="raymesh "+meshFile+":";
        require(treeCount<maxTrees,error+" maximum of 16 trees");
        std::ifstream f(meshFile,std::ios::binary|std::ios::ate);
        auto bytes=f.tellg();
        f.seekg(0);
        UINT nv=0,ni=0;
        require(bool(f.read((char*)&nv,4).read((char*)&ni,4)) &&
                nv && nv<=3500000 && ni && ni<=12000000 && ni%3==0,error+" invalid mesh header");
        require(bytes==std::streamoff(8+sizeof(Vertex)*nv+sizeof(UINT)*ni),error+" incorrect mesh size");
        UINT total=ni/3;
        require(firstTriangle<total,error+" empty or out-of-range selection");
        if(!count)count=total-firstTriangle;
        require(count<=total-firstTriangle,error+" triangle range exceeds mesh");
        require(count<=maxTriangles-triangles.size(),error+" maximum of 1000000 selected triangles");

        std::vector<Primitive> primitives(count);
        std::vector<Triangle> source(count);
        std::vector<Corners> corners(smooth?count:0);
        std::vector<Surface> details(attributes?count:0);
        std::vector<UINT> index(3*count);
        {
            std::vector<Vertex> vertex(nv);
            require(bool(f.read((char*)vertex.data(),sizeof(Vertex)*nv)),error+" truncated vertices");
            f.seekg(std::streamoff(3*sizeof(UINT)*firstTriangle),std::ios::cur);
            require(bool(f.read((char*)index.data(),index.size()*sizeof(UINT))),error+" truncated indices");
            for(const auto& v:vertex)for(float x:v)
                if(!std::isfinite(x))throw std::runtime_error(error+" non-finite vertex data");
            for(UINT i:index)if(i>=nv)throw std::runtime_error(error+" invalid selected vertex index");
            if(bones)require(bones->size()==nv,error+" invalid rayrig joint map");
            for(UINT i=0;i<count;++i){
                primitives[i].index=i;
                if(bones){
                    UINT a=(*bones)[index[i*3]],b=(*bones)[index[i*3+1]],c=(*bones)[index[i*3+2]];
                    primitives[i].cluster=b==c?b:a;
                }
                prepare(vertex[index[3*i]],vertex[index[3*i+1]],vertex[index[3*i+2]],
                        source[i],primitives[i],error);
                if(smooth)for(UINT j=0;j<3;++j){
                    const auto& v=vertex[index[3*i+j]];
                    corners[i][j]={v[3],v[4],v[5]};
                }
                if(attributes){
                    const auto& a=vertex[index[3*i]];
                    const auto& b=vertex[index[3*i+1]];
                    const auto& c=vertex[index[3*i+2]];
                    auto& rows=details[i];
                    rows[0]={a[8],a[9],a[10],float(firstTriangle+i)};
                    rows[1]={b[8],b[9],b[10],a[6]};
                    rows[2]={c[8],c[9],c[10],a[7]};
                    rows[3]={b[6],b[7],c[6],c[7]};
                }
            }
        }
        UINT root=UINT(nodes.size()),first=UINT(triangles.size());
        // Reserve the worst case before any mutation. A binary tree has at most 2n-1 nodes.
        nodes.reserve(root+2*count-1);
        triangles.reserve(first+count);
        UINT normalBase=smooth?UINT(normalRows.size()):0xffffffffu;
        if(smooth)normalRows.reserve(normalBase+3*count);
        if(attributes)surfaces.reserve(surfaces.size()+count);
        build(primitives.data(),count,source.data(),0,smooth?corners.data():nullptr,
              attributes?details.data():nullptr);
        trees[treeCount++]={root,UINT(nodes.size()),first,normalBase};
        if(moving)moving->add(name,nodes,root,first,normalBase,primitives,index);
    }

    void bind(ID3D11Device* d,ID3D11DeviceContext* c,Refit& updates){
        if(!treeCount)return;
        if(uploaded!=treeCount || d!=viewDevice){
            ComPtr<ID3D11ShaderResourceView> next[5];
            updates.upload(d,0,UINT(nodes.size()*2),nodes.data(),next[0]);
            updates.upload(d,1,UINT(triangles.size()*4),triangles.data(),next[1]);
            soma_atg::makeBuffer(d,maxTrees,16,trees.data(),next[2].GetAddressOf());
            if(!normalRows.empty())
                updates.upload(d,2,UINT(normalRows.size()),normalRows.data(),next[3]);
            if(!surfaces.empty())
                soma_atg::makeBuffer(d,UINT(surfaces.size()*4),16,surfaces.data(),next[4].GetAddressOf());
            for(int i=0;i<5;++i)views[i].Swap(next[i]);
            uploaded=treeCount;viewDevice=d;
        }
        ID3D11ShaderResourceView* active[]={views[0].Get(),views[1].Get(),views[2].Get(),views[3].Get()};
        c->PSSetShaderResources(96,4,active);
        // Slot 100 belongs to the crease data for the current draw.
        c->PSSetShaderResources(101,1,views[4].GetAddressOf());
    }
};
} // namespace soma_ray
