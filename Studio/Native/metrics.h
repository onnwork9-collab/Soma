#pragma once
// Timing spans the renderer and its stdout writes. It is not GPU execution time.
// DXGI tracks local memory for this process on the selected adapter, not board use.
#include <dxgi1_4.h>
#include <cstdlib>

namespace soma_metrics {
struct Job {
    bool enabled=false, detailed=false, success=false;
    int current=-1, first=0, last=0;
    const char* mode=nullptr;
    size_t requested=0, frames=0, memorySamples=0;
    UINT64 peak=0;
    double started=0, ready=0, previous=0, minimum=0, maximum=0;
    ComPtr<IDXGIAdapter3> adapter;

    Job(bool film,bool batch,int lo,int hi,size_t count){
        if(!film && !batch)return;
        const auto flag=std::getenv("SOMA_METRICS");
        if(!flag)return;
        detailed=std::strcmp(flag,"frames")==0;
        if(!detailed && std::strcmp(flag,"1")!=0)return;
        enabled=true;mode=film?"film":"batch";first=lo;last=hi;
        requested=film?size_t(hi-lo+1):count;
        started=now();
    }
    void attach(Player& p) noexcept {
        if(!enabled || p.software)return;
        ComPtr<IDXGIDevice> dx;
        ComPtr<IDXGIAdapter> a;
        if(SUCCEEDED(p.d.As(&dx)) && SUCCEEDED(dx->GetAdapter(&a))
            && SUCCEEDED(a.As(&adapter)))sample();
    }
    void sample() noexcept {
        if(!adapter)return;
        DXGI_QUERY_VIDEO_MEMORY_INFO info{};
        if(SUCCEEDED(adapter->QueryVideoMemoryInfo(0,DXGI_MEMORY_SEGMENT_GROUP_LOCAL,&info))){
            peak=std::max(peak,info.CurrentUsage);
            ++memorySamples;
        }
    }
    void begin(double t) noexcept {
        if(!enabled)return;
        ready=previous=t;
        sample();
    }
    void delivered() {
        const double t=now(),ms=1000.*(t-previous);
        minimum=frames?std::min(minimum,ms):ms;
        maximum=std::max(maximum,ms);previous=t;
        ++frames;sample();
        if(detailed){
            std::ostringstream s;
            s.imbue(std::locale::classic());
            s<<"SOMA_FRAME {\"schema\":1,\"frame\":"<<current
             <<",\"sequence\":"<<(frames-1)<<",\"interval_ms\":"<<ms<<"}\n";
            std::cerr<<s.str();
        }
        current=-1;
    }
    ~Job() noexcept {
        if(!enabled)return;
        // Emit a record when a draw, readback, or pipe write unwinds. Do not
        // mask the original exception if diagnostic reporting itself fails.
        try{
            double stop=success?previous:now();
            std::ostringstream s;
            s.imbue(std::locale::classic());
            s<<std::setprecision(10)
             <<"SOMA_METRICS {\"schema\":1,\"version\":\"3.0.0-beta.23\",\"ok\":"
             <<(success?"true":"false")<<",\"mode\":\""<<mode<<"\",\"first\":"<<first
             <<",\"last\":"<<last<<",\"requested_frames\":"<<requested
             <<",\"frames\":"<<frames<<",\"failed_frame\":";
            if(success||current<0)s<<"null";else s<<current;
            s<<",\"setup_s\":"<<((ready?ready:stop)-started)
             <<",\"render_and_output_s\":"<<(ready?stop-ready:0.)
             <<",\"peak_local_bytes\":";
            if(memorySamples)s<<peak;else s<<"null";
            s<<",\"memory_samples\":"<<memorySamples;
            if(frames){
                s<<",\"mean_frame_ms\":"<<1000.*(previous-ready)/frames
                 <<",\"min_frame_ms\":"<<minimum<<",\"max_frame_ms\":"<<maximum;
            }else s<<",\"mean_frame_ms\":null,\"min_frame_ms\":null,\"max_frame_ms\":null";
            s<<"}\n";
            std::cerr<<s.str();
        }catch(...){}
    }
};
}
