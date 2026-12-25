"""Import a glTF 2 binary with rigid meshes or one shared skin into Soma."""
from pathlib import Path
import argparse
import json
import re
import struct
import warnings

import numpy as np
from scipy.spatial.transform import Rotation, Slerp

if __package__:
    from .materials import EXTENSIONS, Materials
else:
    from materials import EXTENSIONS, Materials

_DTYPE = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
_WIDTH = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def _check(condition, reason):
    if not condition:
        raise ValueError('glTF import: ' + reason)


def _at(seq, i, label):
    _check(type(i) is int and 0 <= i < len(seq), f'Invalid {label} index {i!r}.')
    return seq[i]


class _GLB:
    def __init__(self, src):
        with Path(src).open('rb') as f:
            size = f.seek(0, 2)
            f.seek(0)
            _check(28 <= size <= 512 * 1024**2, 'Expected a GLB file up to 512 MiB.')
            magic, version, total = struct.unpack('<4sII', f.read(12))
            _check((magic, version, total) == (b'glTF', 2, size), 'Invalid GLB 2 header.')
            chunks = []
            while f.tell() < size:
                _check(len(chunks) < 2, 'Expected only JSON and BIN chunks.')
                _check(size - f.tell() >= 8, 'Truncated chunk header.')
                n, kind = struct.unpack('<I4s', f.read(8))
                _check(n % 4 == 0 and n <= size - f.tell(), 'Invalid chunk size.')
                chunks.append((kind, f.read(n)))
            _check([k for k, _ in chunks] == [b'JSON', b'BIN\0'], 'Expected one JSON chunk and one embedded BIN chunk.')
        doc = self.doc = json.loads(chunks[0][1].decode('utf-8'))
        _check(isinstance(doc, dict), 'The JSON chunk must contain an object.')
        _check(doc.get('asset', {}).get('version') == '2.0', 'Expected glTF version 2.0.')
        unsupported = set(doc.get('extensionsRequired', [])) - EXTENSIONS
        _check(not unsupported, 'Unsupported required extension(s): ' + ', '.join(sorted(unsupported)) + '.')
        _check(len(doc.get('buffers', [])) == 1 and 'uri' not in doc['buffers'][0], 'Use one embedded buffer.')
        size = doc['buffers'][0]['byteLength']
        _check(type(size) is int and 0 < size and 0 <= len(chunks[1][1]) - size <= 3, 'Buffer length mismatch.')
        self.data = memoryview(chunks[1][1])[:size]

    def read(self, index, types, components=None):
        a = _at(self.doc['accessors'], index, 'accessor')
        _check('sparse' not in a and 'bufferView' in a, 'Export dense accessors.')
        view = _at(self.doc['bufferViews'], a['bufferView'], 'buffer view')
        _check(view['buffer'] == 0 and 'EXT_meshopt_compression' not in view.get('extensions', {}),
               'Only uncompressed embedded views are supported.')
        kind, component, rows = a['type'], a['componentType'], a['count']
        _check(kind in types and component in _DTYPE and (components is None or component in components),
               f'Unexpected format in accessor {index}.')
        width, dtype = _WIDTH[kind], np.dtype(_DTYPE[component])
        pitch = view.get('byteStride', width * dtype.itemsize)
        begin, rel, length = view.get('byteOffset', 0), a.get('byteOffset', 0), view['byteLength']
        _check(all(type(x) is int for x in (rows,pitch,begin,rel,length)) and
               0 < rows <= 12000000 and width*dtype.itemsize <= pitch <= 252 and pitch % dtype.itemsize == 0,
               f'Invalid count or stride in accessor {index}.')
        _check(min(begin, rel) >= 0 and begin+length <= len(self.data) and
               rel+(rows-1)*pitch+width*dtype.itemsize <= length, f'Accessor {index} exceeds its view.')
        raw = np.ndarray((rows, width), dtype=dtype, buffer=self.data, offset=begin+rel,
                         strides=(pitch, dtype.itemsize))
        if a.get('normalized'):
            _check(component in (5120, 5121, 5122, 5123), 'Only integer attributes can be normalized.')
            return np.maximum(-1., raw.astype(np.float32) / np.iinfo(dtype).max)
        _check(np.isfinite(raw).all(), f'Nonfinite values in accessor {index}.')
        return raw

    def vec(self, index, kind):
        return self.read(index, [kind], [5126]).astype(np.float64)


