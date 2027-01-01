"""Local Y-up geometry for Soma Studio. Each corner holds XYZ, a unit normal and UV.

The caller transforms and assigns a material to the complete mesh. Angles start
at +Z and increase toward +X around the Y axis. UVs use an upward V coordinate.
"""
from array import array
from math import ceil, cos, isfinite, pi
import os
from pathlib import Path, PureWindowsPath
import numpy as np


MAX_TRIANGLES = 1_000_000


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(f"{name} must be a finite number")
    try:
        n = float(value)
    except OverflowError:
        raise ValueError(f"{name} out of range") from None
    if not isfinite(n) or abs(n) > 1e15:
        raise ValueError(f"{name} out of range")
    return n


def _positive(value, name):
    n = _number(value, name)
    if n <= 0:
        raise ValueError(f"{name} must be positive")
    return n


def _size(obj, length):
    size = obj.get("size", [1] * length)
    if not isinstance(size, (tuple, list)) or len(size) != length:
        raise ValueError(f"size needs {length} dimensions")
    return np.array([_positive(s, "size") for s in size])


def _bevel(obj, limit):
    b = _number(obj.get("bevel", 0), "bevel")
    if not 0 <= b <= limit:
        raise ValueError(f"bevel must be between 0 and {limit}")
    return b


def _budget(count):
    if count > MAX_TRIANGLES:
        raise ValueError(f"Object exceeds the {MAX_TRIANGLES} triangle limit")


def _unit(v):
    length = np.linalg.norm(v, axis=-1, keepdims=True)
    if np.any(length == 0) or not np.isfinite(length).all():
        raise ValueError("Undefined normal")
    return v / length


def _grid(g):
    """Connect pairs of adjacent rows. Cross the column and row tangents."""
    out = np.empty((g.shape[0]-1, g.shape[1]-1, 2, 3, 8), dtype=np.float32)
    out[:, :, 0, 0] = out[:, :, 1, 0] = g[:-1, :-1]
    out[:, :, 0, 2] = out[:, :, 1, 1] = g[1:, 1:]
    out[:, :, 0, 1] = g[:-1, 1:]
    out[:, :, 1, 2] = g[1:, :-1]
    return out.reshape(-1, 3, 8)


def _box(obj, segments):
    half = _size(obj, 3) / 2
    b = _bevel(obj, half.min())
    core = half - b
    # Project the grid onto a rounded cuboid. Sample both halves of each
    # fillet at equal angles. Adjacent faces share the same seam vertices.
    arc = np.tan(np.linspace(0, pi / 4, ceil(segments / 8) + 1))
    arc[-1] = 1
    axes = []
    for r, h in zip(core, half):
        q = r + b * arc
        q[-1] = h
        axes.append(np.unique(np.r_[-q, q]))
    pieces = []
    for face in range(3):
        u, v = (face + 1) % 3, (face + 2) % 3
        for sign in (-1, 1):
            g = np.zeros((len(axes[v]), len(axes[u]), 8))
            g[..., face] = sign * half[face]
            g[..., u] = sign * axes[u]
            g[..., v] = axes[v][:, None]
            if b:
                c = np.clip(g[..., :3], -core, core)
                g[..., 3:6] = _unit(g[..., :3] - c)
                g[..., :3] = c + b * g[..., 3:6]
            else:
                g[..., 3 + face] = sign
            g[..., 6] = .5 + .5 * sign * g[..., u] / half[u]
            g[..., 7] = .5 + .5 * g[..., v] / half[v]
            pieces.append(_grid(g))
    return np.concatenate(pieces)


def _plane(obj):
    x, z = _size(obj, 2) / 2
    g = np.zeros((2, 2, 8))
    g[..., 0] = [-x, x]
    g[..., 2] = [[z], [-z]]
    g[..., 4] = 1
    g[..., 6] = [0, 1]
    g[..., 7] = [[0], [1]]
    return _grid(g)


def _circle(n):
    u = np.linspace(0., 1., n+1)
    s, c = np.sin(2*pi*u), np.cos(2*pi*u)
    s[-1], c[-1] = 0., 1.
    return u, s, c


