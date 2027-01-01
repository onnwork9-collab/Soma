#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <vector>

// ATG1, little-endian 8x8 visibility tile codec. GCC or Clang with uint128.
namespace atg {
using U = __uint128_t;
using M = uint64_t;
using Bytes = std::vector<uint8_t>;
using Tile = std::array<U,64>;
struct Stats {
    size_t zero=0,constant=0,raw=0,predict=0,dense=0,sparse=0;
    size_t rank_sum=0, factored_rank_sum=0, geometric_updates=0;
    double initial_wire=0, selected_wire=0;
};
inline void require(bool ok){if(!ok) throw std::runtime_error("Invalid ATG1 stream or dimensions");}
inline uint32_t hash(const Bytes& b){
    uint32_t h=2166136261U;
    for(size_t i=16;i<b.size();++i)h=(h^b[i])*16777619U;
    return h;
}
inline void put(Bytes& b, U value, int n){
    for(int j=0;j<n;++j){b.push_back(uint8_t(value));value>>=8;}
}
inline void sparse(Bytes& b, U value, int n){
    size_t start=b.size();
    b.push_back(0);if(n>8)b.push_back(0);
    for(int j=0;j<n;++j,value>>=8)if(uint8_t(value)){
        b[start+j/8]|=uint8_t(1u<<(j%8));
        b.push_back(uint8_t(value));
    }
}
inline int nz(U v){int count=0;while(v){count+=uint8_t(v)!=0;v>>=8;}return count;}
struct Reader{
    const Bytes& b;
    size_t pos=0;
    U get(int n){
        require(b.size()-pos>=size_t(n));
        U v=0;for(int j=0;j<n;++j)v|=U(b[pos++])<<(8*j);
        return v;
    }
    U compact(int n){
        unsigned bits=get((n+7)/8);require((bits>>n)==0);
        U v=0;
        while(bits){
            int j=__builtin_ctz(bits);bits&=bits-1;
            U x=get(1);require(x!=0);v|=x<<(j*8);
        }
        return v;
    }
};
// A binary factor index connects all pixel centres with a set bit.
// Its weight is half the hull perimeter in pixels times log2(2).
inline double wire(M a){
    if(!(a&(a-1)))return 0;
    struct Point{int x,y;};
    Point p[16],h[34];int n=0,k=0;
    for(int y=0;y<8;y++,a>>=8){
        unsigned r=a&255;if(!r)continue;
        int x=__builtin_ctz(r),z=31-__builtin_clz(r);
        p[n++]={x,y};if(x!=z)p[n++]={z,y};
    }
    auto cross=[](Point a,Point b,Point c){return (b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);};
    for(int i=0;i<n;++i){
        while(k>=2&&cross(h[k-2],h[k-1],p[i])<=0)--k;
        h[k++]=p[i];
    }
    for(int i=n-2,t=k+1;i>=0;--i){
        while(k>=t&&cross(h[k-2],h[k-1],p[i])<=0)--k;
        h[k++]=p[i];
    }
    double v=0;
    for(int i=1;i<k;++i){
        int x=h[i].x-h[i-1].x,y=h[i].y-h[i-1].y;
        v+=std::sqrt(double(x*x+y*y));
    }
    return v*.5;
}
struct Factor {
    U angle[64]{};
    M support[64]{};
    int rank=0;
    explicit Factor(const Tile& t){
        int pivots[120]{};
        for(int p=0;p<64;++p){
            U v=t[p];
            while(v){
                int bit=M(v)?__builtin_ctzll(M(v)):64+__builtin_ctzll(M(v>>64));
                if(!pivots[bit]){
                    angle[rank]=v;
                    pivots[bit]=++rank;
                }
                int j=pivots[bit]-1;
                support[j]|=M(1)<<p;
                v^=angle[j];
            }
        }
    }
    // C_i <- C_i + C_j, B_j <- B_j + B_i over GF(2). This preserves C B.
    // Accept only strict geometric improvements that never increase sparse bytes.
    size_t optimize(double& initial,double& final){
        double cost[64];size_t updates=0;
        for(int i=0;i<rank;++i)initial+=(cost[i]=wire(support[i]));
        for(int i=0;i<rank;++i){
            for(int j=0;j<rank;++j){
                if(i==j||!(support[i]&support[j])||!cost[i])continue;
                M combined=support[i]^support[j];
                if(nz(combined)+nz(angle[i]^angle[j])>nz(support[i])+nz(angle[j]))continue;
                double next=wire(combined);
                if(next+1e-8<cost[i]){
                    support[i]=combined;angle[j]^=angle[i];
                    cost[i]=next;++updates;
                }
            }
        }
        for(int i=0;i<rank;++i)final+=cost[i];
        return updates;
    }
    Bytes emit(bool compact)const{
        Bytes b{uint8_t((compact?67:2)+rank)};
        for(int i=0;i<rank;++i){
            if(compact){sparse(b,angle[i],15);sparse(b,support[i],8);}
            else{put(b,angle[i],15);put(b,support[i],8);}
        }
        return b;
    }
};
inline Bytes tileEncode(const Tile& t,Stats& stats,bool optimizeBasis){
    if(std::all_of(t.begin(),t.end(),[&](U x){return x==t[0];})){
        if(!t[0]){++stats.zero;return Bytes{0};}
        ++stats.constant;++stats.rank_sum;Bytes b{1};put(b,t[0],15);return b;
    }
    Factor f(t);
    double before=0,after=0;
    size_t updates=optimizeBasis?f.optimize(before,after):0;
    stats.rank_sum+=f.rank;
    auto b=f.emit(true);
    if(1+23*f.rank<int(b.size()))b=f.emit(false);
    Bytes pred{67};U prev=0;
    for(auto x:t){sparse(pred,x^prev,15);prev=x;}
    if(pred.size()<b.size())b.swap(pred);
    if(b.size()>961){
        b=Bytes{2};for(auto x:t)put(b,x,15);++stats.raw;
    }else if(b[0]==67)++stats.predict;
    else{
        ++(b[0]>=68?stats.sparse:stats.dense);
        stats.factored_rank_sum+=f.rank;stats.geometric_updates+=updates;
        stats.initial_wire+=before;stats.selected_wire+=after;
    }
    return b;
}
inline Bytes encode(const std::vector<U>& v,int w,int h,Stats& stats,bool optimizeBasis=true){
    require(w>0&&h>0&&w%8==0&&h%8==0&&uint64_t(w)*h==v.size()&&v.size()<=33554432);
    stats={};
    Bytes b{'A','T','G','1'};put(b,w,4);put(b,h,4);put(b,0,4);
    for(int y=0;y<h;y+=8)for(int x=0;x<w;x+=8){
        Tile t;
        for(int i=0;i<64;i++){
            t[i]=v[(y+i/8)*w+x+i%8];
            require(!(t[i]>>120));
        }
        auto data=tileEncode(t,stats,optimizeBasis);b.insert(b.end(),data.begin(),data.end());
    }
    auto sum=hash(b);
    for(int i=0;i<4;i++)b[12+i]=uint8_t(sum>>(8*i));
    return b;
}
inline std::vector<U> decode(const Bytes& b,int w,int h){
    Reader r{b};require(r.get(4)==0x31475441);
    require(w>0&&h>0&&w%8==0&&h%8==0&&uint64_t(w)*h<=33554432);
    require(r.get(4)==unsigned(w)&&r.get(4)==unsigned(h)&&r.get(4)==hash(b));
    require((b.size()-16)>=size_t(w*h/64));
    std::vector<U> out(size_t(w)*h);
    for(int y=0;y<h;y+=8)for(int x=0;x<w;x+=8){
        Tile t{};
        int code=r.get(1);require(code<=131);
        if(code==1)t.fill(r.get(15));
        else if(code==2)for(auto& v:t)v=r.get(15);
        else if(code==67){
            U prev=0;
            for(auto& v:t){prev^=r.compact(15);v=prev;}
        }else if(code){
            const bool small=code>=68;
            int rank=code-(small?67:2);
            for(int i=0;i<rank;++i){
                U value=small?r.compact(15):r.get(15);
                M mask=small?r.compact(8):r.get(8);
                require(mask&&value);
                while(mask){t[__builtin_ctzll(mask)]^=value;mask&=mask-1;}
            }
        }
        for(int i=0;i<64;++i)out[(y+i/8)*w+x+i%8]=t[i];
    }
    require(r.pos==b.size());return out;
}
}

