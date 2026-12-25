"""Match Studio bytecode against installed shaders, including local compiler builds."""
from functools import lru_cache
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
STAGES = {
    "stageVS": "vertex", "shadowVS": "vertex", "stagePS": "pixel",
    "quadVS": "quad", "addPS": "pixel", "filmPS": "pixel",
}
SOURCES = ("Tools/studio.hlsl", "Tools/direction.hlsl", "Player/compile.py")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs():
    return {p: digest(ROOT/p) for p in SOURCES}


@lru_cache(maxsize=2)
def _compile(key):
    """Compile only installed programs. Neither filenames nor code come from a scene."""
    with tempfile.TemporaryDirectory(prefix="soma-studio-") as tmp:
        folder = Path(tmp)
        scene = folder/"programs.scene"
        scene.write_text("".join(f"program {stage} {fn} GPU/{fn}.cso\n"
                                 for fn,stage in STAGES.items()), encoding="ascii")
        args = [sys.executable, "-I", "-B", ROOT/"Player/compile.py", scene, ROOT/"Tools/studio.hlsl"]
        try:
            result = subprocess.run(args, cwd=folder, capture_output=True, timeout=60)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("The local Studio shader check timed out.") from exc
        if result.returncode:
            details = result.stderr.decode("utf8", "replace")[-500:]
            raise ValueError("The local Studio shader check failed. " + details)
        if dict(key) != inputs():
            raise ValueError("The installed Studio sources changed during compilation.")
        return {fn: digest(folder/"GPU"/(fn+".cso")) for fn in STAGES}


def local_programs(sources):
    if not isinstance(sources,dict) or sources.keys()!=set(SOURCES):
        raise ValueError("Missing Studio source fingerprints. Rebuild the camera profiles.")
    if sources != inputs():
        raise ValueError("The installed Studio sources changed. Rebuild the approved camera profiles.")
    return _compile(tuple(sorted(sources.items()))).copy()


def registration():
    code = (ROOT/"Tools/studio.hlsl").read_text(encoding="utf8")
    required = ('#include "direction.hlsl"','syPan(','syRotateSlope(','syKey(','syFill(','syGrade(')
    if any(needle not in code for needle in required):
        raise ValueError("The Studio shader must use the native camera and lighting controls.")
    sources = inputs()
    return dict(original=local_programs(sources), adjusted={}, track="camera",
                native_controls=True, sources=sources)
