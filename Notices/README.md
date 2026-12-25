# Third-party notices for Soma on Windows

Keep this folder with the Windows executables. The MIT license in the package root covers the original Soma work. The following components retain their own terms.

The native build uses [WinLibs](https://winlibs.com/) for Windows x64, release `gcc-16.2.0-mingw-w64ucrt-14.0.0-r3`. The compiler links runtime code into `Soma.exe` and `SomaAgent.exe`. The Windows operating system supplies the Universal C Runtime and Direct3D libraries.

## MinGW-w64 14.0.0

- [Runtime notices](COPYING.MinGW-w64-runtime.txt) include the copyright notices, conditions and disclaimers for runtime components. The [upstream distribution note](https://raw.githubusercontent.com/mingw-w64/mingw-w64/v14.0.0/COPYING.MinGW-w64/COPYING.MinGW-w64.txt) explains the scope of the [original file](https://raw.githubusercontent.com/mingw-w64/mingw-w64/v14.0.0/COPYING.MinGW-w64-runtime/COPYING.MinGW-w64-runtime.txt).
- [Windows thread library notices](COPYING.winpthreads.txt) cover winpthreads. The [original file](https://raw.githubusercontent.com/mingw-w64/mingw-w64/v14.0.0/mingw-w64-libraries/winpthreads/COPYING) includes notices from the MinGW-w64 project and Lockless Inc.
- [Public domain disclaimer](DISCLAIMER.PD.txt) is the [upstream disclaimer](https://raw.githubusercontent.com/mingw-w64/mingw-w64/v14.0.0/DISCLAIMER.PD) for components that refer to it.

## GCC 16.2.0

For the applicable `libgcc` and `libstdc++` runtime code, read the [GNU General Public License, version 3](COPYING3.txt) together with the [GCC Runtime Library Exception, version 3.1](COPYING.RUNTIME.txt). The exception describes when independently developed code can use these runtime libraries under other terms.

See [the C++ library license guide](https://gcc.gnu.org/onlinedocs/libstdc++/manual/license.html) and the [libgcc notice](https://raw.githubusercontent.com/gcc-mirror/gcc/releases/gcc-16.2.0/libgcc/libgcc2.c). The original texts are [COPYING3](https://raw.githubusercontent.com/gcc-mirror/gcc/releases/gcc-16.2.0/COPYING3) and [COPYING.RUNTIME](https://raw.githubusercontent.com/gcc-mirror/gcc/releases/gcc-16.2.0/COPYING.RUNTIME).

## Separate installations

Python, Python packages, FFmpeg and the compiler are separate installations. Each installation has its own license information. If you add software to a distribution or change the toolchain, check the terms for that build.
