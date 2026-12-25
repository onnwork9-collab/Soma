# Working on Soma

Start with [a source build](Docs/Build.md). Keep changes small enough to check on one model. Add a test that shows the change. Give the model, frame numbers, image size, sample count and device when you report an image difference.

Run `.\.venv\Scripts\python.exe -B Tests\suite.py`. Add `--video` for an export change. For timing changes, keep the same scene, settings, GPU, driver and cache state in both runs. Separate drawing time from export time.

Use files that you can share under MIT. Do not include private models, downloaded footage, local Python environments, credentials or test exports. Discuss any new license obligations with the maintainer before adding a dependency.

## Release checklist

1. Check the native product version, Python version records, documentation, license, file lists and third-party notices.
2. Build from a new extraction. Compare both executable hashes with a second build using the same compiler. Compare at least one native PNG with its raw frame.
3. Run the suite in hardware and WARP modes. Include a fresh environment, a test without FFmpeg and an interrupted video export.
4. Review the files in both archives. Verify the SHA-256 manifests and links. Test an import, an edit, a comparison and a saved movie from the extracted Windows archive.
5. Before a general Windows binary release, sign and timestamp both programs. Check the actual signed archive on a clean Windows installation. Include lower-memory hardware and each graphics processor family that the release claims to support.
6. Publish the source, corresponding checksums, known limitations and any reviewed binaries through a channel controlled by the publisher.

For private reports, see [Safe use](SECURITY.md).
