# What we tested

**Both packages passed eight test groups on one Windows computer.** The source build used the Windows WARP software renderer for the suite. The Windows archive used an NVIDIA GeForce RTX 4070 Ti SUPER with 16 GB of video memory. These are two rendering modes on one installation.

The test environment used 64-bit CPython 3.11.8 and [the locked packages](../requirements.lock). We installed the agent in a fresh local Python environment from downloaded wheels. We also ran the PNG launcher without the agent.

## Check the changes from version 2.3

Both versions received the same three synthetic files from [fixtures.py](../Tests/fixtures.py). Each contains a 12-triangle box. Both GLBs have an embedded PNG with alpha. The test requested a 1.08 zoom and a frame at 480 × 270 with four samples.

| Check | version 2.3 | 3.0.0-beta.1 |
|---|---|---|
| Files imported | 2 of 3 | 3 of 3 |
| Zoom on the two files both versions imported | 0 of 2 | 2 of 2 |
| Static GLB | Rejected | Imported, previewed and zoomed |
| Rigged GLB | Omitted texture and alpha | Loaded the texture and used sample coverage for alpha |
| Resume after one six-frame chunk | 1 chunk reused, 12 frames decoded | 1 chunk reused, 12 frames decoded |

The zoom checks required a successful edit. On the new build, the rendered result also differed from its original on all three files. Separate material tests measured colors and visible areas for opaque, masked and blended surfaces.

We also rendered five unchanged frames of a legacy scene with each executable at 640 × 360 and eight samples. Each comparison found zero changed pixels across all four channels. The legacy scene is outside this package. The included tests generate their own assets.

## Reproduce the public checks

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B Tests\suite.py
& $py -B Tests\suite.py --video
& $py -B Tests\benchmark.py --width 1920 --samples 24
```

Use the second command when the optional video tools are installed. To repeat the suite on software, set `$env:SOMA_DEVICE='warp'`. Set the variable to `'hardware'` afterwards.

| Test group | Checks |
|---|---|
| `register` | Studio source hashes and six compiled shader programs |
| `native_checks` | Multiple render targets, depth comparisons and lens samples |
| `optics` | Volume lighting at 320 depths, focus and invalid inputs |
| `expression_native` | All 16 expression channels in both native programs |
| `expression_agent` | Edits, revisions and unchanged parent tracks |
| `import_materials` | Model conversion, rendered maps, alpha, motion and rejected inputs |
| `camera_import` | Eight Studio controls, framing and image comparison with FFmpeg absent |
| `acceptance` | Native PNG versus raw pixels, three imports, video preflight, MCP tool discovery and a returned preview. The video option adds the resume test. |

## Measure an export

Use [the export job](../Jobs/export.json) in a new output folder to avoid reusing chunks. The request renders and checks 96 frames at 1920 x 1080, 24 samples per frame and 24 frames per second. Read the elapsed time in the response field `wall_ms`. It excludes installation, model preparation and Python startup.

The benchmark command measures drawing and synchronization only. It runs two warm-up draws and three measured draws at each of four frames. It excludes loading, video encoding and PNG writes. Do not use these draw times as full movie export times.

No test here establishes a general speed or image-quality advantage over another renderer. An independent Windows installation, other graphics processors, long projects and untrusted input handling need further testing.
