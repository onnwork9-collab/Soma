# Neuronn Soma Studio Beta 23

The wheel installs the native renderer and the agent command on 64-bit Windows. Use 64-bit Python 3.11 or later and a graphics device that supports Direct3D 11. Allow the agent to write to a local project folder.

## Install from a local wheel

Open PowerShell in the folder that contains the wheel. Use a new virtual environment to keep this installation separate. The installer can download NumPy and Pillow if necessary.

~~~powershell
py -3.11 -m venv .soma
.\.soma\Scripts\python.exe -m pip install .\neuronn_soma_studio-3.0.0b23-py3-none-win_amd64.whl
.\.soma\Scripts\python.exe -m pip check
.\.soma\Scripts\soma-studio.exe capabilities
~~~

For offline installation, put matching NumPy and Pillow wheels in the same folder. Add `--no-index --find-links .` after `pip install`. Add OpenCV for Radiance HDR input. For movies, put FFmpeg and FFprobe on PATH. These tools are separate from the wheel.

## Run an agent check

Use a fresh project name. The new command creates an editable scene.json. The frame command creates a PNG. Use a different filename for each new render.

~~~powershell
.\.soma\Scripts\soma-studio.exe new Study
.\.soma\Scripts\soma-studio.exe frame Study\scene.json --width 960 --out Study\preview.png
.\.soma\Scripts\python.exe -m neuronn_soma_studio inspect Study\preview.png
~~~

Agents can run either the console command or the Python module. Read the process exit code and the JSON response. A technical check does not establish visual realism.

The full source kit contains examples, tests and native code. This smaller wheel provides the Studio workflow. It includes the engine license and third-party notices in the neuronn_soma_studio folder.

## Build the wheel from the source kit

Use a complete Beta 23 source kit with the Windows x64 executable already built. Run this command at the root of the kit.

~~~powershell
py -3.11 -B Tools\wheel23.py --out Delivery
~~~

The builder checks each file in the wheel and returns the file name, size and SHA-256 digest. It requires only the Python standard library. It refuses to replace a different wheel with the same file name.
