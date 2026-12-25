"""Build Aurora, an animated armillary sphere. Run with Python and NumPy."""
from pathlib import Path
import json
import struct
import numpy as np
from math import sin, cos, pi

TAU = pi * 2
X, Y, Z = np.eye(3)
O = np.zeros(3)
SPINDLE, DIAL, MERIDIAN, CARRIER, MOONS, PLANET = range(6)
MATERIALS = {
    # sRGB, roughness, metallic fraction
    "Gilt": ("f7b962", .236, .70),
    "Sunlight": ("ffe7a8", .195, .57),
    "Bronze": ("ac5428", .292, .70),
    "Midnight": ("13345a", .255, .31),
    "Basalt": ("111f2e", .361, .36),
    "Malachite": ("096d68", .245, .23),
    "Ice": ("58f8dd", .233, .11),
    "Moonstone": ("f8ebce", .246, .11),
    "Vermilion": ("f2532e", .191, .31),
    "Ocean": ("ffffff", .225, .19),
}


def unit(a):
    return a / np.maximum(1e-10, np.linalg.norm(a, axis=-1, keepdims=True))


def basis(axis):
    # Use a right-handed frame about the spindle.
    a = unit(axis)
    i = unit(np.cross(Y if abs(a[1]) < .94 else Z, a))
    return i, np.cross(a, i), a


def circles(n, arc=None):
    if arc is None:
        return np.arange(n) * TAU / n
    return np.linspace(*arc, n + 1)


def strip(rows, cols, closed=True):
    a = np.arange((rows - 1) * cols).reshape(-1, cols)
    b = np.roll(a, -1, axis=1)
    if not closed:
        a, b = a[:, :-1], b[:, :-1]
    return np.stack((a, b, a + cols, a + cols, b, b + cols), -1).reshape(-1, 3)


def linear(hex_color):
    srgb = np.array(list(bytes.fromhex(hex_color))) / 255
    return np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)


