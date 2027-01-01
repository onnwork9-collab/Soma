// SomaVideo. Encode top-down RGBA8 frames from Soma's --film pipe.
// This executable does not load the renderer or any external codec library.
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mferror.h>
#include <wrl/client.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <stdexcept>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;
namespace fs = std::filesystem;
using std::runtime_error;

namespace {
constexpr const char* mediaHelp = "Windows media components are missing. On Windows N, install the Media Feature Pack.";
constexpr const char* codecHelp = "Windows could not start H.264. Try 720p or check the Windows media features.";
constexpr const char* saveHelp = "Cannot write the movie. Check the folder permissions and free space.";

void check(HRESULT hr, const char* action) {
    if (SUCCEEDED(hr)) return;
    if (hr == MF_E_TOPO_CODEC_NOT_FOUND || hr == REGDB_E_CLASSNOTREG) action = codecHelp;
    char code[24];
    std::snprintf(code, sizeof code, " (0x%08lX)", static_cast<unsigned long>(hr));
    throw runtime_error(std::string(action) + code);
}

// Load the Windows implementation only at runtime so missing DLLs can be reported
// on stderr. Load from System32 even when working in a user-selected directory.
struct Library {
    HMODULE handle;
    explicit Library(const wchar_t* file) : handle(LoadLibraryExW(file, nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32)) {
        if (!handle) throw runtime_error(mediaHelp);
    }
    ~Library() { FreeLibrary(handle); }
    template<class T> T fn(const char* name) {
        auto p = GetProcAddress(handle, name);
        if (!p) throw runtime_error(mediaHelp);
        return reinterpret_cast<T>(p);
    }
};

struct Media {
    Library core{L"mfplat.dll"}, io{L"mfreadwrite.dll"};
    decltype(&MFStartup) startup = core.fn<decltype(&MFStartup)>("MFStartup");
    decltype(&MFShutdown) shutdown = core.fn<decltype(&MFShutdown)>("MFShutdown");
    decltype(&MFCreateMediaType) type = core.fn<decltype(&MFCreateMediaType)>("MFCreateMediaType");
    decltype(&MFCreateAttributes) attributes = core.fn<decltype(&MFCreateAttributes)>("MFCreateAttributes");
    decltype(&MFCreateFile) file = core.fn<decltype(&MFCreateFile)>("MFCreateFile");
    decltype(&MFCreateMemoryBuffer) buffer = core.fn<decltype(&MFCreateMemoryBuffer)>("MFCreateMemoryBuffer");
    decltype(&MFCreateSample) sample = core.fn<decltype(&MFCreateSample)>("MFCreateSample");
    decltype(&MFCreateSinkWriterFromURL) writer = io.fn<decltype(&MFCreateSinkWriterFromURL)>("MFCreateSinkWriterFromURL");
    Media() { check(startup(MF_VERSION, MFSTARTUP_FULL), mediaHelp); }
    ~Media() { shutdown(); }
};
struct Com {
    Com() { check(CoInitializeEx(nullptr, COINIT_MULTITHREADED), "Cannot initialize Windows video."); }
    ~Com() { CoUninitialize(); }
};

// Keep incomplete files separate from the requested destination. Only remove the
// temporary file after this process acquired it with FAIL_IF_EXIST.
struct PendingFile {
    fs::path tmp;
    bool owned = false;
    explicit PendingFile(const fs::path& dst) {
        // Soma Desktop generates a unique staging name for each export. Give
        // it a known cleanup path if the process must be killed on cancellation.
        const std::wstring name = dst.filename().wstring();
        if (name.size() == 42 && name.compare(0, 6, L".soma-") == 0 &&
            name.compare(38, 4, L".mp4") == 0 &&
            name.find_first_not_of(L"0123456789abcdefABCDEF", 6) == 38) {
            tmp = dst;
            tmp += L".part";
            return;
        }
        GUID guid{};
        check(CoCreateGuid(&guid), saveHelp);
        wchar_t id[40]{};
        if (!StringFromGUID2(guid, id, 40)) throw runtime_error(saveHelp);
        tmp = dst.parent_path() / (std::wstring(L".soma-") + id + L".mp4");
    }
    ~PendingFile() { if (owned) DeleteFileW(tmp.c_str()); }
    void commit(const fs::path& dst) {
        if (!MoveFileExW(tmp.c_str(), dst.c_str(), MOVEFILE_WRITE_THROUGH))
            throw runtime_error("Cannot save the movie. Choose a new filename in a writable folder.");
        owned = false;
    }
};

int positive(const wchar_t* s, int maximum, const char* message) {
    int n = 0;
    while (*s) {
        if (*s < L'0' || *s > L'9') throw runtime_error(message);
        n = n * 10 + (*s++ - L'0');
        if (n > maximum) throw runtime_error(message);
    }
    if (!n) throw runtime_error(message);
    return n;
}

struct Format {
    int width, height, fps, count;
    DWORD nvBytes() const { return static_cast<DWORD>(width * height * 3 / 2); }
    LONGLONG time(int frame) const { return (10000000LL * frame + fps / 2) / fps; }
};

void setType(IMFMediaType* t, const Format& f, bool compressed) {
    check(t->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video), codecHelp);
    check(t->SetGUID(MF_MT_SUBTYPE, compressed ? MFVideoFormat_H264 : MFVideoFormat_NV12), codecHelp);
    check(t->SetUINT64(MF_MT_FRAME_SIZE, (UINT64(f.width) << 32) | f.height), codecHelp);
    check(t->SetUINT64(MF_MT_FRAME_RATE, (UINT64(f.fps) << 32) | 1), codecHelp);
    check(t->SetUINT64(MF_MT_PIXEL_ASPECT_RATIO, (1ULL << 32) | 1), codecHelp);
    check(t->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive), codecHelp);
    check(t->SetUINT32(MF_MT_VIDEO_PRIMARIES, MFVideoPrimaries_BT709), codecHelp);
    check(t->SetUINT32(MF_MT_TRANSFER_FUNCTION, MFVideoTransFunc_709), codecHelp);
    check(t->SetUINT32(MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709), codecHelp);
    check(t->SetUINT32(MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235), codecHelp);
    if (compressed) {
        const auto rate = std::clamp<int64_t>(int64_t(f.width)*f.height*f.fps / 3, 3000000, 80000000);
        check(t->SetUINT32(MF_MT_AVG_BITRATE, static_cast<UINT32>(rate)), codecHelp);
        check(t->SetUINT32(MF_MT_MPEG2_PROFILE, 100), codecHelp); // High profile
    } else {
        check(t->SetUINT32(MF_MT_DEFAULT_STRIDE, f.width), codecHelp);
        check(t->SetUINT32(MF_MT_FIXED_SIZE_SAMPLES, TRUE), codecHelp);
        check(t->SetUINT32(MF_MT_SAMPLE_SIZE, f.nvBytes()), codecHelp);
        check(t->SetUINT32(MF_MT_ALL_SAMPLES_INDEPENDENT, TRUE), codecHelp);
    }
}