def _transform(node):
    if 'matrix' in node:
        _check(not set(node).intersection(('translation', 'rotation', 'scale')), 'A matrix cannot also specify TRS.')
        m = np.array(node['matrix'], dtype=float).reshape(4, 4).T
    else:
        m = np.eye(4)
        m[:3, :3] = Rotation.from_quat(node.get('rotation', [0, 0, 0, 1])).as_matrix() * node.get('scale', [1, 1, 1])
        m[:3, 3] = node.get('translation', [0, 0, 0])
    _check(np.isfinite(m).all() and np.allclose(m[3], [0, 0, 0, 1]) and abs(np.linalg.det(m[:3, :3])) > 1e-14,
           'Invalid or singular node transform.')
    return m


def _hierarchy(g):
    doc = g.doc
    nodes = doc['nodes']
    _check(0 < len(nodes) <= 100000, 'Use a scene with 1 to 100000 nodes.')
    parent = {}
    for i, node in enumerate(nodes):
        for child in node.get('children', []):
            _at(nodes, child, 'child')
            _check(child not in parent, 'A node has multiple parents.')
            parent[child] = i
    roots = _at(doc['scenes'], doc.get('scene', 0), 'scene')['nodes'] if 'scenes' in doc else [
        i for i in range(len(nodes)) if i not in parent]
    world, active = {}, list(reversed(roots))
    while active:
        i = active.pop()
        node = _at(nodes, i, 'node')
        _check(i not in world and (i not in parent or parent[i] in world), 'Invalid scene hierarchy.')
        world[i] = world.get(parent.get(i), np.eye(4)) @ _transform(node)
        active.extend(reversed(node.get('children', [])))
    meshes = [i for i in world if 'mesh' in nodes[i]]
    _check(meshes, 'The active scene must contain a mesh.')
    skins = {nodes[i]['skin'] for i in meshes if 'skin' in nodes[i]}
    _check(len(skins) <= 1, 'Export one shared skin at a time.')
    skin = _at(doc['skins'], next(iter(skins)), 'skin') if skins else {}
    slots = skin['joints'] if skins else []
    _check((not skins or 1 <= len(slots) <= 256) and len(set(slots)) == len(slots) and set(slots) <= set(world),
           'Expected 1 to 256 distinct skin joints in the active scene.')
    # Rigid mesh nodes use one full-strength joint. The vertices already have
    # their world transforms, so a static scene can share a single anchor.
    static = [i for i in meshes if 'skin' not in nodes[i]]
    anchor = {i: i for i in static}
    if not doc.get('animations') and not slots and len(static) > 256:
        anchor = dict.fromkeys(static, static[0])
    joint_nodes = set(slots).union(anchor.values())
    _check(len(joint_nodes) <= 256, 'Use at most 256 joints and rigid mesh nodes in the animated scene.')
    # Native joint numbers must always follow their parents.
    order = [i for i in world if i in joint_nodes]
    rigid = {i: order.index(anchor[i]) for i in static}
    remap = np.array([order.index(i) for i in slots], np.uint8)
    joint_parent, names, rig = {}, {}, []
    for i in order:
        p = parent.get(i)
        while p is not None and p not in joint_nodes:
            p = parent.get(p)
        joint_parent[i] = p
        fallback_name = f'node_{i}' if i in rigid else f'joint_{i}'
        base = re.sub(r'[^A-Za-z0-9_-]+', '_', nodes[i].get('name', '')).strip('_')[:44] or fallback_name
        if base[0].isdigit():
            base = 'bone_' + base
        name = base
        k = 1
        while name in names.values():
            k += 1
            name = f'{base}_{k}'
        names[i] = name
    for i in order:
        pivot = world[i][:3, 3]
        children = [world[j][:3, 3] for j in order if joint_parent[j] == i]
        p = joint_parent[i]
        fallback = .6*(pivot-world[p][:3, 3]) if p is not None else np.zeros(3)
        if np.linalg.norm(fallback) < 1e-8:
            fallback = .1*world[i][:3, 1]
        tip = next((x for x in children if np.linalg.norm(x-pivot) > 1e-8), pivot+fallback)
        rig.append(dict(name=names[i], parent=names.get(p), pivot=pivot.tolist(), tip=tip.tolist()))
    binds = {i: world[i] for i in static}
    if slots:
        inv = (g.vec(skin['inverseBindMatrices'], 'MAT4').reshape(-1, 4, 4).transpose(0, 2, 1)
               if 'inverseBindMatrices' in skin else np.tile(np.eye(4), (len(slots), 1, 1)))
        _check(len(inv) == len(slots), 'Supply one inverse bind matrix per joint.')
        binding = np.stack([world[i] for i in slots]) @ inv
        _check(np.allclose(binding, binding[0], rtol=5e-5, atol=5e-5) and
               np.allclose(binding[0, 3], [0, 0, 0, 1]) and abs(np.linalg.det(binding[0, :3, :3])) > 1e-14,
               'The default pose does not match the inverse bind matrices. Export in the bind pose.')
        binds.update({i: binding[0] for i in meshes if i not in rigid})
    return meshes, binds, remap, rigid, rig, world, parent, joint_parent, names