class Model:
    def __init__(self):
        self.blocks = {name: [] for name in MATERIALS}
        self.joint = SPINDLE

    def add(self, mat, p, n, triangles, tint=None):
        p, n = np.reshape(p, (-1, 3)), np.reshape(n, (-1, 3))
        tri = np.reshape(triangles, (-1, 3))
        a, b, c = p[tri].transpose(1, 0, 2)
        orientation = np.sum(np.cross(b - a, c - a) * n[tri].sum(axis=1), axis=1)
        valid = np.abs(orientation) > 1.e-13
        tri = tri[valid].copy()
        tri[orientation[valid] < 0] = tri[orientation[valid] < 0, ::-1]
        self.blocks[mat].append((p, unit(n), tri, self.joint, tint))

    def turn(self, mat, center, axis, profile, slices=72, arc=None):
        # Turn a radial profile about an arbitrary axis. Each profile corner
        # can have its own normal, including the narrow bevels on a metal rim.
        i, j, k = basis(axis)
        ang = circles(slices, arc)[:, None]
        r = np.cos(ang) * i + np.sin(ang) * j
        prof = np.array(profile, dtype=float)
        edge = unit(np.diff(prof, axis=0))
        normals = np.column_stack((edge[:, 1], -edge[:, 0]))
        surf = prof[:, None, 0:1] * r + prof[:, None, 1:2] * k + center
        surf = np.stack((surf[:-1], surf[1:]), axis=1)
        n = normals[:, None, 0:1] * r + normals[:, None, 1:2] * k
        n = np.repeat(n[:, None], 2, axis=1)
        tri = strip(2, len(r), arc is None)[None] + np.arange(len(prof)-1)[:, None, None] * (2 * len(r))
        self.add(mat, surf, n, tri)

    def torus(self, mat, center, axis, radius, size, slices=88, sides=8, arc=None):
        i, j, k = basis(axis)
        t = circles(slices, arc)[:, None]
        r = np.cos(t) * i + np.sin(t) * j
        s = np.linspace(0, TAU, sides+1)[:, None, None]
        n = np.cos(s) * r + np.sin(s) * k
        self.add(mat, center + radius * r + size * n, n, strip(len(s), len(t), arc is None))

    def band(self, mat, center, axis, radius, width, thickness, bevel, slices=112, arc=None):
        w, h, d = width / 2, thickness / 2, bevel
        profile = [(radius + x, z) for x, z in (
            (w-d, -h), (w, -h+d), (w, h-d), (w-d, h), (-w+d, h),
            (-w, h-d), (-w, -h+d), (-w+d, -h), (w-d, -h))]
        self.turn(mat, center, axis, profile, slices, arc)

    def sphere(self, mat, center, radius, slices=16, rings=10, ocean=False):
        lon = circles(slices)[None, :]
        lat = np.linspace(-pi/2, pi/2, rings + 1)[:, None]
        x = np.cos(lat) * np.sin(lon)
        y = np.sin(lat) + lon * 0.
        z = np.cos(lat) * np.cos(lon)
        n = np.stack((x, y, z), -1)
        color = None
        if ocean:
            # Analytic curves form striations in the blue stone. Their inputs
            # are directions on the sphere so the pattern closes at the seam.
            phase = 10*x + 8*z + 16*y + 1.8*np.sin(7*y - 2*x)
            fine = .016*np.sin(36*x + 30*y + 16*z + np.cos(phase))
            bands = y + .23*x + .072*np.sin(phase) + .043*np.sin(15*z - 7*y) + fine
            wave = np.sin(bands*14 + .6*np.sin(32*bands) + 1.2*x)
            mask = np.clip((wave+1)*.25 + .21*np.sin(phase) + .47*np.cos(y*5 + .4*x), 0, 1)
            silk = (.5+.5*np.cos(bands*94 + 2*z))**5
            color = (linear("142760") + mask[..., None]*linear("00a7ab")
                     + (silk*(.12+.3*mask))[..., None]*linear("53babe"))
            color = np.clip(color.reshape(-1, 3), 0, 1)
        self.add(mat, center + radius * n, n, strip(rings+1, slices), color)

    def star(self, mat, center, normal, up, radius, thickness, arms=8):
        # Each ray has two facets and a central ridge.
        u = unit(np.cross(up, normal))
        v = unit(np.cross(normal, u))
        t = np.arange(arms * 2) * pi / arms
        r = np.where(np.arange(arms * 2)%2, .265, np.where(np.arange(arms * 2)%4, .58, 1.))
        rim = center + (np.cos(t)[:, None] * v + np.sin(t)[:, None] * u) * r[:, None] * radius
        top = center + thickness * normal
        triangles = np.stack([rim, np.broadcast_to(top, rim.shape), np.roll(rim, -1, axis=0)], 1)
        n = unit(np.cross(top-rim, np.roll(rim, -1, axis=0)-rim))
        self.add(mat, triangles, np.repeat(n, 3, axis=0), np.arange(triangles.size // 3))

    def radial_pin(self, axis, low, high, thickness, gemstone):
        pole = unit(axis)
        center = pole * high
        self.turn("Gilt", O, pole, [(thickness*.72, low), (thickness*.72, high-.068),
                  (thickness, high-.059), (thickness, high-.018), (thickness*.8, high), (0, high)], 28)
        self.torus("Sunlight", center, pole, thickness*.64, .0075, 28)
        self.sphere(gemstone, center, thickness*.52)
        self.torus("Bronze", center-pole*.043, pole, thickness, .0075, 28)

    def base(self):
        self.joint = SPINDLE
        # The sole is flat. A stepped foot carries the weight of the cradle.
        foot = -2.09
        def turn(mat, profile, n=80):
            self.turn(mat, Y*foot, Y, profile, n)
        def bevel(mat, y, radius, width=.016):
            self.torus(mat, Y*(foot+y), Y, radius, width)
        turn("Basalt", [(0,0), (.838,0),(.884,.018), (.92,.072), (.92,.115),
                       (.886,.153),(.854,.163),(.813,.19),(.813,.26),(.768,.314),(0,.314)])
        turn("Bronze", [(.908,.044),(.934,.061),(.934,.083),(.917,.102)])
        bevel("Gilt",.083,.928,.011)
        bevel("Gilt",.153,.876,.016)
        turn("Midnight", [(.851,.16),(.863,.18),(.863,.267),(.844,.279)])
        bevel("Sunlight",.274,.851,.009)
        # Eight jewels and gilt fluting around the enamel drum.
        for k in range(72):
            a = k * TAU / 72
            radial = X * sin(a) + Z * cos(a)
            if k%9:
                self.band("Gilt", Y*(foot+.22), Y, .863, .015, .071, .003, 2,
                          (a-pi/2-.0065, a-pi/2+.0065))
            else:
                p = .865*radial + Y*(foot+.22)
                self.torus("Gilt",p,radial,.046,.009,20)
                self.sphere("Ice",p,.036,14,8)
        turn("Gilt",[(.826,.277),(.812,.30),(.77,.325),(.721,.332),(.695,.32)])
        turn("Malachite",[(.706,.311),(.722,.338),(.70,.351),(.454,.389),(.391,.396)])
        bevel("Gilt",.35,.692,.009)
        bevel("Sunlight",.369,.567,.0065)
        turn("Bronze", [(.463,.36),(.465,.395),(.405,.433),(.333,.458),(.265,.506),(.235,.556),(.248,.577),(.243,.602),(.187,.624),(0,.624)])
        bevel("Gilt",.406,.446)
        bevel("Sunlight",.449,.359,.009)
        bevel("Gilt",.562,.238)
        turn("Midnight",[(.244,.57),(.268,.598),(.268,.626),(.227,.661),(.175,.685),(0,.685)])
        bevel("Gilt",.62,.261,.015)
        # A solid brass crescent transfers load from the east/west bearings.
        arc = (pi, TAU)
        self.band("Gilt", O,Z,1.499,.114,.123,.018,96,arc)
        self.band("Malachite", Z*.063,Z,1.499,.063,.015,.006,96,arc)
        self.torus("Sunlight", Z*.062,Z,1.535,.008,96,7,arc)
        self.torus("Bronze", Z*.062,Z,1.461,.008,96,7,arc)
        for f in (-1,1):
            self.radial_pin(X*f,1.35,1.60,.121,"Vermilion")
            p = X*1.493*f
            self.turn("Gilt", p, Z, [(.02,-.1),(.115,-.094),(.13,-.07),(.13,.069),(.111,.09),(0,.09)],36)
            self.torus("Sunlight",p+Z*.094,Z,.098,.01,32)
            self.sphere("Midnight",p+Z*.064,.092)
            self.star("Sunlight",p+Z*.15,Z,Y,.067,.012,4)

    def rings(self):
        self.joint = DIAL
        self.band("Gilt",O,Z,1.306,.169,.117,.016,160)
        self.band("Midnight",Z*.059,Z,1.306,.124,.011,.005,152)
        for side in (-1,1):
            self.torus("Sunlight", Z*.059,Z,1.306+side*.067,.009,152)
            self.torus("Bronze", Z*.061,Z,1.306+side*.053,.004,152,6)
        for k in range(120):
            a = k*TAU/120
            r = X*cos(a) + Y*sin(a)
            if k%10 == 0:
                p = r*1.306 + Z*.064
                self.star("Sunlight",p,Z,r,.052,.020)
                self.sphere("Vermilion" if k%30 == 0 else "Ice",p+Z*.016,.014,10,6)
            else:
                half = .007 if k%5==0 else .0038
                height = .067 if k%5==0 else .039 if k%2==0 else .024
                self.band("Sunlight",Z*.066,Z,1.264+.5*height,height,.006,.002,1,(a-half,a+half))
        for side in (-1,1):
            self.radial_pin(Y*side,1.063,1.204,.089,"Ice")
            self.torus("Bronze",Y*side*1.116,Y,.077,.011,32)
            self.torus("Sunlight",Y*side*1.098,Y,.073,.011,32)

        self.joint = MERIDIAN
        self.band("Bronze",O,Z,1.032,.098,.119,.013,144)
        self.band("Malachite",O,Z,1.035,.094,.127,.024,144)
        for z in (-.055,.055):
            self.torus("Gilt",Z*z,Z,1.073,.016,144)
            self.torus("Sunlight",Z*z,Z,.996,.012,144)
        for k in range(36):
            a = k*TAU/36
            p = 1.035*(X*cos(a) + Y*sin(a)) + .063*Z
            self.sphere("Sunlight",p,.015 if k%3==0 else .008,8,5)
        for side in (-1,1):
            self.radial_pin(X*side,.891,.975,.064,"Moonstone")
            self.torus("Sunlight",X*side*.917,X,.051,.009,22)

        self.joint = CARRIER
        # The thin gold rail turns between the two meridian pivots. The
        # satellites and their spokes rotate together inside this rail.
        self.torus("Gilt",O,Z,.897,.015,144,10)
        self.joint = MOONS
        self.torus("Sunlight",O,Z,.866,.012,144,8)
        self.torus("Gilt",O,Z,.752,.012,144,8)
        for k in range(12):
            a = k*TAU/12
            r = X*cos(a)+Y*sin(a)
            self.turn("Bronze",O,r,[(.009,.752),(.009,.866)],8)
        for a, radius, gem in [(.78,.106,"Moonstone"), (.78+pi,.091,"Vermilion"), (-1.1,.062,"Ice")]:
            v = X*cos(a)+Y*sin(a)
            p = .765*v
            self.sphere(gem,p,radius,32,18)
            self.torus("Gilt",p,v,radius,.009,36)
            self.torus("Sunlight",p+v*radius*.29,v,radius*.96,.005,32)

    def globe(self):
        self.joint = PLANET
        radius = .545
        self.sphere("Ocean",O,radius,136,84,True)
        # Five parallels, six lines of longitude, and two bright polar caps.
        for latitude in (-60,-30,0,30,60):
            t = np.radians(latitude)
            self.torus("Gilt", radius*sin(t)*Y,Y,radius*cos(t),
                       .008 if latitude==0 else .003,104,6)
        for k in range(3):
            a = k*pi/3
            self.torus("Gilt",O,cos(a)*X+sin(a)*Z,radius,.0034,96,6)
        for side in (-1,1):
            self.turn("Gilt",O,Y*side,[(.128,.525),(.131,.536),(.091,.557),(.047,.564),(.036,.591),(0,.591)],32)
            self.torus("Sunlight",Y*side*.551,Y,.103,.009,28)
            self.sphere("Ice",Y*side*.58,.036,14,8)
        # Small points of gilt mark the celestial field. The field is fixed
        # to the globe, including the compass inlay on the prime meridian.
        for i in range(88):
            y = (i+.5)/44-1
            r = (1-y*y)**.5
            p = np.array([r*sin(i*2.39996),y,r*cos(i*2.39996)])
            if p[2]>.892 or abs(y)>.956:
                continue
            v = unit(Y-p*y)
            if i%5 == 0:
                self.star("Sunlight",p*(radius+.0015),p,v,.036,.009,4)
            else:
                self.sphere("Moonstone",p*radius,.0075,6,4)
        self.turn("Gilt", O,Z,[(.176,.506),(.178,.527),(.165,.547),(.153,.553),(0,.553)],52)
        self.turn("Midnight",O,Z,[(.157,.545),(.151,.557),(0,.557)],52)
        self.torus("Sunlight",Z*.557,Z,.145,.006,56)
        self.star("Sunlight",Z*.564,Z,Y,.213,.04,8)
        self.torus("Bronze",Z*.595,Z,.055,.011,24)
        self.sphere("Vermilion",Z*.59,.048)

    def export(self, path):
        # The neutral pose has a common pivot at the centre of the sphere.
        # Identity inverse bind matrices are implicit in glTF.
        frames = np.arange(96)
        phase = frames * TAU / 96
        joints = [
            dict(name="Plinth", children=[2]),
            dict(name="Hour_circle", children=[3]),
            dict(name="Meridian", children=[4,6]),
            dict(name="Orbit", children=[5]),
            dict(name="Satellites"),
            dict(name="Globe"),
        ]
        # Each hinge moves on its own local axis. The satellite joint makes
        # one turn in 96 frames. Frame 96 would duplicate frame zero.
        tracks = [
            (DIAL, X, -.08+.594*np.sin(phase+.37)),
            (MERIDIAN, Y, 1.13*np.sin(phase+.68)),
            (CARRIER, X, 1.026+.284*np.sin(phase*2-.22)),
            (MOONS, Z, -phase),
            (PLANET, Y, -.89*np.sin(phase+.68)+.28*np.cos(2*phase+.7)),
        ]
        doc = dict(asset=dict(version="2.0", generator="Soma by Neuronn / Aurora"), scene=0, scenes=[dict(nodes=[0,1])],
                   nodes=[dict(name="Aurora",mesh=0,skin=0),*joints],
                   skins=[dict(name="Mechanical joints",skeleton=1,joints=list(range(1,7)))],
                   accessors=[],bufferViews=[],materials=[],meshes=[dict(name="Orrery",primitives=[])])
        binary = bytearray()
        def acc(data,kind,ctype,target=None,bounds=False):
            dtypes = {5121:'u1',5123:'<u2',5125:'<u4',5126:'<f4'}
            array = np.ascontiguousarray(data,dtype=dtypes[ctype])
            assert np.isfinite(array).all()
            binary.extend(b'\0'*(-len(binary)%4))
            view = dict(buffer=0,byteOffset=len(binary),byteLength=array.nbytes)
            if target is not None:
                view['target'] = target
            binary.extend(array.tobytes())
            item = dict(componentType=ctype,count=len(array),type=kind,bufferView=len(doc['bufferViews']))
            if bounds:
                flat = array.reshape(len(array),-1)
                item.update(min=flat.min(0).tolist(),max=flat.max(0).tolist())
            doc['bufferViews'].append(view)
            doc['accessors'].append(item)
            return len(doc['accessors'])-1

        vertices = faces = 0
        for mat, pieces in self.blocks.items():
            if not pieces:
                continue
            base,rough,metal = MATERIALS[mat]
            params = dict(baseColorFactor=[*linear(base).tolist(),1.],roughnessFactor=rough,metallicFactor=metal)
            p = np.concatenate([piece[0] for piece in pieces])
            n = np.concatenate([piece[1] for piece in pieces])
            offsets = np.cumsum([0]+[len(piece[0]) for piece in pieces[:-1]])
            tri = np.concatenate([piece[2]+k for k,piece in zip(offsets,pieces)])
            joints0 = np.zeros((len(p),4),np.uint8)
            joints0[:,0] = np.concatenate([np.full(len(piece[0]),piece[3],np.uint8) for piece in pieces])
            w = np.zeros((len(p),4))
            w[:,0] = 1.
            assert tri.min() >= 0 and tri.max() < len(p)
            assert np.allclose(np.linalg.norm(n,axis=1),1.)
            attrs = dict(POSITION=acc(p,"VEC3",5126,34962,True),NORMAL=acc(n,"VEC3",5126,34962),
                         JOINTS_0=acc(joints0,"VEC4",5121,34962),WEIGHTS_0=acc(w,"VEC4",5126,34962))
            if mat=="Ocean":
                attrs["COLOR_0"] = acc(np.concatenate([piece[4] for piece in pieces]),"VEC3",5126,34962)
            prim = dict(attributes=attrs,indices=acc(tri.ravel(),"SCALAR",5123 if len(p)<65535 else 5125,34963),
                        material=len(doc['materials']))
            doc['materials'].append(dict(name=mat,pbrMetallicRoughness=params))
            doc['meshes'][0]['primitives'].append(prim)
            vertices += len(p)
            faces += len(tri)

        time = acc(frames/24.,"SCALAR",5126,bounds=True)
        animation = dict(name="Sidereal motion",channels=[],samplers=[])
        for index, axis, angle in tracks:
            quat = np.column_stack([np.sin(angle[:,None]*.5)*axis,np.cos(angle*.5)])
            rotations = acc(quat,"VEC4",5126)
            animation['channels'].append(dict(target=dict(node=index+1,path="rotation"),sampler=len(animation['samplers'])))
            animation['samplers'].append(dict(input=time,output=rotations,interpolation="LINEAR"))
        doc.update(animations=[animation],buffers=[dict(byteLength=len(binary))])
        binary.extend(b'\0'*(-len(binary)%4))
        data = json.dumps(doc,separators=(',',':'),allow_nan=False).encode('utf8')
        data += b' '*(-len(data)%4)
        path.write_bytes(struct.pack('<4sII',b'glTF',2,28+len(data)+len(binary)) +
                         struct.pack('<I4s',len(data),b'JSON')+data+
                         struct.pack('<I4s',len(binary),b'BIN\0')+binary)
        print(path.name, path.stat().st_size, "bytes,", vertices, "vertices,", faces, "triangles")


if __name__ == '__main__':
    model = Model()
    model.base()
    model.rings()
    model.globe()
    model.export(Path(__file__).with_name("Aurora.glb"))