def _revolve(r, y, nr, ny, n):
    """Turn (radius, y) rows into rings, preserving creases and the UV seam."""
    _budget((len(r) - 1) * 2 * n)
    lengths = np.r_[0, np.cumsum(np.hypot(np.diff(r), np.diff(y)))]
    u, x, z = _circle(n)
    g = np.empty((len(r), n+1, 8), dtype=np.float32)
    g[..., 0] = r[:, None] * x
    g[..., 1] = y[:, None]
    g[..., 2] = r[:, None] * z
    g[..., 3] = nr[:, None] * x
    g[..., 4] = ny[:, None]
    g[..., 5] = nr[:, None] * z
    g[..., 6] = u
    g[..., 7] = (lengths / lengths[-1])[:, None]
    return _grid(g)


def _lathe(obj, n):
    path = obj.get("profile")
    if not isinstance(path, (tuple, list)) or len(path) < 2:
        raise ValueError("profile requires at least two [radius, y] pairs")
    _budget((len(path) - 1) * 2 * n)
    points = []
    for p in path:
        if not isinstance(p, (tuple, list)) or len(p) != 2:
            raise ValueError("Expected a [radius, y] pair in profile")
        r, y = (_number(j, "profile") for j in p)
        if r < 0:
            raise ValueError("profile radius must be nonnegative")
        points.append((r, y))
    p = np.asarray(points)
    delta = np.diff(p, axis=0)
    if np.any((delta == 0).all(axis=1)):
        raise ValueError("Remove duplicate adjacent profile points")
    normals = _unit(delta[:, ::-1] * [1, -1])
    # Duplicate only the rings at sharp turns. For a closed section, use the
    # tangent of the last edge before the first point and vice versa.
    closed = np.array_equal(p[0], p[-1])
    if closed and len(p) < 4:
        raise ValueError("A closed profile needs three distinct points")
    left = np.vstack((normals[-1 if closed else 0], normals))
    right = np.vstack((normals, normals[0 if closed else -1]))
    hard = (left * right).sum(axis=1) <= cos(pi/4) + 1e-10
    rows = []
    for i, (r, y) in enumerate(p):
        if hard[i]:
            if i > 0:
                rows.append((r, y, *left[i]))
            if i < len(p)-1:
                rows.append((r, y, *right[i]))
        else:
            rows.append((r, y, *(left[i]+right[i])))
    rows = np.asarray(rows)
    rows[:, 2:] = _unit(rows[:, 2:])
    return _revolve(*rows.T, n)


def _cap(r, y, sign, n):
    _, x, z = _circle(n)
    rim = np.zeros((n+1, 8), dtype=np.float32)
    rim[:, 0], rim[:, 1], rim[:, 2] = x*r, y, z*r
    rim[:, 4] = sign
    rim[:, 6], rim[:, 7] = .5+.5*x, .5-.5*sign*z
    tris = np.empty((n, 3, 8), dtype=np.float32)
    tris[:, 0] = [0, y, 0, 0, sign, 0, .5, .5]
    tris[:, 1], tris[:, 2] = rim[:-1], rim[1:]
    return tris if sign > 0 else tris[:, ::-1]


def _cylinder(obj, radius, n):
    h = _positive(obj.get("height", 1), "height") / 2
    b = _bevel(obj, min(h, radius))
    if b:
        angle = np.linspace(0, pi/2, ceil(n/4)+1)
        a = np.r_[-angle[::-1], angle]
        nr, ny = np.cos(a), np.sin(a)
        nr[[0, -1]] = 0
        r = radius - b + b * nr
        y = np.copysign(h - b, a) + b * ny
    else:
        r, y = np.array([radius, radius]), np.array([-h, h])
        nr, ny = np.ones(2), np.zeros(2)
    faces = [_revolve(r, y, nr, ny, n)]
    if b < radius:
        faces.extend(_cap(radius-b, s*h, s, n) for s in (-1, 1))
    return np.concatenate(faces)


def _round(obj, shape, n):
    radius = _positive(obj.get("radius", .5), "radius")
    if shape == "cylinder":
        return _cylinder(obj, radius, n)
    rings = max(3, ceil(n/2))
    if shape == "sphere":
        # Even subdivisions include the equator.
        a = np.linspace(-pi/2, pi/2, rings + rings % 2 + 1)
        nr, ny = np.cos(a), np.sin(a)
        nr[[0, -1]] = 0
        return _revolve(radius*nr, radius*ny, nr, ny, n)
    tube = _positive(obj.get("tube", .125), "tube")
    if tube >= radius:
        raise ValueError("torus tube must be less than radius")
    _, ny, nr = _circle(rings)
    return _revolve(radius+tube*nr, tube*ny, nr, ny, n)


def _areas(tris):
    p = tris[:, :, :3].astype(np.float64)
    return np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])