def _mesh(g, meshes, binds, remap, rigid):
    doc = g.doc
    vertices, indices, joints, weights, notes = [], [], [], [], set()
    materials = Materials(g, notes)
    offset = index_total = 0
    for i in meshes:
        bind = binds[i]
        mesh = _at(doc['meshes'], doc['nodes'][i]['mesh'], 'mesh')
        for primitive in mesh['primitives']:
            _check(primitive.get('mode', 4) == 4 and not primitive.get('targets'), 'Use triangle meshes without morph targets.')
            a = primitive['attributes']
            _check('POSITION' in a, 'Expected a POSITION accessor.')
            _check(i in rigid or {'JOINTS_0', 'WEIGHTS_0'} <= a.keys(), 'Skin requires JOINTS_0 and WEIGHTS_0.')
            _check(not any(k.startswith(('JOINTS_', 'WEIGHTS_')) and k not in ('JOINTS_0', 'WEIGHTS_0') for k in a),
                   'Limit joint influences to four per vertex.')
            count = _at(doc['accessors'], a['POSITION'], 'position')['count']
            _check(type(count) is int and 3 <= count <= 3500000-offset, 'Mesh exceeds the native vertex limit.')
            xyz = g.vec(a['POSITION'], 'VEC3')
            tri = (g.read(primitive['indices'], ['SCALAR'], [5121, 5123, 5125]).ravel()
                   if 'indices' in primitive else np.arange(count))
            _check(len(tri) % 3 == 0 and tri.max() < count and np.issubdtype(tri.dtype, np.integer),
                   'Invalid triangle indices.')
            tri = tri.astype(np.int32).reshape(-1, 3)
            index_total += tri.size
            _check(offset+count <= 3500000 and index_total <= 12000000, 'Mesh exceeds the native vertex or index limit.')
            def attr(key, kinds, components):
                result = g.read(a[key], kinds, components)
                _check(len(result) == count, 'Attribute length mismatch for '+key+'.')
                if key in ('COLOR_0', 'WEIGHTS_0') or key.startswith('TEXCOORD_'):
                    _check(np.issubdtype(result.dtype, np.floating),
                           'Integer '+key+' requires a normalized accessor.')
                return result
            xyz = xyz @ bind[:3, :3].T + bind[:3, 3]
            if np.linalg.det(bind[:3, :3]) < 0:
                tri = tri[:, ::-1]
            if 'NORMAL' in a:
                norm = attr('NORMAL', ['VEC3'], [5126]) @ np.linalg.inv(bind[:3, :3])
            else:
                norm = np.zeros_like(xyz)
                v0, v1, v2 = xyz[tri].transpose(1, 0, 2)
                area = np.cross(v1-v0, v2-v0)
                for col in tri.T:
                    np.add.at(norm, col, area)
                notes.add('Rebuilt smooth normals for a primitive with no NORMAL accessor.')
            length = np.linalg.norm(norm, axis=1)
            norm[length <= 1e-14] = [0, 1, 0]
            norm /= np.linalg.norm(norm, axis=1)[:, None]
            packed_types = [5121, 5123, 5126]
            mat_id, coord = materials.add(primitive.get('material'))
            key = f'TEXCOORD_{coord or 0}'
            _check(coord is None or key in a, 'The material requires '+key+'.')
            uv = attr(key, ['VEC2'], packed_types) if key in a else np.zeros((count, 2))
            color = np.ones((count, 4), np.float32)
            if 'COLOR_0' in a:
                tint = attr('COLOR_0', ['VEC3', 'VEC4'], packed_types)
                _check(np.all((tint >= 0.) & (tint <= 1.)), 'COLOR_0 must be between zero and one.')
                color[:, :tint.shape[1]] = tint
            color[:, 3] = mat_id + 4.25 + .5*color[:, 3]
            v = np.hstack([xyz, norm, uv, color]).astype(np.float32)
            _check(np.isfinite(v).all(), 'Invalid vertex data.')
            if i in rigid:
                ids = np.zeros((count, 4), np.uint8)
                w = np.zeros((count, 4), np.float32)
                ids[:, 0] = rigid[i]
                w[:, 0] = 1.
            else:
                ids = attr('JOINTS_0', ['VEC4'], [5121, 5123])
                w = attr('WEIGHTS_0', ['VEC4'], packed_types).astype(np.float32)
                _check(np.issubdtype(ids.dtype, np.integer) and ids.max() < len(remap), 'Joint index outside skin.')
                _check((w >= 0).all() and (w <= 1).all() and (w.sum(axis=1) > 0).all(), 'Invalid or unbound skin weights.')
                ids = np.where(w > 0, remap[ids], 0).astype(np.uint8)
            vertices.append(v)
            indices.append(tri+offset)
            joints.append(ids)
            weights.append(w/w.sum(axis=1, keepdims=True))
            offset += count
    _check(bool(vertices), 'No triangles found.')
    arrays = dict(vertices=np.concatenate(vertices), indices=np.concatenate(indices),
                  joints=np.concatenate(joints), weights=np.concatenate(weights))
    return arrays, sorted(notes), materials

