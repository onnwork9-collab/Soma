# Start Soma on Windows

**Soma 3.0.0-beta.1 by Neuronn** · [MIT license](LICENSE) · [Third-party notices](Notices/README.md)

Extract the complete ZIP to a new folder where you can write files. Open PowerShell in that folder. Do not run programs from inside the ZIP. Use only files and shaders you trust.

If you have the **source ZIP**, follow [Build from source](Docs/Build.md) first. That ZIP contains the native code and model. The build creates the programs and scene.

If the file name ends in **unsigned.zip**, the executables have no verified publisher signature. Use the source build if you cannot verify this distribution. See [Safe use](SECURITY.md).

## Render a first frame

Use 64-bit Windows with Direct3D 11 feature level 11.0. Double-click **Render Aurora.cmd**. Soma saves a new 1920 × 1080 PNG in `Renders` and opens it. This step needs no Python, internet access or video encoder.

To select a frame and name the file yourself, run these commands. Select an unused file name each time.

```powershell
.\Native\Soma.exe --device
.\Native\Soma.exe Scenes\Aurora\main.scene --snapshot 1280 16 24 Renders\first.png
```

The last four arguments set the width, sample count, frame number and file name. This example uses frame 24 of 0 through 95. More samples can reduce rough edges and noise.

If the graphics device fails to start, run `& '.\Render Aurora.cmd' --warp`. WARP is the Windows software renderer. It uses the processor and can take longer. To use WARP for all commands in this PowerShell session, set `$env:SOMA_DEVICE='warp'`. Set it to `'hardware'` to use the graphics device again.

## Install the optional agent

Use 64-bit CPython 3.11 with the Windows Python launcher. Double-click **Install Agent.cmd** or run the commands below. The installer downloads three packages from PyPI, checks their hashes and installs them in `.venv`. It does not install system software.

```powershell
py -3.11 -B Setup\bootstrap.py
$py = '.\.venv\Scripts\python.exe'
& $py -B agent.py doctor
& $py -B agent.py run Jobs\compare.json --inbox Examples
```

The last command imports the model, changes its camera and lighting, and writes a PNG to `Session\Comparisons`. The left image is the original. The last JSON record gives the path in `image`. Repeat the command to reuse the take.

## Export the four-second animation

This step needs `ffmpeg.exe` with the `libx264` encoder and `ffprobe.exe` on PATH. They are separate [FFmpeg tools](https://ffmpeg.org/download.html). The agent reports their availability under `mp4`. Other steps work when `mp4.ready` is false.

```powershell
.\.venv\Scripts\python.exe -B agent.py run Jobs\export.json
```

Open the MP4 at the path in the last `file` field. The movie is silent. To resume, run the same command in the same folder. The agent checks the saved chunks before reuse.

## Next steps

- [Import your own model and connect a local agent](Docs/Agent.md).
- [Run the tests and measure your computer](Docs/Tests.md).
- If you get a setup error, run `.\.venv\Scripts\python.exe -B agent.py doctor` and check `errors`. For a partial extraction, extract the ZIP again into a new folder.
- Save any output you want to keep before removing the extracted folder. Default projects and renders stay inside that folder.
