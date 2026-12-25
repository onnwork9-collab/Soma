# Soma scene format

Use one text line for each instruction. Use a unique file name without spaces for each input inside the scene folder. The full path to the folder can contain spaces. Use UTF-8 without a byte order mark. Start a comment line with `#`. Names are case sensitive.

The build writes the example to `Scenes/Aurora/main.scene`. Both frame numbers are inclusive. Set the range first. Declare inputs before use.

See [the Aurora scene generator](../Tools/rig.py) and [the Studio shaders](../Tools/studio.hlsl).

| Instruction | Meaning |
|---|---|
| `range first last` | Set the range. Frame numbers start at zero or higher. |
| `samples first last count` | Set 1 to 512 samples per frame. Later lines can replace earlier counts. |
| `track name file` | Load one camera and object track. Use `-` for an empty track with the frame number in float 19. |
| `mesh first last name file` | Load a triangle mesh. Draw it only in this frame range. Use a distinct name for each mesh. |
| `rig mesh bind clip indices weights guide proxy_indices proxy_weights decoder` | Bind a skeleton, motion clip, joint data and optional preview geometry. Use the importer to create the binary files. |
| `texture slot file` | Bind a Windows image file to a pixel shader slot from 0 through 63. |
| `atg mesh data decoder reference` | Load one optional ATG1 data file. Supply the HLSL decoder and an uncompressed reference for stills and timing tests. Reserve slots 4 through 6. |
| `field slot file` | Bind four 32-bit floats per row in a vertex and pixel shader. Select slot 32 through 47. Each record has 16 bytes. |
| `weights slot count data decoder reference` | Decode an additional ATG1 file once. Bind one 32-bit word per row for a vertex shader. Use a separate slot from 32 through 47. The count must match the decoded row count. |
| `program type entry file` | Load a compiled shader. The type is vertex, pixel, quad or compute. Specify one quad shader for full image operations. |
| `target name format width height` | Create an image. Use half, float, rgb, unorm or z. Use z only for depth. A size of 0 uses the output size. A negative size divides the output size by its absolute value. |
| `group first last rate limit track` | Start a list of passes. Use sample for each exposure sample, fixed for each frame, or once for the first active frame in the run. A positive limit caps the sample count. 0 uses the full count. |
| `pass color depth action vertex pixel objects...` | Set a color image and optional depth image. Use `-` for an unused image or shader. Follow the shader names with mesh names and any input slots, for example `7=raw`. |

The output color image is `display`. Use `quad` for the vertex shader to draw a full image. A pass with `clear` clears the images before drawing. A pass with `sum` clears them for the first sample and then adds each sample. Use `add` to add to existing values or `write` to replace values. Finish each accumulated group with a pass that divides by its actual sample count.

## Native expression track

Add one `expression 2 muscles.f32` line after the range. The file holds 16 little-endian, 32-bit floating point values per frame, from the first frame to the last. Use finite values from zero to one. Both shader stages receive four vectors at b2. The player uses cubic interpolation between frames and limits each channel to the values at the two nearest frames. It holds the first and last poses outside the clip. The order and the names appear in [the agent guide](../Agent/Expression.md).

Use one facial track per scene. See [the vertex controls](Character/Expression.hlsl) for the interface.

## Native extensions

The new commands are optional. A scene without them keeps the previous sampler and lens settings.

| Instruction | Meaning |
|---|---|
| `pass color+body+guide depth write VS PS mesh` | Write three color outputs from one pixel shader. The first output uses SV_Target0. Subsequent outputs use consecutive numbers. |
| `target guide unorm 0 0` | Use four channels. Each channel stores eight bits from 0 to 1. |
| `sampler pcf 1` | Use a comparison sampler at s1. Slots 1 through 15 are available. The sampler compares each depth first and then filters the results. |
| `lens stratified` | Change the order of the lens radii over time. The default is `lens legacy`. |
| `transport 1 1 1 1` | Supply four numbers for scatter, contact, bounce and optics. Each number can range from 0 to 2. The pixel shader reads them from constant buffer b1. |

A draw operation can use one to eight color outputs. All color and depth images in the same operation must have identical dimensions. Give each output a different name. A pass cannot read one of its own outputs. Use a subsequent pass to read its results.

See [the transport shader](Materials/Transport.hlsl) for a lighting example.

## Light and focus

| Instruction | Meaning |
|---|---|
| `medium 0.069 0.041 0.038 42 0.049 0.061 0.068 0.58 0.011 0.046 0.071 1.07` | Supply twelve values to b3. Give the three direct loss rates, maximum range in meters, three backscatter rates, direction parameter, three ambient intensities and shaft gain. Use red, green and blue order. |
| `volume water 6 80` | Create a 3D texture. Each cell covers about six output pixels on each axis. This example uses 80 depth planes. |
| `program compute waterCS GPU/waterCS.cso` | Load a compiled compute shader. |
| `integrate water waterCS 0=shadow` | In the current group, dispatch one thread per column. Bind the input called shadow at t0. The output is available in later passes as a 3D texture. |

See [the medium parameters](Materials/Medium.py) and [the focus controls](Camera/Focus.py). A scene can omit these settings.

## Binary files

Use little-endian numbers. The first two 32-bit unsigned integers of a mesh give the vertex count and index count. Each vertex has twelve 32-bit floating point values. The fields are position (3), normal (3), texture coordinates (2), and four scene parameters. The indices are 32-bit unsigned integers. Each triangle has three indices. The first vertex has index zero. One mesh can have up to 3,500,000 vertices and 4,000,000 triangles.

A track has three poses per frame in shutter order. Each pose has 48 floats. The player interpolates floats 0 through 39 and sets the output width, height and reciprocal sample count at offsets 40, 41 and 43. Offset 42 can hold a scene ID. The final four floats supply pixel and lens offsets. Offsets start at zero. The shaders define the meaning of the other values. See [the example generator](../Tools/rig.py).

## Compile a material

Run this command from the release folder after you change the trusted Studio shaders. The build keeps the previous example in Scratch.

```powershell
.\.venv\Scripts\python.exe -B Setup\prepare.py --refresh
```

Use only scene files, shaders and programs from a trusted source.

