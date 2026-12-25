"""Read local OBJ geometry, texture coordinates and optional per-vertex RGB.

Keep world rest coordinates. Do not follow external OBJ material or file references.
"""
import math
def unit(v):
    s=math.hypot(*v)
    if not math.isfinite(s) or s==0: raise ValueError("Invalid normal")
    return tuple(k/s for k in v)
def sub(a,b): return tuple(i-j for i,j in zip(a,b))
def cross(a,b):
    x,y,z=a; u,v,w=b
    return (y*w-z*v,z*u-x*w,x*v-y*u)
def index(s,seq):
    k=int(s)
    if k==0 or k>len(seq) or k < -len(seq): raise ValueError("Invalid face index")
    return k-1 if k>0 else len(seq)+k
def load(lines,z_up=True,warnings=None):
    points=[]; colors=[]; tex=[]; normal=[]; vertices=[]; indices=[]; table={}
    notes=set()
    def xyz(q):
        x,y,z=map(float,q[:3])
        if not all(math.isfinite(t) for t in (x,y,z)): raise ValueError("Invalid coordinate")
        return (x,y,z) if z_up else (x,-z,y)
    def key(word):
        a=word.split('/')
        if len(a)>3: raise ValueError("Malformed face")
        a+=['']*(3-len(a))
        return (index(a[0],points),index(a[1],tex) if a[1] else None,index(a[2],normal) if a[2] else None)
    for row,line in enumerate(lines,1):
        if len(line)>2**20: raise ValueError(f"Line {row} exceeds one MiB. Split large faces.")
        parts=line.split('#',1)[0].split()
        if not parts: continue
        op,*q=parts
        try:
            if op=='v':
                points.append(xyz(q))
                rgb=(.24,.65,.68)
                if len(q)==6:
                    rgb=tuple(map(float,q[3:]))
                    if max(rgb)>1 and all(0<=c<=255 and c.is_integer() for c in rgb):
                        rgb=tuple(c/255 for c in rgb)
                    if not all(0<=c<=1 for c in rgb):raise ValueError("Use vertex RGB values from 0 to 1")
                colors.append(rgb)
            elif op=='vn': normal.append(unit(xyz(q)))
            elif op=='vt':
                uv=(float(q[0]),float(q[1]) if len(q)>1 else 0.)
                if not all(math.isfinite(t) and abs(t)<3e38 for t in uv): raise ValueError("Invalid UV")
                tex.append(uv)
            elif op in ('mtllib','usemtl'):
                notes.add('OBJ material files are not read. Use embedded GLB textures or OBJ vertex RGB.')
            elif op=='f':
                if len(q)<3: raise ValueError("A face must have at least three vertices")
                face=[key(t) for t in q]
                for i in range(1,len(face)-1):
                    tri=face[0],face[i],face[i+1]
                    a,b,c=[points[t[0]] for t in tri]
                    n=cross(sub(b,a),sub(c,a))
                    if math.hypot(*n)==0: continue
                    n=unit(n)
                    for v,u,w in tri:
                        k=(v,u,w if w is not None else n)
                        if k not in table:
                            table[k]=len(vertices)
                            vertices.append((points[v],normal[w] if w is not None else n,tex[u] if u is not None else (0.,0.),colors[v]))
                        indices.append(table[k])
                    if len(vertices)>3500000 or len(indices)>12000000: raise ValueError("Mesh exceeds Soma limits")
            if max(len(points),len(tex),len(normal))>3500000:raise ValueError("Too many OBJ attributes")
        except (ValueError,IndexError) as e: raise ValueError(f"Line {row} - {e}") from e
    if not indices: raise ValueError("No triangles")
    if warnings is not None:warnings.extend(sorted(notes))
    return [(*p,*n,*uv,*rgb,.3) for p,n,uv,rgb in vertices],indices
