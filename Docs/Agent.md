# Direct a shot with the Soma agent

After [setup](../START.md), run commands from the package folder in PowerShell. The working folder for new takes and previews is `Session`. Use `--out` to select another folder.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B agent.py doctor
& $py -B agent.py list
& $py -B agent.py run Jobs\preview.json
& $py -B agent.py run Jobs\compare.json --inbox Examples
```

The preview job returns four `file` paths. The comparison job returns `image`. Read the `ok` field on each line. A failed operation returns `error.code`, `message` and `hint` in the error object.

## Use your own model

1. Put a trusted file called `Model.glb` in `Inbox`. Use a short file name that starts with an English letter or digit.
2. Save the following JSON array as `shot.json` in the package folder.
3. Run `& $py -B agent.py run shot.json`.

```json
[
  {"op":"import","id":"model","file":"Model.glb"},
  {"op":"inspect","scene":"@model"},
  {"op":"edit","id":"lit","scene":"@model","look":{"zoom":1.08,"key_yaw":30,"exposure":0.25}},
  {"op":"compare","scene":"@model","other":"@lit","frame":0,"width":960,"samples":16}
]
```

This job also works with a single-frame asset. To use OBJ, change the file name in the first step. Read `warnings` after import. Only the job runner replaces references such as `@lit`. Other clients use the scene ID from each reply.

Changes create a separate take. To check the input version before an edit, send the `revision` from `inspect` as `if_revision`. Use `inspect.direction.controls` to see what the scene supports. An unknown shader can render without supporting a camera edit.

| Studio control | Unit and direction |
|---|---|
| `zoom` | Multiplier. 1.08 enlarges the subject by approximately 8%. |
| `pan_x`, `pan_y` | Fraction of the frame. Positive values move the subject right or down. |
| `exposure` | Stops. Each extra stop doubles the light before tone mapping. |
| `key`, `fill` | Light multipliers. 1 keeps the current level. |
| `key_yaw` | Rotation of the main light in degrees. |
| `warmth` | From −1 to 1. Positive values add warmth. |

Use `look.keyframes` for a moving camera. Supply frame numbers in increasing order. For example, use `{"zoom":1.0,"keyframes":[{"frame":0,"zoom":1.0},{"frame":95,"zoom":1.12}]}` in an Aurora edit.

## Use a local client

`agent.py serve` reads and writes one JSON object per line. `agent.py schema` lists every input field and its bounds. `agent.py mcp` starts the Model Context Protocol (MCP) server on standard input and output. It opens no network listener.

```powershell
& $py -B agent.py config --out Session --inbox Inbox
```

Copy the printed `mcpServers` object into a compatible client's local configuration. The generated paths point to this installation. Regenerate them after moving it. Keep the configuration private. Ask the client to call `soma_list` and then `soma_preview` with scene `Aurora`, frame list `[24]` and width `960`.

The following names are for JSON requests. MCP adds `soma_` to each name. The server can attach the first PNG to a preview or comparison result.

| Operations | Use |
|---|---|
| `list`, `inspect`, `import` | Find scenes, check a revision and import a file. |
| `edit`, `preview`, `compare` | Make a take, render frames and see the change. |
| `measure`, `fit` | Check the subject outline or adjust framing across selected poses. |
| `plan`, `tune` | Estimate the work or measure sampling error against a higher sample count. |
| `export`, `release` | Write silent H.264 chunks or close loaded GPU scenes. |

An export uses inclusive frame numbers. To stop after a single new chunk, set `max_chunks` to 1. Remove that field and submit the same request to resume. Keep the scene, settings, device and working folder unchanged.

## What can come through the importer

- The agent accepts a local file of up to 512 MiB. GLB is the binary form of glTF. Use glTF 2.0 triangles with dense attributes. Embed PNG or JPEG textures. Avoid external resources.
- Static GLB gives one frame. Rigid motion and one shared skeleton are supported. Use up to 256 combined joints and animated rigid nodes, with four joint influences per vertex. Select a clip by its zero-based `animation` index.
- For GLB, use at most one set of texture coordinates per material. Supported maps include base color, metallic and roughness, normal, occlusion and emission. The importer also handles unlit materials, texture transformations and emissive strength. A normal map uses tangents derived from surface gradients.
- A texture can contain up to 16,777,216 pixels. Its longest side can have up to 8,192 pixels. The combined texture image, including padding, can contain up to 33,554,432 pixels. Use at most 4,096 materials.
- `MASK` applies an alpha cutoff. `BLEND` uses sample coverage to approximate transparency. More samples can reduce grain. The simplified subject measurement can differ from the final shaded silhouette.
- OBJ supports geometry and vertex colors. It generates a 72-frame bend animation along the principal axis. It skips external MTL material files. Use static GLB for a still object with embedded textures.
- Morph targets and animated changes in scale or shear are outside this beta. Studio does not apply focus or aperture controls. Facial animation requires an authored [expression track](../Agent/Expression.md).

Treat the tests as examples of the supported subset. Complex materials and custom rigs can differ from their appearance in the authoring software.
