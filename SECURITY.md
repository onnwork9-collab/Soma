# Safe use of the beta

Use this package for **trusted local projects**. A native scene can reference files and compiled GPU programs. A shader is executable code for the graphics device. Review the source and its dependencies before running a project. Use an ordinary Windows account and a separate writable folder for each project.

## Check a download

Compare the result below with the SHA-256 digest from a trusted release channel. Substitute the actual archive name. A hash detects a change when the expected value is trustworthy. A file list bundled with an archive cannot prove who supplied the archive.

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\Soma-3.0.0-beta.1-source.zip
```

After extraction, run `py -3.11 -B Setup\verify.py --strict` before installing or building. Later, omit `--strict` to allow extra files such as renders and the local Python environment.

An unsigned executable has no verified signing identity. The name in Windows file properties is product metadata. Do not disable Windows protections to run this beta. Review the [Microsoft guidance on app reputation](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation).

## Agent access

Use only trusted client configurations, tools and local input folders. The server speaks over standard input and output. Avoid exposing it through a public service. The client can receive file paths, model metadata and rendered previews. A connected client can transmit that information according to its own settings.

Do not put private assets, credentials or confidential logs in a public issue. Scan the contents of an archive before sharing it. Do not distribute your entire working directory.

## Reporting a security concern

Contact the distributor privately through the channel where you received the package. Include the package version, operating system, affected operation and a minimal description. Ask for a private transfer method before sending a test file. The beta has no independent security audit.
