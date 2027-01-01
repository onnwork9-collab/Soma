"""Pack one aligned texture set per distinct combination, up to a 4 by 4 grid."""
from pathlib import Path
from math import isqrt
from PIL import Image
from .materials import _texture

# Matching masks in Player/Studio/Surface.hlsl.
KEYS = ("texture", "normal_map", "roughness_map", "metallic_map", "ao_map")
MAX_MAPSETS = 16
TILE = 1024


def _read(root, name, mode):
    # Validate both the field and the final target of a symbolic link or junction.
    src = (root / _texture(name)).resolve(strict=True)
    if not src.is_relative_to(root) or not src.is_file():
        raise ValueError("Map must resolve to a file in the project folder")
    with Image.open(src) as im:
        if im.width * im.height > 32000000:
            raise ValueError("Map exceeds 32 million pixels")
        if mode == "L" and (im.mode.startswith("I;16") or
                            (im.mode == "I" and im.format == "PNG")):
            # Pillow's default integer conversion to L saturates values above 255.
            import numpy as np
            data = np.asarray(im, dtype=np.float32)
            im = Image.fromarray(np.clip(np.rint(data / 257.), 0, 255).astype("uint8"))
        return im.convert(mode).resize((TILE, TILE), Image.Resampling.LANCZOS)


def pack(records, root, out):
    """Return [tile, grid width, flags, reserved] for each resolved record."""
    root = Path(root).resolve(strict=True)
    out = Path(out)
    unique = {}
    rows = []
    for rec in records:
        key = tuple(_texture(rec.get(k)) for k in KEYS)
        flags = sum(1 << i for i, path in enumerate(key) if path)
        tile = unique.setdefault(key, len(unique)) if flags else -1
        if len(unique) > MAX_MAPSETS:
            raise ValueError("Use at most 16 distinct material map sets")
        rows.append((tile, flags))
    cols = isqrt(len(unique) - 1) + 1 if unique else 1
    edge = cols * TILE if unique else 2
    color = Image.new("RGB", (edge, edge), "white")
    normal = Image.new("RGB", (edge, edge), (128, 128, 255))
    orm = Image.new("RGB", (edge, edge), (255, 255, 0))
    for (albedo, normals, roughness, metal, ao), tile in unique.items():
        at = ((tile % cols) * TILE, (tile // cols) * TILE)
        if albedo:
            color.paste(_read(root, albedo, "RGB"), at)
        if normals:
            normal.paste(_read(root, normals, "RGB"), at)
        if ao or roughness or metal:
            channels = [_read(root, name, "L") if name else Image.new("L", (TILE, TILE), default)
                        for name, default in ((ao, 255), (roughness, 255), (metal, 0))]
            orm.paste(Image.merge("RGB", channels), at)
    out.mkdir(parents=True, exist_ok=True)
    for atlas, name in ((color, "atlas.png"), (normal, "normal.png"), (orm, "orm.png")):
        atlas.save(out / name, compress_level=2)
    return [[float(tile), float(cols), float(flags), 0.] for tile, flags in rows]