def _obj_file(name, root):
    if not isinstance(name, str) or not name or "\0" in name or ":" in name:
        raise ValueError("Use a relative OBJ file name")
    path = PureWindowsPath(name)
    if (path.anchor or (os.path.isreserved(str(path)) if hasattr(os.path,'isreserved') else path.is_reserved()) or path.suffix.lower() != ".obj"
            or ".." in path.parts):
        raise ValueError("Use an OBJ file inside the project")
    try:
        directory = root.resolve(strict=True)
        file = directory.joinpath(*path.parts).resolve(strict=True)
        if not file.is_relative_to(directory) or not file.is_file():
            raise ValueError("OBJ file is outside the project or is not a file")
        if file.stat().st_size > 128 * 1024**2:
            raise ValueError("OBJ exceeds 128 MiB")
        return file
    except (OSError, RuntimeError) as ex:
        raise ValueError(f"Cannot open OBJ file {name!r}") from ex


def _index(token, count):
    i = int(token)
    if not i or i > count or i < -count:
        raise ValueError("Invalid OBJ vertex, UV or normal index")
    return i - 1 if i > 0 else count + i


def _corner(token, nv, nt, nn):
    fields = token.split("/")
    if len(fields) > 3:
        raise ValueError("Bad face corner")
    v, t, n = fields + [""] * (3-len(fields))
    return (_index(v, nv), _index(t, nt) if t else -1, _index(n, nn) if n else -1)


def _cross2(a, b):
    return a[..., 0]*b[..., 1] - a[..., 1]*b[..., 0]


def _triangulate(face, vertices):
    """Triangulate a simple polygon in its dominant plane. Keep corner attributes."""
    if len(face) == 3:
        yield tuple(face)
        return
    p = np.asarray([vertices[i*3:i*3+3] for i, _, _ in face])
    p -= p[0]
    axis = np.argmax(np.abs(np.cross(p, np.roll(p, -1, axis=0)).sum(axis=0)))
    q = np.delete(p, axis, axis=1)
    nxt = np.roll(q, -1, axis=0)
    sign = np.sign(_cross2(q, nxt).sum())
    if sign == 0:
        raise ValueError("Degenerate or self-intersecting polygon")
    turn = sign * _cross2(q - np.roll(q, 1, axis=0), nxt-q)
    if (turn >= 0).all():
        for i in range(1, len(face)-1):
            yield face[0], face[i], face[i+1]
        return
    # Clip ears for concave polygons. A triangle fan can cross a concavity.
    active = list(range(len(q)))
    while len(active) > 3:
        points = q[active]
        for k, i in enumerate(active):
            j, h = active[k-1], active[(k+1) % len(active)]
            a, b, c = q[j], q[i], q[h]
            if sign * _cross2(b-a, c-a) <= 0:
                continue
            inside = ((sign * _cross2(b-a, points-a) >= 0) &
                      (sign * _cross2(c-b, points-b) >= 0) &
                      (sign * _cross2(a-c, points-c) >= 0))
            inside[[k-1, k, (k+1) % len(active)]] = False
            if not inside.any():
                yield face[j], face[i], face[h]
                del active[k]
                break
        else:
            raise ValueError("Cannot triangulate OBJ face")
    yield tuple(face[i] for i in active)


