"""Build the Windows x64 Studio command package without network access."""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile


ROOT = Path(__file__).resolve().parents[1]
NAME = "neuronn_soma_studio"
VERSION = "3.0.0b23"
TAG = "py3-none-win_amd64"
BASE = f"{NAME}-{VERSION}"
INFO = BASE + ".dist-info"
RECORD = INFO + "/RECORD"


def package_sources():
    """Select the files that the standalone Studio command needs."""
    for name in (
        "soma23.py", "flight_movie.py", "Agent/evidence.py", "Agent/Install23.md",
        "Player/compile.py", "Native/Soma.exe", "Player/LICENSE", "LICENSE",
    ):
        yield ROOT / name
    for directory, suffixes in (
        ("Agent/Studio", {".py"}),
        ("Player/Studio", {".hlsl", ".hlsli", ".cso", ".json", ".hdr", ".exr", ".png", ".jpg", ".jpeg"}),
        ("Notices", {".txt", ".md"}),
    ):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and path.suffix.lower() in suffixes:
                yield path


def packaged_source(rel: str, data: bytes) -> bytes:
    if not rel.endswith(".py"):
        return data
    source = data.decode("utf-8-sig")
    # Source checkout modules use top-level imports. Qualify those references
    # in the installed files so a second package named Agent cannot interfere.
    source = re.sub(
        r"(?m)^([ \t]*from[ \t]+)(?=Agent\b|flight_movie\b|soma23\b)",
        lambda match: match[1] + NAME + ".", source,
    )
    if rel == "Player/compile.py":
        # The full kit has a Flight-only entry point. Studio always builds
        # main.scene directly and never imports the full Flight installation.
        first = source.find("# Scene to Soma calls this compiler")
        last = source.find("os.chdir(scene.parent)", first)
        if 0 <= first < last and "import soma21" in source[first:last]:
            source = source[:first] + source[last:]
    compile(source, rel, "exec")
    return source.encode("utf-8")


def contents() -> dict[str, bytes]:
    files = {
        NAME + "/__init__.py": f'__version__ = "{VERSION}"\n'.encode(),
        NAME + "/__main__.py": b'from .soma23 import main\n\nif __name__ == "__main__":\n    main()\n',
        NAME + "/Agent/__init__.py": b"",
        NAME + "/Agent/Studio/__init__.py": b"",
    }
    for path in package_sources():
        if not path.resolve(strict=True).is_relative_to(ROOT):
            raise ValueError(f"Unexpected external input {path.name}")
        rel = path.relative_to(ROOT).as_posix()
        files[NAME + "/" + rel] = packaged_source(rel, path.read_bytes())
    for rel in ("Player/Studio/Studio.hlsl", "Player/Studio/Rays.hlsl",
                "Player/Studio/Surface.hlsl", "Agent/Studio/compiler.py",
                "Agent/Studio/mapsets.py", "Agent/Studio/quality.py",
                "Agent/Studio/geometry.py", "Agent/Studio/materials.py"):
        if NAME + "/" + rel not in files:
            raise ValueError("Missing runtime file " + rel)
    exe = files[NAME + "/Native/Soma.exe"]
    pe = int.from_bytes(exe[60:64], "little")
    if exe[:2] != b"MZ" or exe[pe:pe+6] != b"PE\x00\x00\x64\x86":
        raise ValueError("Expected the Windows AMD64 renderer")
    files[INFO + "/METADATA"] = f"""Metadata-Version: 2.1
Name: neuronn-soma-studio
Version: {VERSION}
Summary: Neuronn Soma Studio native renderer for agent workflows
Author: Neuronn
License: MIT
Requires-Python: >=3.11
Requires-Dist: numpy>=1.24
Requires-Dist: Pillow>=9.2
Provides-Extra: hdr
Requires-Dist: opencv-python>=4.8; extra == "hdr"
Description-Content-Type: text/markdown

""".encode() + files[NAME + "/Agent/Install23.md"]
    files[INFO + "/WHEEL"] = f"""Wheel-Version: 1.0
Generator: Neuronn-Soma-Studio
Root-Is-Purelib: false
Tag: {TAG}
""".encode()
    files[INFO + "/entry_points.txt"] = (
        f"[console_scripts]\nsoma-studio = {NAME}.soma23:main\n"
    ).encode()
    files[INFO + "/LICENSE"] = files[NAME + "/LICENSE"]
    return files


def record_hash(data):
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def build(out):
    files = contents()
    rows = io.StringIO(newline="")
    writer = csv.writer(rows, lineterminator="\n")
    for path, data in sorted(files.items()):
        writer.writerow((path, record_hash(data), len(data)))
    writer.writerow((RECORD, "", ""))
    files[RECORD] = rows.getvalue().encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as wheel:
        for path, data in files.items():
            info = zipfile.ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if path.endswith(".exe") else 0o100644) << 16
            wheel.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=7)
    with zipfile.ZipFile(stream) as wheel:
        if set(wheel.namelist()) != set(files) or wheel.testzip() is not None:
            raise ValueError("The wheel content check failed")
        for path, digest, size in csv.reader(io.StringIO(wheel.read(RECORD).decode())):
            if path != RECORD:
                data = wheel.read(path)
                if len(data) != int(size) or record_hash(data) != digest:
                    raise ValueError("The wheel file check failed for " + path)
    out.mkdir(parents=True, exist_ok=True)
    dst = out / f"{BASE}-{TAG}.whl"
    raw = stream.getvalue()
    if dst.exists():
        if dst.read_bytes() != raw:
            raise FileExistsError("Use a new output folder for a different build")
    else:
        with dst.open("xb") as f:
            f.write(raw)
    return dict(file=dst.name, bytes=len(raw), files=len(files),
                sha256=hashlib.sha256(raw).hexdigest(), verified=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "Delivery")
    print(json.dumps(build(parser.parse_args().out)))
