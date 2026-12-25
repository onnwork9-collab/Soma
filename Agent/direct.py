"""Apply direction changes to a private copy of a supported native Soma scene.

Each adjustment is relative to the current camera and light tracks. The
caller owns publication of the take. This module never edits a base scene.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import tempfile

import numpy as np

from Agent.look import studio


LOOK = Path(__file__).resolve().parent / "look"
ROOT = LOOK.parents[1]
_CHANNELS = {
    "tilt_x": (-1.,1.,0., "Add horizontal focus-plane slope. Positive moves sharp focus nearer at frame right."),
    "tilt_y": (-1.,1.,0., "Add vertical focus-plane slope. Positive moves sharp focus nearer at frame top."),
    "zoom": (.2, 5., 1., "Focal length multiplier. Values above 1 move the frame edges inward."),
    "pan_x": (-1., 1., 0., "Horizontal lens shift. Positive values move the subject right, in frame widths."),
    "pan_y": (-1., 1., 0., "Vertical lens shift. Positive values move the subject down, in frame heights."),
    "aperture": (0., 4., 1., "Lens radius multiplier. Zero removes lens blur."),
    "focus": (-4., 4., 0., "Add this many model units to the focus distance. The distance must stay positive."),
    "exposure": (-5., 5., 0., "Scene exposure in stops before tone mapping. One stop doubles the input light."),
    "key": (0., 4., 1., "Main light intensity multiplier."),
    "fill": (0., 4., 1., "Fill and indirect light intensity multiplier."),
    "warmth": (-1., 1., 0., "Red and blue balance. Positive values add warmth."),
    "key_yaw": (-180., 180., 0., "Rotate the main light about the vertical axis in degrees."),
}
_MAX_KEYS = 512
# Slot numbers refer to rows of 48 little-endian floats, not bytes.
_EXTRA = {"pan_x": 28, "pan_y": 29, "exposure": 30, "warmth": 31,
          "key": 32, "fill": 33, "key_yaw": 34}
_FOCUS_MIN = {"bird": .35, "workshop": .04, "trout": .022}
_SHOTS = {"shoal": .04, "breach": .035, "dusk": .043, "festival": .32, "pelagic": .018}
_FOCUS_MIN.update(_SHOTS)
_CATALOG = json.loads((LOOK / "index.json").read_text(encoding="utf8"))


def _fields(kind=None):
    return {
        name: {"type": "number", "minimum": lo, "maximum": hi,
               "default": neutral, "description": text}
        for name, (lo, hi, neutral, text) in _CHANNELS.items()
        if (kind != "studio" or name not in ("focus", "aperture"))
        and (kind in (None, "pelagic") or name not in ("tilt_x","tilt_y"))
        and (kind not in _SHOTS or name not in ("key", "fill", "key_yaw"))
    }


def schema():
    """Return the scene-independent schema. profile() gives scene-specific limits."""
    available = {name for kind in _CATALOG for name in _fields(kind)}
    controls = {k: v for k,v in _fields().items() if k in available}
    points = {k: {a: b for a, b in prop.items() if a != "default"}
              for k, prop in controls.items()}
    return {
        "type": "object", "additionalProperties": False,
        "description": "Relative direction edits. Check available controls with inspect. Studio imports lack lens blur.",
        "properties": {
            **controls,
            "keyframes": {
                "type": "array", "minItems": 1, "maxItems": _MAX_KEYS,
                "description": ("Ascending scene frames. Each channel interpolates linearly. "
                                "Top-level values set the first scene frame unless keyed there. End values hold."),
                "items": {"type": "object", "additionalProperties": False,
                          "minProperties": 2, "required": ["frame"],
                          "properties": {"frame": {"type": "integer", "minimum": 0}, **points}}
            }
        }
    }


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _layout(folder):
    """Admit only tested shader and buffer layouts, independent of scene names."""
    folder = Path(folder).resolve()
    if (folder / "main.scene").is_symlink():
        raise ValueError("Use a local scene file.")
    content = (folder / "main.scene").read_text(encoding="utf-8-sig")
    tokens = [line.split() for line in content.splitlines() if line.strip()]
    ranges = [t for t in tokens if t[0] == "range"]
    if len(ranges) != 1 or len(ranges[0]) != 3:
        raise ValueError("Need one native frame range.")
    first, last = map(int, ranges[0][1:])
    if not 0 <= first <= last < 500000:
        raise ValueError("Invalid scene frame range.")
    tracks = [t for t in tokens if t[0] == "track"]
    if tracks not in ([["track", "camera", "camera.dat"]], [["track", "lens", "camera.dat"]]):
        raise ValueError("This camera layout has no direction adapter.")
    track = folder / "camera.dat"
    if track.is_symlink() or track.stat().st_size != 576 * (last - first + 1):
        raise ValueError("Expected three 48-float poses per frame in a local camera.dat file.")
    shutters = [t for t in tokens if t[0] == "shutter"]
    if len(shutters) > 1 or (shutters and len(shutters[0]) != 2):
        raise ValueError("Invalid shutter declaration.")
    shutter = float(shutters[0][1]) if shutters else .5
    if not 0 <= shutter <= 1:
        raise ValueError("Shutter must be between zero and one frame.")
    programs = {}
    for row in tokens:
        if row[0] != "program":
            continue
        if len(row) != 4 or row[3] != f"GPU/{row[2]}.cso" or row[2] in programs:
            raise ValueError("This program layout has no direction adapter.")
        programs[row[2]] = row[1]
    names = programs.keys()
    for kind, forms in _CATALOG.items():
        if names != forms["original"].keys():
            continue
        if kind == "studio" and programs != studio.STAGES:
            raise ValueError("The Studio shader stages differ from the camera profile.")
        if tracks[0][1] != forms.get("track", "camera"):
            raise ValueError("The camera binding differs from this profile.")
        gpu = folder / "GPU"
        if gpu.resolve() != gpu:
            raise ValueError("Use a local GPU folder for the private take.")
        paths = {fn: gpu / (fn + ".cso") for fn in names}
        if any(p.is_symlink() or p.stat().st_size > 4 * 1024 * 1024 for p in paths.values()):
            raise ValueError("Expected local shader bytecode.")
        loaded = {fn: _digest(path) for fn, path in paths.items()}
        if loaded == forms["original"]:
            return kind, first, last, shutter, bool(forms.get("native_controls"))
        # Imports compile on the target PC. Windows compiler versions can emit
        # different bytes for the same shader. Check all six against a trusted
        # local build. Never compile a scene's own HLSL to recognize its layout.
        if kind == "studio" and forms.get("native_controls"):
            if loaded == studio.local_programs(forms.get("sources")):
                return kind, first, last, shutter, True
        if loaded == {**forms["original"], **forms["adjusted"]}:
            return kind, first, last, shutter, True
        raise ValueError("The material differs from the installed adapter. Rebuild the adapter for this shader.")
    raise ValueError("No direction adapter exists for these shader programs.")


def profile(folder):
    """Describe available direction controls without starting a GPU process."""
    try:
        kind, first, last, shutter, enabled = _layout(folder)
    except (ValueError, OSError) as error:
        return {"supported": False, "kind": "unknown", "controls": {}, "reason": str(error)}
    result = {"supported": True, "kind": kind, "first": first, "last": last,
              "shutter": shutter, "controls": _fields(kind), "adjusted_shaders": enabled,
              "keyframes": {"first": first, "last": last, "maxItems": min(_MAX_KEYS, last-first+1),
                            "interpolation": "linear", "units": "scene frames"}}
    if kind in _FOCUS_MIN:
        result["minimum_focus_distance"] = _FOCUS_MIN[kind]
    return result


def _validate_values(data, kind):
    for key, value in data.items():
        if key not in _fields(kind):
            raise ValueError(f"Unsupported {kind} direction control {key!r}.")
        lo, hi = _CHANNELS[key][:2]
        if type(value) not in (float, int) or not lo <= value <= hi or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number from {lo:g} to {hi:g}.")


def _curves(changes, kind, first, last, shutter):
    if not isinstance(changes, dict):
        raise ValueError("Direction edits must be an object.")
    flat = {k: v for k, v in changes.items() if k != "keyframes"}
    _validate_values(flat, kind)
    keys = changes.get("keyframes", [])
    if "keyframes" in changes and (not isinstance(keys, list) or not 1 <= len(keys) <= _MAX_KEYS):
        raise ValueError(f"Supply one to {_MAX_KEYS} keyframes.")
    # A flat value is an optional key at the first frame. An explicit key there wins.
    curves = {k: {first: v} for k, v in flat.items()}
    previous = first - 1
    for point in keys:
        if not isinstance(point, dict) or len(point) < 2 or "frame" not in point:
            raise ValueError("Each keyframe needs a frame number and a direction value.")
        frame = point["frame"]
        if type(frame) is not int or not previous < frame <= last:
            raise ValueError(f"Keyframe indices must increase and stay within {first} to {last}.")
        previous = frame
        values = {k: v for k, v in point.items() if k != "frame"}
        _validate_values(values, kind)
        for key, value in values.items():
            curves.setdefault(key, {})[frame] = value
    times = np.arange(first, last+1)[:, None] + shutter * np.array([-.5, 0., .5])
    out = {}
    for key, control in curves.items():
        if any(v != _CHANNELS[key][2] for v in control.values()):
            out[key] = np.interp(times, list(control), list(control.values()))
    return out


def _plan(folder, changes):
    if not isinstance(changes, dict):
        raise ValueError("Direction edits must be an object.")
    if not changes:
        return None
    try:
        kind, first, last, shutter, active = _layout(folder)
        row = np.fromfile(Path(folder) / "camera.dat", dtype="<f4").reshape(last-first+1, 3, 48)
    except OSError as error:
        raise ValueError(f"Cannot read the direction inputs. {error}") from error
    curves = _curves(changes, kind, first, last, shutter)
    if not np.isfinite(row).all():
        raise ValueError("The camera track has a nonfinite value.")
    if not active and np.any(row[:, :, 28:36]):
        raise ValueError("This scene already uses reserved direction rows.")
    if not curves:
        return None
    zoom = curves.get("zoom", 1.)
    focal_slot, lens_slot = (3, 7)
    row[:, :, focal_slot] *= zoom
    if kind in _FOCUS_MIN:
        row[:, :, lens_slot] *= curves.get("aperture", 1.)
        row[:, :, 15] += curves.get("focus", 0.)
        if np.min(row[:, :, 15]) <= _FOCUS_MIN[kind]:
            raise ValueError(f"Focus must stay beyond the {_FOCUS_MIN[kind]:g} near plane.")
    if kind=="pelagic":
        row[:,:,11]+=curves.get("tilt_x",0.)
        row[:,:,16]+=curves.get("tilt_y",0.)
        slope=np.linalg.norm(row[:,:,[11,16]],axis=2)
        if np.max(slope)>3. or np.any(row[:,:,15]-slope*row[:,:,7]<=.018):
            raise ValueError("Keep the focus plane beyond every point on the lens.")
    for name, slot in _EXTRA.items():
        if kind in _SHOTS and slot >= 32:
            continue
        value = curves.get(name, _CHANNELS[name][2])
        channel = row[:, :, slot]
        if name in ("pan_x", "pan_y"):
            channel[:] = zoom * channel + value
        elif name in ("key", "fill"):
            channel[:] = (1. + channel) * value - 1.
        else:
            channel += value
    # Bound cumulative adjustments as well as each individual request.
    if (not np.isfinite(row).all() or np.min(row[:, :, focal_slot]) < 1.e-4 or np.max(row[:, :, focal_slot]) > 10000.
            or (kind in _FOCUS_MIN and np.max(row[:, :, lens_slot]) > 20.)
            or np.max(np.abs(row[:, :, 28:30])) > 8.
            or np.max(np.abs(row[:, :, 30:32])) > 12.
            or np.max(row[:, :, 32:34]) > 63.):
        raise ValueError("The cumulative lens or light change is too large. Start from an earlier take.")
    overlay = not active and any(name in curves for name in _EXTRA)
    return kind, row, curves, overlay


def validate(folder, changes):
    """Check all values and the resulting camera poses without writing files."""
    _plan(folder, changes)


def _replace(path, data):
    # A take can share a hard link with its source. Never truncate that link.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        scratch = Path(out.name)
        out.write(data)
    try:
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def apply(folder, changes):
    """Apply an edit to a private take. Publish only after successful return."""
    folder = Path(folder).resolve()
    if folder.is_relative_to(ROOT / "Scenes"):
        raise ValueError("Direction edits require a private take outside the supplied Scenes folder.")
    plan = _plan(folder, changes)
    if plan is None:
        return {"changed": False, "controls": [], "keyframes": 0}
    kind, row, curves, overlay = plan
    programs = {}
    if overlay:
        for fn, digest in _CATALOG[kind]["adjusted"].items():
            src = LOOK / kind / (fn + ".cso")
            code = src.read_bytes()
            if hashlib.sha256(code).hexdigest() != digest:
                raise ValueError(f"Invalid {kind} direction shader {src.name}.")
            programs[fn] = code
    for fn, code in programs.items():
        _replace(folder / "GPU" / (fn + ".cso"), code)
    _replace(folder / "camera.dat", row.tobytes())
    return {"changed": True, "kind": kind, "controls": sorted(curves),
            "keyframes": len(changes.get("keyframes", [])), "shaders_installed": len(programs)}
