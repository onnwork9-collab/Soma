# Soma by Neuronn

**A native Windows renderer for artists and software agents.**

## Soma Studio Beta 23

[Download the Windows beta](https://github.com/onnwork9-collab/Soma/releases/tag/v3.0.0-beta.23) | [Install the agent command](Studio/Agent/Install23.md) | [Source and examples](Studio/README.md) | [MIT](LICENSE)

Give an agent a JSON scene or a local OBJ mesh. Studio supplies the shaders, places three soft lights by default and renders on a Direct3D 11 GPU. Beta 23 adds transparent shadows, rectangular lights and surface maps. The Studio workflow supports rigid objects and moving cameras. Use 64-bit Windows and Python 3.11 or later.

~~~powershell
py -3.11 -m venv .soma
.\.soma\Scripts\python.exe -m pip install https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.23/neuronn_soma_studio-3.0.0b23-py3-none-win_amd64.whl
.\.soma\Scripts\soma-studio.exe new Study
.\.soma\Scripts\soma-studio.exe frame Study/scene.json --out Study/test.png --width 960
~~~

![Studio camera rendered in Soma at 1080p](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.23/Studio-Camera.png)

[Camera scene](Studio/Examples/Studio/Showcase.json) | [Motion test](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.23/Studio-Form.mp4) | [Glass test](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.23/Glass-test.png)

## Original Soma Beta 1

The following films and setup instructions apply to the original Beta 1 package. Studio uses its own installer and [agent commands](Studio/Agent/Studio.md).

| [SOMA Nocturne](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.1/SOMA-Nocturne-1080p.mp4) | [Reef Nine](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.1/Reef-Nine-1080p.mp4) |
|:---|:---|
| [![A moth takes flight through a moonlit forest](Docs/SOMA-Nocturne.webp)](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.1/SOMA-Nocturne-1080p.mp4) | [![A giant ray carries a tram through a coral reef](Docs/Reef-Nine.webp)](https://github.com/onnwork9-collab/Soma/releases/download/v3.0.0-beta.1/Reef-Nine-1080p.mp4) |
| **39 seconds** / 1080p / stereo | **30 seconds** / 1080p / stereo |
| A moth grows fine metal plates beneath its fur, then flies over water toward the moon. | A child on an underwater tram follows a tiny ray to a meeting on the other side of the glass. |

Select either preview to download the full film with sound. Both films use custom scenes made with earlier versions of the native renderer. Their scene files are separate from this release. The editable [Aurora model](Examples/Aurora.glb) is included.

Soma renders meshes with Direct3D 11. Use the native program to render a single frame. Use the local agent to import a model, adjust a camera, compare two takes or resume an interrupted export. Rendering uses no browser or cloud service.

[Start here](START.md) · [Use the agent](Docs/Agent.md) · [Build from source](Docs/Build.md) · [Test results](Docs/Tests.md)

## Render your first shot

[Build the source](Docs/Build.md). From the package folder, run this command to render frame 24 of Aurora.

```powershell
.\Native\Soma.exe Scenes\Aurora\main.scene --snapshot 1280 16 24 Renders\first.png
```

<details>
<summary>See the editable Aurora example and how it works</summary>

![Aurora, an animated brass armillary sphere around a blue globe](Docs/Aurora.png)

1. Open [Aurora.glb](Examples/Aurora.glb) or change its [Python generator](Examples/aurora.py). The sculpture has 129,632 triangles, six joints and ten materials.
2. [The importer](Tools/rig.py) builds the mesh, joint animation, camera track, material data and shader programs. A proxy is a smaller mesh for fast previews.
3. [The native player](Player/player.cpp) submits the draw passes. [The Studio shaders](Tools/studio.hlsl) shade the surfaces and shadows. Each output frame combines samples from different positions and shutter times.
4. [The example job](Jobs/compare.json) makes a second take with an 8% zoom and 0.35 stops more exposure. The two images appear side by side.

The ATG1 format stores some vertex data, such as joint indices and weights, as factors. The importer checks the decoded values. The player also uses ordinary meshes, textures and shaders. [Read the scene format](Player/Scene-format.md).

</details>

## What this beta covers

| Area | Included |
|---|---|
| Native renderer | PNG, raw frames, sample tests, hardware and Windows software rendering |
| Model import | OBJ, static or animated binary glTF, embedded textures and one shared skeleton |
| Agent | Twelve local operations, JSON jobs and a Model Context Protocol server |
| Editable example | A four-second loop at 24 frames per second, its source model and generator |
| Additional shader code | Facial weights, skin, hair, volume lighting and camera effects for scenes that bind them |

The Studio example uses rasterization. It does not simulate all light paths. Its shadows, transparency and surface lighting are approximations. A model needs the corresponding rig and shaders to use the optional character features.

See [import limits](Docs/Agent.md), [known issues](CHANGELOG.md), [safe use](SECURITY.md) and [contributing](CONTRIBUTING.md).

## License

Neuronn releases the original engine, native source, agent tools, Aurora example and documentation under the [MIT License](LICENSE). The two films, their previews and their soundtracks are separate from the software license. Keep the [third-party notices](Notices/README.md) with Windows builds. Python, the Python packages, the compiler and FFmpeg are separate installations.
