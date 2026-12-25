"""Encode GLB materials for the native studio shader.

The vertex layout remains 12 floats. Dye RGB holds linear vertex color and W
holds 4 + material index + 0.25 + 0.5 * vertex alpha. This reserves W < 4
for legacy, guide and floor geometry. See studio.hlsl for the matching reader.
"""
import math
import struct

import cv2
import numpy as np

EXTENSIONS = {'KHR_materials_unlit', 'KHR_texture_transform', 'KHR_materials_emissive_strength'}
_WRAP = {10497: 0, 33071: 1, 33648: 2}  # Repeat, clamp, mirrored repeat
_BORDER = 8  # The shader can read up to three mip levels below the source.
_MAX_AREA = 32 * 1024**2


def _need(ok, message):
    if not ok:
        raise ValueError('glTF material: ' + message)


def _item(items, i, kind):
    _need(type(i) is int and 0 <= i < len(items), f'Invalid {kind} index {i!r}.')
    return items[i]


def _vector(values, n, low=0., high=1.):
    v = np.asarray(values, float)
    _need(v.shape == (n,) and np.isfinite(v).all() and v.min() >= low and v.max() <= high,
          f'Expected {n} values between {low} and {high}.')
    return v.tolist()


def _size(data, mime):
    # Check dimensions before asking the codec to allocate an image.
    if mime == 'image/png' and len(data) >= 33 and data[:16] == b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR':
        return struct.unpack_from('>II', data, 16)
    if mime == 'image/jpeg' and data[:2] == b'\xff\xd8':
        p = 2
        while p + 4 <= len(data) and data[p] == 255:
            p += 1
            if data[p] == 255:
                continue
            marker, length = struct.unpack_from('>BH', data, p)
            if length < 2 or p + length + 1 > len(data) or marker in (0xda, 0xd9):
                break
            if marker in (0xc0, 0xc1, 0xc2) and length >= 8:
                height, width = struct.unpack_from('>HH', data, p+4)
                return width, height
            p += length+1
    raise ValueError('glTF material: Expected a valid embedded PNG or JPEG.')


def _source(g, index):
    image = _item(g.doc.get('images', []), index, 'image')
    _need('uri' not in image and 'bufferView' in image, 'Embed PNG or JPEG images in GLB buffer views.')
    view = _item(g.doc['bufferViews'], image['bufferView'], 'image buffer view')
    start, size = view.get('byteOffset', 0), view['byteLength']
    _need(view['buffer'] == 0 and 'byteStride' not in view and type(start) is int and type(size) is int
          and 0 <= start < start+size <= len(g.data) and size <= 128 * 1024**2, 'Invalid image buffer view.')
    data = g.data[start:start+size]
    width, height = _size(data, image.get('mimeType'))
    _need(0 < min(width, height) and max(width, height) <= 8192 and width*height <= 4096**2,
          'Reduce each image to at most 16 megapixels and 8192 pixels on either side.')
    return width, height, data


def _decode(image):
    w, h, data = image
    try:
        a = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error as exc:
        raise ValueError('glTF material: Cannot decode embedded image.') from exc
    _need(a is not None and a.shape[:2] == (h, w), 'Image dimensions disagree with header or decode failed.')
    if a.dtype == np.uint16:
        a = (a >> 8).astype(np.uint8)
    if a.ndim == 2:
        a = cv2.cvtColor(a, cv2.COLOR_GRAY2BGRA)
    if a.shape[2] == 3:
        a = cv2.cvtColor(a, cv2.COLOR_BGR2BGRA)
    _need(a.dtype == np.uint8 and a.shape == (h, w, 4), 'Unsupported color format.')
    return a


