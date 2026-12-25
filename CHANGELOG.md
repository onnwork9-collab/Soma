# Changes in 3.0.0-beta.1

Neuronn publishes Soma under the MIT License, including its native C++ source.

## Update an earlier installation

Extract Soma into a fresh folder. The new executables are `Soma.exe` and `SomaAgent.exe`. Python scripts use `import soma`. Environment variables start with `SOMA_`. Regenerate your client configuration with `agent.py config`. The MCP server key is `soma` and tool names start with `soma_`. Existing JSON operation names are unchanged.

## Changes from 2.3

- Native PNG snapshots and device reports now work from the command line. The Windows program can also use the WARP software renderer.
- Studio imports now accept camera and lighting edits. The compiler check uses the source and compiled shader hashes.
- GLB import now accepts static meshes, rigid motion and one shared skeleton. It reads embedded textures and transparency. OBJ import reads vertex colors.
- PNG comparisons no longer require FFmpeg. A JSON job that needs video checks the encoder before it starts.
- The installer checks the three Python packages against fixed SHA-256 values. The source and Windows packages contain per-file manifests.
- The editable Aurora example includes the model, its generator and three jobs. Prior film assets are outside this release.

## Known limits

The supported test target is Windows x64. Current hardware measurements cover one NVIDIA computer. Tests on a second Windows installation, on lower-memory devices and on AMD or Intel hardware remain open.

Only trusted local inputs are in scope. The importer has file and format checks. It has no operating-system sandbox. See [safe use](SECURITY.md).

The Studio shader has a fixed light model. Sampled transparency can show grain. Studio has no lens blur, facial rig generation or hair simulation. See [the list of import limits](Docs/Agent.md).

A scene made with an earlier shader profile can still need its original camera adapter. Reimport the model for Studio edits. Use a new output folder when you change versions.