def _curve(g, sampler, kind):
    times = g.vec(sampler['input'], 'SCALAR')[:, 0]
    _check(times[0] >= 0 and np.all(np.diff(times) > 0), 'Key times must be nonnegative and increasing.')
    rotation = kind == 'rotation'
    mode = sampler.get('interpolation', 'LINEAR')
    _check(mode in ('LINEAR', 'STEP', 'CUBICSPLINE'), 'Unsupported interpolation mode.')
    vals = g.vec(sampler['output'], 'VEC4' if rotation else 'VEC3')
    _check(len(vals) == len(times)*(3 if mode == 'CUBICSPLINE' else 1), 'Key count mismatch.')
    if mode == 'CUBICSPLINE':
        vals = vals.reshape(len(times), 3, -1)
    slerp = Slerp(times, Rotation.from_quat(vals)) if len(times) > 1 and rotation and mode == 'LINEAR' else None
    def evaluate(t):
        t = np.clip(t, times[0], times[-1])
        if slerp is not None:
            return slerp(t).as_quat()
        left = np.searchsorted(times, t, side='right')-1
        if mode == 'STEP' or len(times) == 1:
            return vals[left, 1] if mode == 'CUBICSPLINE' else vals[left]
        left = np.minimum(left, len(times)-2)
        right = left+1
        interval = (times[right]-times[left])[:, None]
        a = (t-times[left])[:, None]/interval
        if mode == 'LINEAR':
            return vals[left]*(1-a)+vals[right]*a
        out = (1+2*a)*(1-a)**2*vals[left, 1] + (3-2*a)*a*a*vals[right, 1]
        out += interval*(a*(1-a)**2*vals[left, 2]+a*a*(a-1)*vals[right, 0])
        return out
    return float(times[-1]), evaluate