def _layout(images):
    # Round the padded sizes to mip texel boundaries. Pick the smallest shelf
    # layout from several widths. The image itself is never rescaled.
    align = lambda n: ((n+7)//8+2)*8
    boxes = [(align(im[0]), align(im[1]), key) for key, im in images.items()]
    if not boxes:
        return 1, 1, {}
    boxes.sort(key=lambda b: (-b[1], -b[0]))
    best = None
    for limit in [1024, 2048, 4096, 6144, 8192, 12288, 16384]:
        if max(b[0] for b in boxes) > limit:
            continue
        x = y = row = width = 0
        placements = {}
        for w, h, key in boxes:
            if x + w > limit:
                x, y, row = 0, y+row, 0
            placements[key] = (x+_BORDER, y+_BORDER)
            row = max(row, h)
            x += w
            width = max(width, x)
        height = row+y
        if height <= 16384 and (best is None or width*height < best[0]*best[1]):
            best = width, height, placements
    _need(best and best[0]*best[1] <= _MAX_AREA, 'Reduce texture size. The padded atlas exceeds 32 megapixels.')
    return best


def _border_indices(n, mode):
    x = np.arange(-_BORDER, n+_BORDER)
    if mode == 0:
        return x % n
    if mode == 1:
        return np.clip(x, 0, n-1)
    phase = x % (2*n)
    return np.minimum(phase, 2*n-1-phase)


class Materials:
    def __init__(self, g, notes):
        self.g = g
        self.notes = notes
        self.used = {}
        self.images = {}
        self.rows = []
        self.alpha = False
        self.pixels = 0
        missing = set(g.doc.get('extensionsUsed', [])) - EXTENSIONS
        if missing:
            notes.add('Ignored optional extensions: ' + ', '.join(sorted(missing)) + '.')

    def _map(self, info, coords):
        if info is None:
            return None, [0]*4, [0]*4
        doc = self.g.doc
        tex = _item(doc.get('textures', []), info['index'], 'texture')
        sampler = _item(doc['samplers'], tex['sampler'], 'sampler') if 'sampler' in tex else {}
        wraps = [_WRAP.get(sampler.get(k, 10497)) for k in ('wrapS', 'wrapT')]
        _need(None not in wraps, 'Unexpected texture wrap mode.')
        if sampler.get('magFilter') == 9728 or sampler.get('minFilter') in (9728, 9984, 9986):
            self.notes.add('The studio uses linear filtering for all texture maps.')
        source = tex.get('source')
        _need(type(source) is int, 'Each texture needs a PNG or JPEG source.')
        key = (source, *wraps)
        if key not in self.images:
            image = _source(self.g, source)
            self.pixels += image[0]*image[1]
            _need(self.pixels <= _MAX_AREA and len(self.images) < 1024, 'Too many images for the texture atlas.')
            self.images[key] = image
        transform = info.get('extensions', {}).get('KHR_texture_transform', {})
        uv = transform.get('texCoord', info.get('texCoord', 0))
        _need(type(uv) is int and 0 <= uv <= 255, 'Invalid texture coordinate set.')
        coords.add(uv)
        sx, sy = _vector(transform.get('scale', [1, 1]), 2, -1e6, 1e6)
        tx, ty = _vector(transform.get('offset', [0, 0]), 2, -1e6, 1e6)
        a = float(transform.get('rotation', 0))
        _need(math.isfinite(a), 'Invalid texture rotation.')
        c, s = math.cos(a), math.sin(a)
        return key, [c*sx, -s*sy, s*sx, c*sy], [tx, ty, *wraps]

    def add(self, index):
        mat = _item(self.g.doc.get('materials', []), index, 'material') if index is not None else {}
        if index in self.used:
            return self.used[index]
        _need(len(self.rows) < 4096, 'Use at most 4096 materials.')
        pbr = mat.get('pbrMetallicRoughness', {})
        ext = mat.get('extensions', {})
        base = _vector(pbr.get('baseColorFactor', [1, 1, 1, 1]), 4)
        rough, metal = _vector([pbr.get('roughnessFactor', 1), pbr.get('metallicFactor', 1)], 2)
        mode = mat.get('alphaMode', 'OPAQUE')
        _need(mode in ('OPAQUE', 'MASK', 'BLEND'), 'Expected OPAQUE, MASK or BLEND alpha mode.')
        alpha = ('OPAQUE', 'MASK', 'BLEND').index(mode)
        self.alpha |= bool(alpha)
        if alpha == 2:
            self.notes.add('BLEND uses stochastic sample coverage. Increase sample count to reduce grain.')
        cutoff, strength = _vector([mat.get('alphaCutoff', .5),
                                    ext.get('KHR_materials_emissive_strength', {}).get('emissiveStrength', 1.)], 2, 0, 10000)
        emissive = _vector(mat.get('emissiveFactor', [0, 0, 0]), 3)
        normal, = _vector([mat.get('normalTexture', {}).get('scale', 1)], 1, -1e4, 1e4)
        occlusion, = _vector([mat.get('occlusionTexture', {}).get('strength', 1)], 1)
        double = mat.get('doubleSided', False)
        _need(type(double) is bool, 'doubleSided must be true or false.')
        settings = [base, [rough, metal, alpha, cutoff], [*emissive, strength],
                    [normal, occlusion, int('KHR_materials_unlit' in ext), int(double)]]
        coords = set()
        maps = [self._map(info, coords) for info in (
            pbr.get('baseColorTexture'), pbr.get('metallicRoughnessTexture'),
            mat.get('normalTexture'), mat.get('occlusionTexture'), mat.get('emissiveTexture'))]
        _need(len(coords) <= 1, 'Use one shared UV set per material. Texture transforms may differ.')
        self.used[index] = len(self.rows), next(iter(coords), None)
        self.rows.append((settings, maps))
        return self.used[index]

    def write(self, folder):
        w, h, positions = _layout(self.images)
        atlas = np.full((h, w, 4), 255, np.uint8)
        rects = {None: [0]*4}
        for key, image in self.images.items():
            x, y = positions[key]
            width, height = image[:2]
            b = _BORDER
            xs = _border_indices(width, key[1])
            ys = _border_indices(height, key[2])
            atlas[y-b:y+height+b, x-b:x+width+b] = _decode(image)[np.ix_(ys, xs)]
            rects[key] = [x/w, y/h, width/w, height/h]
        # Four scalar rows and five three-row texture records, 19 float4s total.
        rows = []
        for settings, maps in self.rows:
            rows.extend(settings)
            for key, matrix, params in maps:
                rows.extend([rects[key], matrix, params])
        ok, encoded = cv2.imencode('.png', atlas, [cv2.IMWRITE_PNG_COMPRESSION, 2])
        _need(ok, 'Could not encode the atlas.')
        with (folder/'atlas.png').open('xb') as f:
            f.write(encoded)
        with (folder/'materials.f32').open('xb') as f:
            f.write(np.asarray(rows, '<f4').tobytes())
        return dict(count=len(self.rows), images=len(self.images), atlas=[w, h], alpha=self.alpha)
