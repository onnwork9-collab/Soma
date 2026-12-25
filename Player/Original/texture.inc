    Image texture(const wchar_t *name,bool srgb){
        ComPtr<IWICImagingFactory> wic;
        ok(CoCreateInstance(CLSID_WICImagingFactory,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&wic)),"WIC");
        ComPtr<IWICBitmapDecoder> decoder;
        ok(wic->CreateDecoderFromFilename(name,nullptr,GENERIC_READ,WICDecodeMetadataCacheOnDemand,&decoder),"Load texture");
        ComPtr<IWICBitmapFrameDecode> img;
        ok(decoder->GetFrame(0,&img),"Texture frame");
        ComPtr<IWICFormatConverter> conv;
        ok(wic->CreateFormatConverter(&conv),"Converter");
        ok(conv->Initialize(img.Get(),GUID_WICPixelFormat32bppRGBA,WICBitmapDitherTypeNone,nullptr,0,WICBitmapPaletteTypeCustom),"RGBA");
        UINT w,h;
        ok(conv->GetSize(&w,&h),"Texture size");
        if(!w||!h||w>16384||h>16384)throw runtime_error("Invalid texture");
        vector<uint32_t> a(w*h);
        ok(conv->CopyPixels(nullptr,w*4,w*h*4,(BYTE*)a.data()),"Texture data");
        return make(w,h,srgb?DXGI_FORMAT_R8G8B8A8_UNORM_SRGB:DXGI_FORMAT_R8G8B8A8_UNORM,false,true,a.data());
    }

