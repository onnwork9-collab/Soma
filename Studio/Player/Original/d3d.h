// Direct3D 11, timing and WIC helpers from Soma 2.3.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <windowsx.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <cstdio>
#include <iostream>
#include <cmath>
#include <chrono>
#include <array>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <iomanip>
#include <algorithm>
#include <stdexcept>
#include <vector>
#include "atg.h"

using Microsoft::WRL::ComPtr;
namespace fs=std::filesystem;
using namespace std;
static void ok(HRESULT h,const char* op){
 if(FAILED(h)){ostringstream os;os<<op<<" failed (0x"<<hex<<unsigned(h)<<")";throw runtime_error(os.str());}
}
double now(){return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count();}
constexpr float rad=.017453292519943295f;
struct V{
 float x=0,y=0,z=0;
 V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};}
 V operator+(V b)const{return {x+b.x,y+b.y,z+b.z};}
 V operator*(float s)const{return {x*s,y*s,z*s};}
 V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
 float len()const{return sqrtf(x*x+y*y+z*z);}
 V unit()const{return *this*(1.f/max(len(),1e-7f));}
};
struct F {V v;float w=0;};
template<class Fetch> void writePNG(const fs::path& path,UINT w,UINT h,Fetch fetch){
 ComPtr<IWICImagingFactory> factory;
 ok(CoCreateInstance(CLSID_WICImagingFactory,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&factory)),"WIC");
 ComPtr<IWICStream> stream;ok(factory->CreateStream(&stream),"Stream");
 ok(stream->InitializeFromFilename(path.c_str(),GENERIC_WRITE),"Open PNG");
 ComPtr<IWICBitmapEncoder> enc;ok(factory->CreateEncoder(GUID_ContainerFormatPng,nullptr,&enc),"PNG encoder");
 ok(enc->Initialize(stream.Get(),WICBitmapEncoderNoCache),"PNG stream");
 ComPtr<IWICBitmapFrameEncode> f;ok(enc->CreateNewFrame(&f,nullptr),"PNG frame");
 ok(f->Initialize(nullptr),"PNG init");ok(f->SetSize(w,h),"PNG size");

 WICPixelFormatGUID format=GUID_WICPixelFormat32bppBGRA;
 ok(f->SetPixelFormat(&format),"PNG format");if(format!=GUID_WICPixelFormat32bppBGRA)throw runtime_error("No BGRA PNG support");
 vector<unsigned char> part(w*4*128);
 for(UINT y=0;y<h;y+=128){
  UINT rows=min(128u,h-y),bytes=rows*w*4;
  fetch(y,rows,part.data());
  for(UINT j=0;j<bytes;j+=4)swap(part[j],part[j+2]);
  ok(f->WritePixels(rows,w*4,bytes,part.data()),"PNG rows");
 }
 ok(f->Commit(),"PNG frame");ok(enc->Commit(),"PNG commit");
}
struct Image{
 ComPtr<ID3D11Texture2D> tex;
 ComPtr<ID3D11RenderTargetView> rtv;
 ComPtr<ID3D11DepthStencilView> dsv;
 ComPtr<ID3D11ShaderResourceView> srv;
};
struct Render{ bool legacy=false, portrait=false;
 ComPtr<ID3D11Device> d;
 ComPtr<ID3D11DeviceContext> c;
 Image color; ComPtr<ID3D11Texture2D> one; UINT W=3840,H=2160;
 ComPtr<ID3DBlob> compile(const char* fn,const char* model){
  ComPtr<ID3DBlob> data,errors;
  HRESULT hr=D3DCompileFromFile(L"flight.hlsl",nullptr,D3D_COMPILE_STANDARD_FILE_INCLUDE,fn,model,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&data,&errors);
  if(FAILED(hr)&&errors)throw runtime_error((char*)errors->GetBufferPointer());ok(hr,fn);return data;
 }
 ComPtr<ID3D11Buffer> buffer(UINT bytes,UINT bind,const void* data){
  D3D11_BUFFER_DESC desc{};desc.ByteWidth=bytes;desc.BindFlags=bind;desc.Usage=data?D3D11_USAGE_IMMUTABLE:D3D11_USAGE_DEFAULT;
  D3D11_SUBRESOURCE_DATA sub{data,0,0};ComPtr<ID3D11Buffer> b;
  ok(d->CreateBuffer(&desc,data?&sub:nullptr,&b),"GPU buffer");return b;
 }
 Image make(UINT w,UINT h,DXGI_FORMAT fmt,bool z=false,bool sample=true,const void* pixels=nullptr){
  Image a;D3D11_TEXTURE2D_DESC t{};
  t.Width=w;t.Height=h;t.Format=fmt;t.MipLevels=pixels?0:1;t.ArraySize=t.SampleDesc.Count=1;
  t.BindFlags=(z?D3D11_BIND_DEPTH_STENCIL:D3D11_BIND_RENDER_TARGET)|(sample?D3D11_BIND_SHADER_RESOURCE:0);
  if(pixels)t.MiscFlags=D3D11_RESOURCE_MISC_GENERATE_MIPS;
  ok(d->CreateTexture2D(&t,nullptr,&a.tex),"Texture");
  if(z){
   D3D11_DEPTH_STENCIL_VIEW_DESC ds{};ds.Format=DXGI_FORMAT_D32_FLOAT;ds.ViewDimension=D3D11_DSV_DIMENSION_TEXTURE2D;
   ok(d->CreateDepthStencilView(a.tex.Get(),&ds,&a.dsv),"Depth view");
  }else if(!pixels)ok(d->CreateRenderTargetView(a.tex.Get(),nullptr,&a.rtv),"Color view");
  if(sample){
   D3D11_SHADER_RESOURCE_VIEW_DESC sd{};sd.Format=z?DXGI_FORMAT_R32_FLOAT:fmt;sd.ViewDimension=D3D11_SRV_DIMENSION_TEXTURE2D;sd.Texture2D.MipLevels=UINT(-1);
   ok(d->CreateShaderResourceView(a.tex.Get(),&sd,&a.srv),"Sample view");
  }
  if(pixels){c->UpdateSubresource(a.tex.Get(),0,nullptr,pixels,w*4,0);c->GenerateMips(a.srv.Get());}
  return a;
 }
 ComPtr<ID3D11Texture2D> staging(UINT w,UINT h){
  D3D11_TEXTURE2D_DESC b{};b.Width=w;b.Height=h;b.ArraySize=b.MipLevels=b.SampleDesc.Count=1;
  b.Format=DXGI_FORMAT_R8G8B8A8_UNORM;b.Usage=D3D11_USAGE_STAGING;b.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
  ComPtr<ID3D11Texture2D> p;ok(d->CreateTexture2D(&b,nullptr,&p),"Readback");return p;
 }
 void viewport(UINT w,UINT h,float x=0,float y=0){
  D3D11_VIEWPORT vp{x,y,float(w),float(h),0,1};c->RSSetViewports(1,&vp);
 }
 void sync(){
  D3D11_BOX box{W/2,H/2,0,W/2+1,H/2+1,1};c->CopySubresourceRegion(one.Get(),0,0,0,0,color.tex.Get(),0,&box);
  D3D11_MAPPED_SUBRESOURCE map{};ok(c->Map(one.Get(),0,D3D11_MAP_READ,0,&map),"Frame sync");c->Unmap(one.Get(),0);
 }
 // The main target is rendered at full size. Only the CPU readback is split into strips.
 void fetchRows(ID3D11Texture2D* src,ID3D11Texture2D* dst,UINT y,UINT rows,unsigned char* data){
  D3D11_BOX box{0,y,0,W,y+rows,1};
  c->CopySubresourceRegion(dst,0,0,0,0,src,0,&box);
  D3D11_MAPPED_SUBRESOURCE map{};ok(c->Map(dst,0,D3D11_MAP_READ,0,&map),"PNG readback");
  for(UINT row=0;row<rows;row++)memcpy(data+row*W*4,(char*)map.pData+row*map.RowPitch,W*4);
  c->Unmap(dst,0);
 }
 void save(const fs::path& p){
  auto strip=staging(W,128);
  writePNG(p,W,H,[&](UINT y,UINT n,unsigned char* dst){fetchRows(color.tex.Get(),strip.Get(),y,n,dst);});
 }
};