def _clip(g, animation, fps, world, parent, joint_parent, names):
    nodes = g.doc['nodes']
    anim = _at(g.doc['animations'], animation, 'animation')
    relevant = set()
    for i in names:
        while i is not None:
            relevant.add(i)
            i = parent.get(i)
    order = [i for i in world if i in relevant]
    curves, duration = {}, 0.
    for channel in anim['channels']:
        target = channel['target']
        i, path = target.get('node'), target['path']
        _check(i in relevant and path in ('translation', 'rotation', 'scale'),
               'Only joint and ancestor transforms can be animated. Remove other animation channels.')
        _check('matrix' not in nodes[i] and (i, path) not in curves, 'Invalid animation target or duplicate channel.')
        sampler = _at(anim['samplers'], channel['sampler'], 'sampler')
        end, evaluate = _curve(g, sampler, path)
        duration = max(end, duration)
        curves[i, path] = evaluate
    count = int(np.ceil(duration*fps-1e-5))+1
    _check(0 < count <= 500000 and count*len(names) <= 2000000, 'Clip is too long. Split it into shorter takes.')
    inv = {i: np.linalg.inv(world[i]) for i in names}
    samples = {i: [] for i in names}
    for start in range(0, count, 128):
        t = np.arange(start, min(start+128, count))/fps
        animated, delta = {}, {}
        for i in order:
            node = nodes[i]
            if 'matrix' in node:
                local = _transform(node)
            else:
                def at(key, default):
                    return curves[i, key](t) if (i, key) in curves else np.asarray(node.get(key, default))
                local = np.tile(np.eye(4), (len(t), 1, 1))
                local[:, :3, :3] = Rotation.from_quat(at('rotation', [0, 0, 0, 1])).as_matrix() * at('scale', [1, 1, 1])[..., None, :]
                local[:, :3, 3] = at('translation', [0, 0, 0])
            animated[i] = animated.get(parent.get(i), np.eye(4)) @ local
            if i not in names:
                continue
            # glTF skinning uses W(t) * inverseBind. The mesh already includes
            # B * inverseBind. Remove the parent delta before extracting angles.
            delta[i] = np.broadcast_to(animated[i] @ inv[i], (len(t), 4, 4))
            p = joint_parent[i]
            relative = np.linalg.inv(delta[p]) @ delta[i] if p is not None else delta[i]
            r = relative[:, :3, :3]
            _check(np.allclose(r.transpose(0, 2, 1) @ r, np.eye(3), atol=1.e-5) and
                   np.allclose(np.linalg.det(r), 1., atol=1.e-5),
                   'Animated scale, reflection or shear cannot be expressed by joint rotations and translations.')
            pivot = world[i][:3, 3]
            offset = relative[:, :3, 3]+r @ pivot-pivot
            with warnings.catch_warnings():
                warnings.filterwarnings('ignore', message='Gimbal lock detected.*')
                angles = Rotation.from_matrix(r).as_euler('xyz')
            samples[i].append(np.hstack([angles, offset]))
    tracks = {}
    for i, blocks in samples.items():
        x = np.concatenate(blocks)
        x[:, :3] = np.degrees(np.unwrap(x[:, :3], axis=0))
        _check(np.isfinite(x).all() and np.max(abs(x[:, :3])) <= 1.e5 and np.max(abs(x[:, 3:])) <= 1.e6,
               'Animation exceeds the Soma transform limits.')
        tracks[names[i]] = [[f, *row] for f, row in enumerate(x.round(8).tolist())]
    return dict(fps=fps, frames=count, tracks=tracks)


def import_glb(src, out_dir, *, animation=0, fps=24):
    """Convert embedded GLB data and one optional animation. Require new output names."""
    _check(type(fps) is int and 1 <= fps <= 120, 'Use an integer rate from 1 to 120.')
    dest = Path(out_dir)
    mesh_file = dest/'model.npz'
    rig_file = dest/'model.rig.json'
    motion_file = dest/'motion.clip.json'
    for path in (mesh_file, rig_file, motion_file, dest/'materials.f32', dest/'atlas.png'):
        if path.exists():
            raise FileExistsError(str(path)+' already exists. Choose another output folder.')
    try:
        g = _GLB(src)
        meshes, binds, remap, rigid, rig, world, parent, joint_parent, names = _hierarchy(g)
        arrays, notes, materials = _mesh(g, meshes, binds, remap, rigid)
        if g.doc.get('animations'):
            motion = _clip(g, animation, fps, world, parent, joint_parent, names)
        else:
            _check(animation == 0, 'The asset has no animation.')
            motion = None
    except (AttributeError, KeyError, IndexError, TypeError, OverflowError, RecursionError, struct.error,
            np.linalg.LinAlgError) as e:
        raise ValueError(f'Invalid GLB structure or transform ({e}).') from e
    dest.mkdir(parents=True, exist_ok=True)
    material_info = materials.write(dest)
    with mesh_file.open('xb') as f:
        np.savez_compressed(f, **arrays)
    with rig_file.open('x', encoding='utf8') as f:
        f.write(json.dumps(dict(joints=rig), indent=2, allow_nan=False)+'\n')
    if motion:
        with motion_file.open('x', encoding='utf8') as f:
            f.write(json.dumps(motion, separators=(',', ':'), allow_nan=False)+'\n')
    return dict(mesh=str(mesh_file), rig=str(rig_file), clip=str(motion_file) if motion else None,
                vertices=len(arrays['vertices']), triangles=len(arrays['indices']), joints=len(rig),
                frames=motion['frames'] if motion else 0, warnings=notes, materials=material_info)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('src', type=Path)
    ap.add_argument('out_dir', type=Path)
    ap.add_argument('--animation', type=int, default=0)
    ap.add_argument('--fps', type=int, default=24)
    args = ap.parse_args()
    print(json.dumps(import_glb(args.src, args.out_dir, animation=args.animation, fps=args.fps), indent=2))
