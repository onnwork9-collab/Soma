"""Build SomaVideo.exe on Windows with x64 MinGW-w64 GCC. No Python at runtime."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def build():
    compiler = shutil.which(os.environ.get("SOMA_CXX") or "g++.exe")
    if not compiler:
        raise SystemExit("Set SOMA_CXX to an x64 MinGW-w64 g++.exe or add it to PATH.")
    compiler = Path(compiler).resolve()
    res = compiler.with_name("windres.exe")
    env = dict(os.environ, PATH=str(compiler.parent) + os.pathsep + os.environ["PATH"],
               SOURCE_DATE_EPOCH="0")
    if not res.is_file() or not subprocess.check_output([compiler, "-dumpmachine"], env=env).startswith(b"x86_64-w64-mingw32"):
        raise SystemExit("Use windres.exe and x86_64-w64-mingw32 from the same installation.")
    output = HERE / "SomaVideo.exe"
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        work = Path(tmp).relative_to(HERE)
        obj, spec, exe = work / "metadata.o", work / "end.spec", work / output.name
        subprocess.run([res, "-i", "video.rc", "-O", "coff", "-o", obj],
                       check=True, cwd=HERE, env=env)
        (HERE / spec).write_text("*endfile:\ncrtend.o%s\n\n", encoding="ascii")
        subprocess.run([compiler, "-std=c++17", "-O3", "-static", "-s", "-municode",
                        "-Wl,--no-insert-timestamp", "-specs=" + str(spec),
                        "video.cpp", obj, "-o", exe, "-lmfuuid", "-lole32", "-luuid"],
                       check=True, cwd=HERE, env=env)
        (HERE / exe).replace(output)
    print(hashlib.sha256(output.read_bytes()).hexdigest(), output.name)


if __name__ == "__main__":
    build()