// BT.709 limited range. Compute Y for each pixel, then average chroma over 2x2.
// Coefficients use 14 fractional bits. Alpha does not enter the video.
inline int luma(const BYTE* p) {
    return 16 + ((2991*p[0] + 10064*p[1] + 1016*p[2] + 8192) >> 14);
}
void nv12(const BYTE* rgba, BYTE* y, int width, int height) {
    BYTE* uv = y + width*height;
    for (int j = 0; j < height; j += 2) {
        const BYTE* a = rgba + j * width * 4;
        const BYTE* b = a + width * 4;
        BYTE* top = y + j * width;
        BYTE* bottom = top + width;
        for (int i = 0; i < width; i += 2, a += 8, b += 8) {
            top[i] = luma(a); top[i+1] = luma(a+4);
            bottom[i] = luma(b); bottom[i+1] = luma(b+4);
            int r = a[0]+a[4]+b[0]+b[4], g = a[1]+a[5]+b[1]+b[5], blue = a[2]+a[6]+b[2]+b[6];
            *uv++ = ((128 << 16) + 32768 - 1649*r - 5547*g + 7196*blue) >> 16;
            *uv++ = ((128 << 16) + 32768 + 7196*r - 6536*g - 660*blue) >> 16;
        }
    }
}

void encode(Media& mf, IMFByteStream* stream, const Format& f) {
    ComPtr<IMFAttributes> attrs;
    check(mf.attributes(&attrs, 2), mediaHelp);
    check(attrs->SetGUID(MF_TRANSCODE_CONTAINERTYPE, MFTranscodeContainerType_MPEG4), mediaHelp);
    // Avoid frame reordering so presentation starts at time zero.
    check(attrs->SetUINT32(MF_LOW_LATENCY, TRUE), codecHelp);
    ComPtr<IMFSinkWriter> writer;
    check(mf.writer(nullptr, stream, attrs.Get(), &writer), "Windows could not create the MP4 writer.");
    ComPtr<IMFMediaType> output, input;
    check(mf.type(&output), mediaHelp);
    check(mf.type(&input), mediaHelp);
    setType(output.Get(), f, true);
    setType(input.Get(), f, false);
    DWORD track = 0;
    check(writer->AddStream(output.Get(), &track), codecHelp);
    check(writer->SetInputMediaType(track, input.Get(), nullptr), codecHelp);
    check(writer->BeginWriting(), codecHelp);
    const HANDLE fd = GetStdHandle(STD_INPUT_HANDLE);
    std::vector<BYTE> pixels(f.width*f.height*4);
    for (int index = 0; index < f.count; ++index) {
        DWORD filled = 0;
        while (filled < pixels.size()) {
            DWORD n = 0;
            if (!ReadFile(fd, pixels.data()+filled, DWORD(pixels.size()-filled), &n, nullptr) || !n)
                throw runtime_error("Video input stopped at frame " + std::to_string(index+1) + " of " +
                                    std::to_string(f.count) + ". Check the renderer and try again.");
            filled += n;
        }
        ComPtr<IMFMediaBuffer> buffer;
        check(mf.buffer(f.nvBytes(), &buffer), "Cannot allocate a frame. Try a lower resolution.");
        BYTE* dst = nullptr;
        check(buffer->Lock(&dst, nullptr, nullptr), "Cannot access the video buffer.");
        nv12(pixels.data(), dst, f.width, f.height);
        check(buffer->Unlock(), "Cannot release the video buffer.");
        check(buffer->SetCurrentLength(f.nvBytes()), codecHelp);
        ComPtr<IMFSample> sample;
        check(mf.sample(&sample), codecHelp);
        check(sample->AddBuffer(buffer.Get()), codecHelp);
        check(sample->SetSampleTime(f.time(index)), codecHelp);
        check(sample->SetSampleDuration(f.time(index+1)-f.time(index)), codecHelp);
        check(writer->WriteSample(track, sample.Get()), saveHelp);
    }
    check(writer->Finalize(), saveHelp);
}

