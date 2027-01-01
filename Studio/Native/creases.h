#pragma once
// Native crease attributes for indexed Soma triangles. Include after the D3D helpers.
#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace soma_crease {
struct Mesh {
    UINT triangles=0, creaseEdges=0;

private:
    using Vec=std::array<double,3>;
    using Row=std::array<float,4>;
    using Vertex=std::array<float,12>;
    struct Point {std::array<float,3> p,n;};
    struct Edge {UINT a,b,slot;};
    static_assert(sizeof(Vertex)==48 && sizeof(Row)==16,"Soma crease packing mismatch");
    ComPtr<ID3D11ShaderResourceView> view;

    static Vec vec(const std::array<float,3>& a){return {a[0],a[1],a[2]};}
    static Vec sub(Vec a,Vec b){return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};}
    static Vec scale(Vec a,double s){return {a[0]*s,a[1]*s,a[2]*s};}
    static double dot(Vec a,Vec b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
    static Vec cross(Vec a,Vec b){
        return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};
    }
    static Vec unit(Vec a){
        double r=dot(a,a);
        return r>0 ? scale(a,1./std::sqrt(r)) : Vec{};
    }
    static Row row(Vec a,double w){return {float(a[0]),float(a[1]),float(a[2]),float(w)};}

    // Use nearby representatives to connect copied vertices at UV and normal seams.
    // A cell spans four tolerances. At most eight cells intersect the search box.
    static std::vector<UINT> weld(const std::vector<Point>& points,Vec lo,Vec hi){
        const UINT none=~0u;
        std::vector<UINT> id(points.size());
        Vec extent=sub(hi,lo);
        double eps=std::max({extent[0],extent[1],extent[2]})*1.e-7;
        if(eps==0)return id;
        UINT size=1;
        while(size<points.size())size*=2;
        std::vector<UINT> head(size,none),next(points.size());
        auto bucket=[size](int x,int y,int z){
            return ((UINT(x)*73856093u)^(UINT(y)*19349663u)^(UINT(z)*83492791u))&(size-1);
        };
        for(UINT i=0;i<points.size();++i){
            const auto p=vec(points[i].p);
            int a[3],b[3],cell[3];
            for(UINT k=0;k<3;++k){
                double t=(p[k]-lo[k])/(4.*eps);
                a[k]=int(std::floor(t-.25));b[k]=int(std::floor(t+.25));cell[k]=int(t);
            }
            UINT first=i;
            for(int x=a[0];x<=b[0];++x)for(int y=a[1];y<=b[1];++y)for(int z=a[2];z<=b[2];++z){
                for(UINT j=head[bucket(x,y,z)];j!=none;j=next[j]){
                    auto d=sub(p,vec(points[j].p));
                    if(std::abs(d[0])<=eps && std::abs(d[1])<=eps && std::abs(d[2])<=eps)
                        first=std::min(first,j);
                }
            }
            id[i]=first;
            if(first==i){
                auto& start=head[bucket(cell[0],cell[1],cell[2])];
                next[i]=start;start=i;
            }
        }
        return id;
    }

    // Row 2*(3*face+j) contains the inward distance plane from corner j to j+1.
    // The next row contains the adjacent outward normal and signed half-angle sine.
    static UINT analyze(const std::vector<Point>& points,const std::vector<UINT>& indices,
                        const std::vector<UINT>& id,const std::vector<UINT>& starts,
                        double threshold,std::vector<Row>& rows,const std::string& error){
        auto point=[&](UINT slot,UINT step)->const Point&{
            return points[indices[slot-slot%3+(slot+step)%3]];
        };
        auto inward=[&](UINT slot){const Row& r=rows[slot*2];return Vec{r[0],r[1],r[2]};};
        auto vote=[&](UINT slot,Vec normal){
            double s=0;
            for(UINT k=0;k<3;++k)s+=dot(normal,unit(vec(point(slot,k).n)));
            return s;
        };
        UINT count=0,begin=0;
        std::vector<Edge> edges;
        for(size_t part=0;part<=starts.size();++part){
            UINT end=part<starts.size()?3*starts[part]:UINT(indices.size());
            edges.clear();edges.reserve(end-begin);
            for(UINT i=begin;i<end;i+=3){
                Vec p=vec(point(i,0).p);
                Vec normal=unit(cross(sub(vec(point(i,1).p),p),sub(vec(point(i,2).p),p)));
                for(UINT j=0;j<3;++j){
                    UINT s=i+j,t=i+(j+1)%3;
                    Vec a=vec(points[indices[s]].p),b=vec(points[indices[t]].p);
                    Vec plane=unit(cross(normal,sub(b,a)));
                    double offset=-dot(plane,a);
                    if(std::abs(offset)>std::numeric_limits<float>::max())
                        throw std::runtime_error(error+" edge plane out of range");
                    rows[2*s]=row(plane,offset);
                    UINT u=id[indices[s]],v=id[indices[t]];
                    if(u!=v)edges.push_back({std::min(u,v),std::max(u,v),s});
                }
            }
            std::sort(edges.begin(),edges.end(),[](const Edge& x,const Edge& y){
                if(x.a!=y.a)return x.a<y.a;
                return x.b!=y.b ? x.b<y.b : x.slot<y.slot;
            });
            for(size_t i=0,j=0;i<edges.size();i=j){
                for(j=i+1;j<edges.size() && edges[j].a==edges[i].a && edges[j].b==edges[i].b;++j){}
                if(j-i!=2)continue; // No valid pair on an open or nonmanifold edge.
                UINT s=edges[i].slot,t=edges[i+1].slot;
                Vec a=inward(s),b=inward(t);
                if(s/3==t/3 || dot(a,a)<.5 || dot(b,b)<.5)continue;
                // Build a consistently wound pair even when the input faces disagree.
                Vec e=unit(sub(vec(point(s,1).p),vec(point(s,0).p)));
                Vec n=unit(cross(e,a)),m=unit(cross(b,e));
                if(vote(s,n)+vote(t,m)<0){n=scale(n,-1);m=scale(m,-1);}
                double turn=.5*(dot(m,a)+dot(n,b));
                double cosine=std::clamp(dot(n,m),-1.,1.);
                if(std::abs(turn)<1.e-7 || cosine>threshold)continue;
                double weight=std::copysign(std::sqrt(.5*(1.-cosine)),-turn);
                rows[2*s+1]=row(m,weight);
                rows[2*t+1]=row(n,weight);
                ++count;
            }
            begin=end;
        }
        return count;
    }

