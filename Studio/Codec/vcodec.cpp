#include "atg.h"
#include <chrono>
#include <fstream>
#include <iostream>
#include <iomanip>
#include <string>
using namespace atg;
using namespace std;
using Clock=chrono::steady_clock;
Bytes readFile(const char* name,size_t limit){
    ifstream f(name,ios::binary|ios::ate);auto n=f.tellg();
    if(n<=0||size_t(n)>limit)throw runtime_error(string("Missing file or invalid size: ")+name);
    Bytes b(size_t(n),0);f.seekg(0);
    if(!f.read((char*)b.data(),n))throw runtime_error(name);
    return b;
}
void save(const char* name,const Bytes& b){
    ofstream f(name,ios::binary);
    if(!f.write((const char*)b.data(),b.size())||!f.flush())throw runtime_error(name);
}
Bytes restore(const Bytes& b,size_t count){
    auto rows=decode(b,8,8*((count+63)/64));Bytes rgba(count*4);
    for(size_t i=0;i<rows.size();i++){
        if(i>=count){require(rows[i]==0);continue;}
        require(!(rows[i]>>32));
        for(int k=0;k<4;++k)rgba[i*4+k]=uint8_t(rows[i]>>(8*k));
    }
    return rgba;
}
struct Record{
    Stats stats;
    vector<double> enc,dec;
    size_t bytes=0;
    void print(){
        auto& s=stats;
        sort(enc.begin(),enc.end());sort(dec.begin(),dec.end());
        cout<<setprecision(12)<<"{\"bytes\":"<<bytes<<",\"median_encode_ms\":"<<enc[enc.size()/2]
        <<",\"median_decode_ms\":"<<dec[dec.size()/2]<<",\"lossless\":true"
        <<",\"zero\":"<<s.zero<<",\"constant\":"<<s.constant<<",\"raw\":"<<s.raw<<",\"predict\":"<<s.predict
        <<",\"dense\":"<<s.dense<<",\"sparse\":"<<s.sparse<<",\"rank_sum\":"<<s.rank_sum
        <<",\"factored_rank_sum\":"<<s.factored_rank_sum<<",\"geometric_updates\":"<<s.geometric_updates
        <<",\"initial_wire\":"<<s.initial_wire<<",\"selected_wire\":"<<s.selected_wire<<"}";
    }
};
int main(int argc,char**argv)try{
    if(argc==5&&string(argv[1])=="decode"){
        auto n=stoull(argv[2]);require(n>0&&n<=33554432);
        auto b=readFile(argv[3],16+961*((n+63)/64));save(argv[4],restore(b,n));
        return 0;
    }
    if(argc!=4||string(argv[1])!="encode")throw runtime_error("Use vcodec encode vertices.rgba field.atg OR vcodec decode vertexCount field.atg output.rgba");
    auto src=readFile(argv[2],33554432*4);require(src.size()%4==0);
    const size_t count=src.size()/4,tiles=(count+63)/64;
    Record results[2];
    for(int round=0;round<3;++round)for(int j=0;j<2;++j){
        int geom=(round+j)%2;
        auto& record=results[geom];
        auto start=Clock::now();
        vector<U> rows(tiles*64);
        for(size_t i=0;i<count;++i)for(int k=0;k<4;++k)rows[i]|=U(src[4*i+k])<<(8*k);
        auto b=encode(rows,8,8*tiles,record.stats,geom);
        auto mid=Clock::now();
        auto decoded=restore(b,count);
        auto finish=Clock::now();
        require(decoded==src);
        record.enc.push_back(chrono::duration<double,milli>(mid-start).count());
        record.dec.push_back(chrono::duration<double,milli>(finish-mid).count());
        record.bytes=b.size();
        if(round==2&&geom)save(argv[3],b);
    }
    cout<<"{\n\"width\":8,\"height\":"<<8*tiles<<",\"vertex_count\":"<<count<<",\"tail_padding\":"<<64*tiles-count
        <<",\"raw_bytes\":"<<src.size()<<",\"trials\":3,\n\"geometry_off\":";
    results[0].print();cout<<",\n\"geometry_on\":";results[1].print();cout<<"\n}\n";
    return 0;
}catch(const exception& e){cerr<<e.what()<<'\n';return 1;}
