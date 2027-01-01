#pragma once
// Included by transport.cpp after its checked number() helper.
#include "../Codec/mask_cache.h"

namespace soma_mask {
inline int command(int argc, char** argv){
    if(argc < 3 || argc > 515)
        throw std::runtime_error("Use --mask-cache FILE|- [TILE:BIT ...] with at most 512 requests");
    constexpr size_t maxBytes=3500000u * 4;
    std::vector<uint8_t> raw;
    if(std::string(argv[2])=="-"){
        if(_setmode(_fileno(stdin),_O_BINARY)==-1) throw std::runtime_error("Cannot read binary input");
        char block[16384];
        do {
            std::cin.read(block,sizeof(block));
            auto n=std::cin.gcount();
            if(raw.size()+size_t(n)>maxBytes) throw std::runtime_error("Mask input too large");
            raw.insert(raw.end(),block,block+n);
        } while(std::cin);
        if(!std::cin.eof() || std::cin.bad()) throw std::runtime_error("Cannot read mask input");
    }else raw=soma_atg::readFile(argv[2],maxBytes);
    if(raw.empty() || raw.size()%256) throw std::runtime_error("Expected complete 256-byte mask tiles");
    const size_t tiles=raw.size()/256;
    std::vector<std::pair<size_t,unsigned>> requests;
    for(int i=3;i<argc;i++){
        std::string arg=argv[i];
        auto sep=arg.find(':');
        if(sep==std::string::npos) throw std::runtime_error("Use TILE:BIT");
        int tile=number(arg.substr(0,sep),0,int(tiles)-1);
        int bit=number(arg.substr(sep+1),0,31);
        requests.emplace_back(tile,bit);
    }
    std::vector<uint32_t> rows(raw.size()/4);
    std::memcpy(rows.data(),raw.data(),raw.size()); // Windows x64, little endian.
    const Cache index(rows);
    std::ostringstream response;
    response<<"{\"tiles\":"<<tiles<<",\"mode\":\""<<index.mode()<<"\",\"index_bytes\":"<<index.bytes()
            <<",\"plane_bytes\":"<<index.plane_bytes()<<",\"factor_bytes\":"<<index.factor_bytes()
            <<",\"dictionary_bytes\":";
    if(index.dictionary_bytes()==SIZE_MAX) response<<"null";
    else response<<index.dictionary_bytes();
    response<<",\"masks_hex\":[";
    bool comma=false;
    for(auto [tile,bit]:requests){
        uint64_t mask=index.query(tile,bit),check=0;
        for(unsigned k=0;k<64;k++) check|=uint64_t((rows[tile*64+k]>>bit)&1u)<<k;
        if(mask!=check) throw std::runtime_error("Mask cache validation failed");
        if(comma)response<<',';
        response<<'"'<<std::hex<<std::setw(16)<<std::setfill('0')<<mask<<'"';
        comma=true;
    }
    response<<"]}\n";
    std::cout<<response.str();
    if(!std::cout)throw std::runtime_error("Cannot write mask results");
    return 0;
}
}