int run(int argc, wchar_t** argv) {
    if (argc == 2 && std::wstring(argv[1]) == L"--capabilities") {
        std::puts(R"({"renderer":"Soma","version":"3.0.0-beta.23","publisher":"Neuronn","backend":"windows","codec":"h264","channels":"rgba8","maximum_fps":60})");
        return 0;
    }
    if (argc != 6)
        throw runtime_error("Usage: SomaVideo.exe WIDTH HEIGHT FPS FRAMECOUNT OUTPUT.mp4");
    const char* sizeHelp = "Use even dimensions between 128 and 4096. Try 1280 x 720.";
    Format f{positive(argv[1],4096,sizeHelp), positive(argv[2],4096,sizeHelp),
             positive(argv[3],60,"Use 1 to 60 fps."), positive(argv[4],1000000,"Invalid frame count.")};
    if ((f.width | f.height) & 1 || f.width < 128 || f.height < 128 ||
        f.width*f.height > 4096*2304) throw runtime_error(sizeHelp);
    const fs::path dst = fs::absolute(argv[5]);
    if (_wcsicmp(dst.extension().c_str(), L".mp4") != 0 || !fs::is_directory(dst.parent_path()))
        throw runtime_error("Choose an MP4 file in an existing folder.");
    if (fs::exists(dst)) throw runtime_error("This file already exists. Choose a new name.");
    Com com;
    Media mf;
    PendingFile pending(dst);
    {
        ComPtr<IMFByteStream> stream;
        check(mf.file(MF_ACCESSMODE_READWRITE, MF_OPENMODE_FAIL_IF_EXIST, MF_FILEFLAGS_NONE,
                      pending.tmp.c_str(), &stream), saveHelp);
        pending.owned = true;
        encode(mf, stream.Get(), f);
        // Finalize closes the byte stream. Release our last reference before renaming.
    }
    pending.commit(dst);
    return 0;
}
}

int wmain(int argc, wchar_t** argv) {
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    try {
        return run(argc, argv);
    } catch (const fs::filesystem_error&) {
        std::fprintf(stderr, "SomaVideo: Choose a new MP4 file in a writable folder.\n");
    } catch (const std::exception& e) {
        std::fprintf(stderr, "SomaVideo: %s\n", e.what());
    }
    return 1;
}
