# Soma Studio Beta 23 by Neuronn

Soma Studio is a native Windows renderer for software agents. Give it JSON scene data or a local Wavefront OBJ mesh. It supplies the shaders, framing and lighting. Use the command line from Python or from an agent process. It does not require a browser, Blender or a network service for rendering.

## Install

Use 64-bit Windows, Python 3.11 or later and a Direct3D 11 GPU. Open PowerShell in a writable folder. Use the [Windows wheel](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.23/neuronn_soma_studio-3.0.0b23-py3-none-win_amd64.whl) with the [installation guide](Agent/Install23.md). The wheel installs the command and native renderer. The ZIP also includes the examples and source.

~~~powershell
py -3.11 -m venv .soma
.\.soma\Scripts\python.exe -m pip install https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.23/neuronn_soma_studio-3.0.0b23-py3-none-win_amd64.whl
.\.soma\Scripts\soma-studio.exe new Study
.\.soma\Scripts\soma-studio.exe frame Study/scene.json --width 960 --out Study/preview.png
~~~

Choose a fresh name for each output. Read the JSON reply and check the exit status. NumPy and Pillow are required. Movies need FFmpeg and FFprobe on PATH. Radiance HDR input needs OpenCV. You can also use the ZIP with Python and requirements.txt. The source commands below run from its root.

~~~powershell
py -3.11 -B soma.py frame Examples/Studio/Form.obj --out auto.png
py -3.11 -B soma.py frame Examples/Studio/Showcase.json --samples 96 --width 1280 --out camera.png
py -3.11 -B soma.py movie Examples/Studio/Form.json --width 1280 --rate 24 --out example.mp4
~~~

## What changed

* Light now passes through transparent surfaces on the way to a lamp. The renderer accounts for surface angle, refractive index, tint and opaque objects in the path.
* Rectangular lights produce visible highlights on smooth materials. Omit the light list for automatic placement of three panels relative to the initial camera.
* Use [material maps](Agent/Mapsets.md) to control color, surface normals, roughness, metallic response and ambient occlusion. The standard library includes directional brushed metal and leather.
* The native renderer submits long Studio jobs in smaller batches. Compiled programs ship with their source hashes. If the shader source changes, the engine recompiles it.
* For an automatic image check, the engine inspects previews before export. It tries one limited exposure adjustment if all tested images show the same severe exposure error. Use --lock-exposure to preserve the author setting.

## Scope and tests

Use the [agent guide](Agent/Studio.md) for the scene format and controls. Studio supports static meshes, rigid motion and moving cameras. The transparent shadow calculation follows a straight line. Complex lenses, liquid caustics, dense overlapping glass and shadows from thick colored media remain approximate. The number of light interactions is bounded. No neural rendering is used. The example uses modeled geometry and procedural materials. Optics.json preserves the older test. Showcase.json demonstrates the new materials and lighting with the same geometry.

Start with a proof if you have limited GPU capacity. Performance depends on the GPU, output size, light count, surface layers and number of samples. No test certifies a scene as photorealistic.

~~~powershell
py -3.11 -B -m unittest discover -s Tests -p "test_*2[23].py"
~~~

The tests need Direct3D 11. Tests/test_lighting23.py measures brightness behind a flat pane after conversion to linear RGB. Tests/reference23.py is an optional Blender CPU comparison. It sets transparent shadow rays to a calculated Fresnel transmission. This cross-check is limited to that model.

## Build from source

The ZIP includes the native binary. For a source checkout, install 64-bit MinGW-w64 with g++.exe and windres.exe in the same directory. Put that directory on PATH or set SOMA_CXX to the full path of g++.exe. Windows supplies the Direct3D compiler. Run the following commands in the Studio folder.

~~~powershell
py -3.11 -B Native/build.py
py -3.11 -B Tools/compile23.py
py -3.11 -B Tools/wheel23.py --out Delivery
~~~

The [MIT license](LICENSE) covers the original engine code. Keep the [third-party notices](Notices/README.md) with the executable.