def _read_obj(file):
    positions, texcoords, normals = array("d"), array("d"), array("d")
    indices, groups = array("i"), array("i")
    group = 0
    # OBJ source is geometry only. Never resolve mtllib, usemtl or other
    # references. The scene assigns the material.
    with file.open("r", encoding="utf-8-sig", errors="replace") as source:
        for line, raw in enumerate(source, start=1):
            try:
                if len(raw) > 262144:
                    raise ValueError("OBJ line too long")
                tokens = raw.partition("#")[0].split()
                if not tokens:
                    continue
                op, args = tokens[0], tokens[1:]
                if op in ("v", "vt", "vn"):
                    dest, count = {"v": (positions, 3), "vt": (texcoords, 2),
                                   "vn": (normals, 3)}[op]
                    if len(dest) >= 3*MAX_TRIANGLES*count:
                        raise ValueError("Too many OBJ coordinates")
                    if op == "vt" and len(args) == 1:
                        args.append("0")
                    if len(args) < count:
                        raise ValueError("Missing OBJ coordinate")
                    data = [_number(float(j), op) for j in args[:count]]
                    if op == "vn" and not any(data):
                        raise ValueError("Zero OBJ normal")
                    dest.extend(data)
                elif op == "s":
                    if len(args) != 1:
                        raise ValueError("Expected one OBJ smoothing group")
                    g = args[0].lower()
                    group = 0 if g == "off" else 1 if g == "on" else int(g)
                    if not 0 <= group < 2**31:
                        raise ValueError("Invalid OBJ smoothing group")
                elif op == "f":
                    if not 3 <= len(args) <= 1024:
                        raise ValueError("Use 3 to 1024 corners per face")
                    counts = len(positions)//3, len(texcoords)//2, len(normals)//3
                    face = [_corner(token, *counts) for token in args]
                    if len(face) > 3 and face[0] == face[-1]:
                        face.pop()
                    _budget(len(groups) + len(face) - 2)
                    for a, b, c in _triangulate(face, positions):
                        indices.extend(a+b+c)
                        groups.append(group)
            except (ValueError, OverflowError) as ex:
                raise ValueError(f"{file.name} line {line}: {ex}") from ex
    if not groups:
        raise ValueError("OBJ has no faces")
    return (np.asarray(positions).reshape(-1, 3), np.asarray(texcoords).reshape(-1, 2),
            np.asarray(normals).reshape(-1, 3), np.asarray(indices).reshape(-1, 3, 3),
            np.asarray(groups))


def _obj(name, root):
    vertex, uv, normal, refs, groups = _read_obj(_obj_file(name, root))
    tris = np.zeros((len(refs), 3, 8), dtype=np.float32)
    vi, ti, ni = (refs[:, :, i] for i in range(3))
    tris[..., :3] = vertex[vi]
    if len(uv):
        valid = ti >= 0
        tris[..., 6:][valid] = uv[ti[valid]]
    # Missing normals use the face direction unless the author specified a
    # smoothing group. Weight adjacent faces by area within that group.
    area = _areas(tris)
    face = area / np.maximum(np.linalg.norm(area, axis=1, keepdims=True), 1e-100)
    tris[..., 3:6] = face[:, None, :]
    smooth = groups > 0
    if smooth.any() and (ni[smooth] < 0).any():
        key = groups[smooth, None].astype(np.int64)*len(vertex) + vi[smooth]
        unique, slot = np.unique(key.ravel(), return_inverse=True)
        acc = np.zeros((len(unique), 3))
        np.add.at(acc, slot.reshape(-1, 3), area[smooth, None, :])
        lengths = np.linalg.norm(acc, axis=1, keepdims=True)
        avg = acc / np.maximum(lengths, 1e-100)
        blended = avg[slot].reshape(-1, 3, 3)
        tris[smooth, :, 3:6] = np.where((blended != 0).any(axis=2, keepdims=True),
                                         blended, face[smooth, None, :])
    if len(normal):
        valid = ni >= 0
        tris[..., 3:6][valid] = _unit(normal)[ni[valid]]
    return tris


def make(obj: dict, root: Path) -> np.ndarray:
    """Build a local mesh as contiguous float32 triangles of shape (N, 3, 8)."""
    if not isinstance(obj, dict):
        raise ValueError("Expected an object with a shape")
    shape = obj.get("shape")
    n = obj.get("segments", 48)
    if not isinstance(n, (int, np.integer)) or not 3 <= n <= 512:
        raise ValueError("segments must be an integer from 3 to 512")
    n = int(n)
    if shape == "plane":
        tris = _plane(obj)
    elif shape == "box":
        tris = _box(obj, n)
    elif shape == "lathe":
        tris = _lathe(obj, n)
    elif shape in ("sphere", "cylinder", "torus"):
        tris = _round(obj, shape, n)
    elif shape == "mesh":
        tris = _obj(obj.get("file"), Path(root))
    else:
        raise ValueError(f"Unknown shape {shape!r}")
    _budget(len(tris))
    if not np.isfinite(tris).all():
        raise ValueError("Nonfinite mesh data")
    # Rings at a pole, duplicate crease rings and some OBJ files can contain
    # zero-area faces. Test the float32 positions that the renderer will read.
    keep = np.empty(len(tris), dtype=bool)
    for base in range(0, len(tris), 65536):
        part = slice(base, base+65536)
        keep[part] = (_areas(tris[part]) != 0).any(axis=1)
    if not keep.any():
        raise ValueError("Mesh has no triangles with positive area")
    if not keep.all():
        tris = tris[keep]
    return np.ascontiguousarray(tris)
