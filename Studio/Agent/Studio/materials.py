"""Material descriptions for the native Studio surface program.

Call resolve("steel") or resolve({"preset": "steel", "roughness": 0.35}).
An empty object selects matte. Hex colours use sRGB. RGB arrays use linear
light. The preset values are artistic starting points. Object coordinates
set the scale of the procedural detail. Larger scale values give finer detail.
"""
import math
import os
from pathlib import PureWindowsPath
import re

__all__ = ["PRESETS", "resolve"]

_PATTERNS = ("none", "brushed", "stone", "wood", "fabric", "porcelain", "concrete", "leather")
_BOUNDS = {
    "metallic": (0., 1.),
    "roughness": (.025, 1.),
    "ior": (1., 2.5),
    "transmission": (0., 1.),
    "variation": (0., 1.),
    "coat": (0., 1.),
}
_MAP_KEYS = ("texture", "normal_map", "roughness_map", "metallic_map", "ao_map")
_KEYS = set(_BOUNDS) | {"color", "emission", "pattern", "scale", *_MAP_KEYS}


def _number(value, name, low, high):
    if (type(value) not in (int, float) or not low <= value <= high
            or not math.isfinite(value)):
        raise ValueError(f"Material {name} must be a finite number from {low} to {high}")
    return float(value)


def _linear(byte):
    value = byte / 255.
    return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4


def _rgb(value, name):
    if isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}", value):
        return [_linear(byte) for byte in bytes.fromhex(value[1:])]
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"Material {name} needs #RRGGBB or three linear RGB values")
    # Preserve bright emitters up to the finite half-float range.
    return [_number(item, name, 0., 65504. if name == "emission" else 1.)
            for item in value]


def _texture(path):
    if path is None:
        return None
    if (not isinstance(path, str) or re.search(r'[<>:"|?*\x00-\x1f]', path)
            or path != path.strip()):
        raise ValueError("Material texture needs a relative image file name")
    p = PureWindowsPath(path)
    if (p.anchor or not p.name or any(
            part == ".." or part.endswith((" ", ".")) or (os.path.isreserved(part) if hasattr(os.path,'isreserved') else PureWindowsPath(part).is_reserved())
            for part in p.parts)):
        raise ValueError("Material texture must stay inside the project folder")
    # The loader must also check the resolved path before opening the file.
    return p.as_posix()


def _normalize(record):
    out = {k: _number(record[k], k, *limits) for k, limits in _BOUNDS.items()}
    for k in ("color", "emission"):
        out[k] = _rgb(record[k], k)
    pattern = record["pattern"]
    if isinstance(pattern, str) and pattern in _PATTERNS:
        pattern = _PATTERNS.index(pattern)
    if type(pattern) is not int or not 0 <= pattern < len(_PATTERNS):
        raise ValueError("Material pattern must be 0 to 7 or one of " + ", ".join(_PATTERNS))
    out["pattern"] = pattern
    # The GPU consumes 32-bit floats and can flush subnormal values to zero.
    out["scale"] = _number(record["scale"], "scale", 2. ** -126, (2. - 2. ** -23) * 2. ** 127)
    for key in _MAP_KEYS:
        out[key] = _texture(record.get(key))
    return out


def _finish(color, roughness, *, metallic=0, ior=1.5, transmission=0, coat=0,
            pattern="none", scale=1, variation=0):
    return _normalize(dict(color=color, roughness=roughness, metallic=metallic,
                           ior=ior, transmission=transmission, coat=coat,
                           pattern=pattern, scale=scale, variation=variation,
                           emission=[0., 0., 0.], texture=None))


def _metal(color, roughness, variation=.08, scale=1):
    return _finish(color, roughness, metallic=1, pattern="brushed",
                   variation=variation, scale=scale)


# Reflective metals use the base colour for the specular tint. Dielectrics
# use it for the diffuse surface or the transmitted light.
PRESETS = {
    "matte": _finish("#B8B8B8", .72),
    "chalk": _finish("#E9E7DF", .91, pattern="stone", scale=8, variation=.05),
    "paint": _finish("#87312A", .31, coat=.58),
    "plastic": _finish("#42515F", .39, ior=1.49, coat=.1),
    "rubber": _finish("#28282B", .76, ior=1.48, pattern="stone", scale=9, variation=.035),
    "leather": _finish("#442A1D", .51, ior=1.47, pattern="leather", scale=1., variation=.29, coat=.11),
    "fabric": _finish("#597188", .84, pattern="fabric", scale=1.6, variation=.19),
    "carbon": _finish("#303339", .34, pattern="fabric", scale=1.1, variation=.17, coat=.52),
    "ceramic": _finish("#60958C", .27, pattern="porcelain", variation=.09, coat=.46),
    "porcelain": _finish("#ECE6DA", .18, pattern="porcelain", variation=.045, coat=.6),
    "stone": _finish("#8E8982", .68, pattern="stone", variation=.23),
    "concrete": _finish("#999894", .83, pattern="concrete", variation=.18),
    "marble": _finish("#DDD8CE", .25, pattern="stone", scale=.65, variation=.18, coat=.3),
    "obsidian": _finish("#292530", .12, ior=1.48, pattern="stone", variation=.08, coat=.25),
    "wood": _finish("#AE7951", .53, pattern="wood", variation=.21),
    "walnut": _finish("#70462E", .39, pattern="wood", scale=1.25, variation=.26, coat=.2),
    "oak": _finish("#BD9061", .46, pattern="wood", scale=.9, variation=.19, coat=.12),
    "glass": _finish("#F8FCFB", .035, ior=1.52, transmission=1),
    "frosted_glass": _finish("#F5FAF9", .29, ior=1.52, transmission=.96),
    "water": _finish("#E5F6FA", .042, ior=1.333, transmission=1),
    "metal": _metal("#D4D5D8", .29),
    "steel": _metal("#C1C4C8", .32, .13),
    "aluminum": _metal("#F5F5F6", .25, .10, 1.25),
    "gold": _metal("#FFDB91", .18, .045),
    "copper": _metal("#FAC9B1", .24, .075),
    "brass": _metal("#EBC77E", .27, .09),
    "bronze": _metal("#C99265", .34, .12),
    "titanium": _metal("#C4C0BC", .38, .1),
    "chrome": _finish("#C9CACB", .055, metallic=1),
    "silver": _finish("#FCFBF8", .135, metallic=1),
}


def resolve(spec):
    """Return a fresh linear material record. Reject unknown fields and presets."""
    if isinstance(spec, str):
        spec = {"preset": spec}
    if not isinstance(spec, dict):
        raise ValueError("Provide a material preset name or an object")
    unknown = spec.keys() - _KEYS - {"preset"}
    if unknown:
        raise ValueError("Unknown material fields " + ", ".join(sorted(map(str, unknown))))
    name = spec.get("preset", "matte")
    if not isinstance(name, str) or name not in PRESETS:
        raise ValueError(f"Unknown material preset {name!r}. Choose from " + ", ".join(PRESETS))
    return _normalize({**PRESETS[name], **spec})