public:
    // Each nonzero start begins a separate submesh. Coincident instances stay separate.
    void load(ID3D11Device* d,const std::string& file,float angleDegrees,
              const std::vector<UINT>& starts={}){
        const std::string error="creases "+file+":";
        require(angleDegrees>=0 && angleDegrees<=180,error+" angle must be in [0,180]");
        std::ifstream f(file,std::ios::binary|std::ios::ate);
        auto bytes=f.tellg();
        f.seekg(0);
        UINT nv=0,ni=0;
        require(bool(f.read((char*)&nv,4).read((char*)&ni,4)) && nv && nv<=3500000 &&
                ni && ni<=3000000 && ni%3==0,error+" invalid header or over 1000000 triangles");
        require(bytes==std::streamoff(8+sizeof(Vertex)*nv+sizeof(UINT)*ni),error+" incorrect mesh size");
        UINT previous=0;
        for(UINT start:starts){
            require(start>previous && start<ni/3,error+" invalid submesh start");
            previous=start;
        }
        UINT count=0;
        std::vector<Row> rows;
        {
            std::vector<Point> points(nv);
            Vec lo{},hi{};
            std::array<Vertex,256> block;
            for(UINT i=0;i<nv;){
                UINT n=std::min(nv-i,UINT(block.size()));
                require(bool(f.read((char*)block.data(),sizeof(Vertex)*n)),error+" truncated vertices");
                for(UINT j=0;j<n;++j,++i){
                    for(float x:block[j])if(!std::isfinite(x))
                        throw std::runtime_error(error+" non-finite vertex data");
                    for(UINT k=0;k<3;++k){
                        double x=points[i].p[k]=block[j][k];
                        points[i].n[k]=block[j][3+k];
                        lo[k]=i?std::min(lo[k],x):x;hi[k]=i?std::max(hi[k],x):x;
                    }
                }
            }
            std::vector<UINT> indices(ni);
            require(bool(f.read((char*)indices.data(),sizeof(UINT)*ni)),error+" truncated indices");
            for(UINT i:indices)if(i>=nv)throw std::runtime_error(error+" vertex index out of range");
            auto id=weld(points,lo,hi);
            rows.resize(ni*2);
            count=analyze(points,indices,id,starts,std::cos(angleDegrees*.017453292519943295),rows,error);
        }
        ComPtr<ID3D11ShaderResourceView> next;
        soma_atg::makeBuffer(d,UINT(rows.size()),sizeof(Row),rows.data(),next.GetAddressOf());
        view.Swap(next);
        triangles=ni/3;creaseEdges=count;
        std::cerr<<"Creases "<<file<<" triangles "<<triangles<<" edges "<<creaseEdges
                 <<" at "<<angleDegrees<<" degrees in pixel slot 100\n";
    }
    void bind(ID3D11DeviceContext* c) const {
        ID3D11ShaderResourceView* active=view.Get();
        c->PSSetShaderResources(100,1,&active);
    }
};
} // namespace soma_crease
