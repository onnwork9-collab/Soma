# Build from source

Use 64-bit Windows. You need a writable folder, CPython 3.11 x64 and a 64-bit MinGW-w64 C++ compiler. The tested compiler is [WinLibs](https://winlibs.com/) GCC 16.2.0 with MinGW-w64 14.0.0, UCRT, release 3. Keep `g++.exe` and `windres.exe` from the same installation.

## First build

Open PowerShell in the extracted source folder. If you downloaded a ZIP, check the package files before creating the environment. A Git checkout does not need the ZIP manifest.

```powershell
if (Test-Path -LiteralPath .\SHA256.json) { py -3.11 -B Setup\verify.py --strict }
py -3.11 -B Setup\bootstrap.py
$py = '.\.venv\Scripts\python.exe'
& $py -B Setup\build.py
& $py -B agent.py doctor
& $py -B Tests\suite.py
```

The build looks for `g++.exe` on PATH. To select a compiler by hand, set `$env:SOMA_CXX` to its full file name before the build. Use `--native-only` with `Setup\build.py` to compile the executables without installing the agent packages. Compiling the example also needs the agent packages.

The bootstrap command uses PyPI. For offline installation, copy the three wheels for Windows x64 to a folder called `Wheels`. Use `py -3.11 -B Setup\bootstrap.py --wheels Wheels`. The files must match [the locked hashes](../requirements.lock).

To make the first image, run `& '.\Render Aurora.cmd'`. See [Start](../START.md) for the agent and video commands.

## Change the example

Edit [aurora.py](../Examples/aurora.py). Save a copy of any custom GLB before you run the generator. It writes `Examples\Aurora.glb`. The second command keeps the previous compiled scene in `Scratch`.

```powershell
& $py -B Examples\aurora.py
& $py -B Setup\prepare.py --refresh
& $py -B Tests\register.py --check
```

After a native change, use `& $py -B Setup\build.py --refresh`. This builds both executables and updates the example. Run the [tests](Tests.md) again.

## Where to look in the source

| Path | Purpose |
|---|---|
| [Native/entry.cpp](../Native/entry.cpp) | Build the renderer or the renderer with subject measurement. |
| [Player/player.cpp](../Player/player.cpp) | Load a native scene, set up Direct3D and submit the passes. |
| [Native/transport.cpp](../Native/transport.cpp) | Render a snapshot, send frames, test samples or encode ATG fields. |
| [Tools/glb.py](../Tools/glb.py) and [materials.py](../Tools/materials.py) | Convert geometry, animation and texture data. |
| [Agent/service.py](../Agent/service.py) | Validate and run agent operations. |
| [Tests/suite.py](../Tests/suite.py) | Run the local regression tests. |

## Make an archive

`& $py -B Setup\package.py --out Release` makes a source ZIP. Use `--windows-unsigned` to add an unsigned Windows test ZIP. Select a new output folder for a changed build. The package script reads [the source list](../Setup/files.txt) and [the compiled example list](../Setup/scene.txt). Review new entries before distribution.

For a signed Windows ZIP, use a trusted code-signing identity on a release machine. Sign both programs and use a trusted timestamp service. Follow [Microsoft's SignTool instructions](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool). The following commands use environment variables supplied by the publisher. Never put a private key in this folder.

```powershell
signtool sign /sha1 $env:SOMA_CERT /fd SHA256 /tr $env:SOMA_TSA /td SHA256 Native\Soma.exe Native\SomaAgent.exe
signtool verify /pa /all /v Native\Soma.exe Native\SomaAgent.exe
& $py -B Setup\package.py --windows-signed $env:SOMA_CERT --out SignedRelease
```

The package check requires valid Windows signatures, a matching certificate thumbprint and timestamps on both files. Recheck a signed ZIP in a fresh Windows installation. The packaging tool never publishes files. Read the [release checklist](../CONTRIBUTING.md).

## Optional Windows checks on GitHub

[The Windows workflow template](../Setup/windows.yml) is inactive. It describes the build and tests for the Windows software renderer. Run the same tests locally with `Tests\suite.py`. A maintainer with workflow access can install the template in `.github/workflows/`.
