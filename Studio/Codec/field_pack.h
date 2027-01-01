#pragma once
#include "atg.h"

// ATG1 for the four bytes of joint IDs or weights at each vertex.
namespace atg {
namespace field_detail {
inline uint32_t row(const uint8_t* p) {
    return uint32_t(p[0]) | uint32_t(p[1])<<8 | uint32_t(p[2])<<16 | uint32_t(p[3])<<24;
}

inline Tile load(const Bytes& raw,size_t offset) {
    Tile t{};
    const size_t count=std::min<size_t>(64,(raw.size()-offset)/4);
    for(size_t i=0;i<count;++i)t[i]=row(raw.data()+offset+4*i);
    return t;
}

// A support mask has eight bytes. Measure the loss of binary rank when
// three of them are hidden. The result is the dimension of the subspace
// of masks that can be nonzero only in those three bytes.
inline int hiddenDimension(const Factor& f,int a,int b,int c) {
    const M hidden=(M(255)<<(8*a)) | (M(255)<<(8*b)) | (M(255)<<(8*c));
    M pivot[64]{};
    int lost=0;
    for(int i=0;i<f.rank;++i){
        M x=f.support[i]&~hidden;
        while(x){
            M& p=pivot[__builtin_ctzll(x)];
            if(!p){p=x;break;}
            x^=p;
        }
        if(!x)++lost;
    }
    return lost;
}

inline int blockRank(const Tile& t,int start,int shift) {
    unsigned pivot[8]{};
    int rank=0;
    for(int i=start;i<start+8;++i){
        unsigned x=uint8_t(t[i]>>shift);
        while(x){
            unsigned& p=pivot[__builtin_ctz(x)];
            if(!p){p=x;++rank;break;}
            x^=p;
        }
    }
    return rank;
}

// Lower bound for every sparse basis reachable by Factor::optimize.
// One factor touches s support bytes and a RGBA bytes. Its contribution
// to the sum B of ranks of the 32 binary 8x8 blocks is at most s*a.
// For 1<=s<=8 and 1<=a<=4:
//     8*s*a <= 29*(s+a) - 92 + 21*max(0,3-s).
// The triples below cover every pair of support bytes, and each single
// byte at least twice. Since the support columns are independent and
// basis changes preserve their span, the sum of hidden dimensions D
// bounds the sum of max(0,3-s) for the final columns. Each factor also
// needs three presence bytes. One more byte selects the tile mode.
inline int sparseFloor(const Tile& t,const Factor& f) {
    static constexpr int triples[][3]={
        {1,2,3},{1,4,5},{1,6,7},{2,4,6},{2,5,7},{3,4,7},{3,5,6},
        {0,1,2},{0,3,4},{0,5,6},{0,7,1}
    };
    int B=0,D=0;
    for(int i=0;i<64;i+=8)
        for(int shift=0;shift<32;shift+=8)B+=blockRank(t,i,shift);
    for(auto& q:triples)D+=hiddenDimension(f,q[0],q[1],q[2]);
    return 1+3*f.rank+std::max(2*f.rank,(8*B+92*f.rank-21*D+28)/29);
}

// Only try the rank proof for fields that start with high-rank tiles.
// Abandoning the proof always falls through to the real encoder.
inline bool cannotShrink(const Bytes& raw) {
    size_t floor=16;
    for(size_t off=0;off<raw.size();off+=256){
        const auto t=load(raw,off);
        const Factor f(t);
        if(f.rank<30){
            if(!off)return false;
            // Includes the zero and constant modes. Prediction costs
            // at least 129 bytes even when every XOR difference is zero.
            floor+=std::min(129,1+5*f.rank);
        }else{
            int prediction=129;
            U last=0;
            for(U x:t){prediction+=nz(x^last);last=x;}
            floor+=std::min({prediction,1+23*f.rank,sparseFloor(t,f),961});
        }
        if(floor>=raw.size())return true;
        if(off<4096 && floor<off+256)return false;
    }
    return false;
}
} // namespace field_detail

// A nonempty result is a verified ATG1 stream. An empty result tells
// the caller to use the original bytes, including on an exact size tie.
inline Bytes packField(const Bytes& raw) {
    require(!raw.empty() && raw.size()%4==0 && raw.size()<=3500000u*4);
    const size_t tiles=(raw.size()+255)/256;
    if(16+tiles>=raw.size() || field_detail::cannotShrink(raw))return {};
    const int height=int(tiles*8);
    Bytes out{'A','T','G','1'};
    put(out,8,4);put(out,height,4);put(out,0,4);
    Stats stats;
    Bytes data;
    for(size_t i=0;i<tiles;++i){
        const size_t off=i*256;
        // optimize() never increases the sparse byte count. Dense size
        // depends only on rank, and the predictor and raw modes do not
        // depend on the basis. Legacy pack chose optimized data on ties.
        if(!i || raw.size()-off<256 || std::memcmp(raw.data()+off,raw.data()+off-256,256))
            data=tileEncode(field_detail::load(raw,off),stats,true);
        // Every remaining tile needs at least a one-byte mode code.
        if(out.size()+data.size()+tiles-i-1>=raw.size())return {};
        out.insert(out.end(),data.begin(),data.end());
    }
    const auto sum=hash(out);
    for(int i=0;i<4;++i)out[12+i]=uint8_t(sum>>(8*i));
    const auto decoded=decode(out,8,height);
    for(size_t i=0;i<decoded.size();++i)
        require(decoded[i]==(i<raw.size()/4 ? field_detail::row(raw.data()+4*i) : 0));
    return out;
}
} // namespace atg
