"""Bake root-pinned strand guides from a rigid transform track. Distances in metres."""
import numpy as np


def simulate(rest, mobility, positions, rotations, *, fps=24., substeps=3, iterations=3,
             skull=None, gravity=(0., -9.81, 0.), damping=14., frequency=3.4):
    """Return [frame, guide, point, xyz] local displacements of groomed rest curves.

    Each guide has the same number of points. Local +Y is up. A mobility of zero
    keeps the guide in the rest pose. The rest shape already contains static sag.
    The optional skull pair contains the centre and radii of a local ellipsoid.
    """
    p, R, X = (np.asarray(a, dtype=float) for a in (positions, rotations, rest))
    if (X.ndim!=3 or X.shape[-1]!=3 or len(X)<1 or X.shape[1]<3 or
        p.ndim!=2 or p.shape[1]!=3 or len(p)<1 or R.shape!=(len(p),3,3)):
        raise ValueError('Expected G by K by 3 curves and a F by 3 translation + F by 3 by 3 rotation track.')
    m = np.broadcast_to(np.asarray(mobility,float), (len(X),))[:,None,None]
    if not all(np.isfinite(a).all() for a in (X,p,R,m)) or np.any((m<0)|(m>1)):
        raise ValueError('Expected finite curves, poses and mobility from 0 to 1.')
    if min(fps, frequency, substeps, iterations)<=0 or damping<0:
        raise ValueError('Check the simulation parameters.')
    dt = 1./(fps*substeps)
    # The acceleration of the attachment accounts for translation and rotation.
    # Integrate the residual motion with a damped spring toward each styled point.
    dp = np.zeros_like(p)
    dR = np.zeros_like(R)
    dp[1:-1], dR[1:-1] = np.diff(p,n=2,axis=0)*fps**2, np.diff(R,n=2,axis=0)*fps**2
    gravity = np.asarray(gravity,float)
    residual = (gravity-dp)[:,None,:] @ R - gravity
    inertial = -np.swapaxes(dR,1,2) @ R
    t = np.linspace(0.,1.,X.shape[1])[None,:,None]
    free = m*t**1.52
    masses = t**.63
    lengths = np.linalg.norm(np.diff(X,axis=1),axis=2,keepdims=True)
    if np.any(lengths<1e-7):
        raise ValueError('A hair segment has zero length.')
    weight = .86 / (masses[:,1:]+masses[:,:-1])
    spring = (2*np.pi*frequency)**2 * (1.+1.46*(1.-free))
    inv = 1./(1.+damping*dt+spring*dt*dt)
    bound = np.maximum(.000001,np.minimum(.036, .3*lengths.sum(axis=1,keepdims=True))*free)
    if skull is not None:
        centre, radii = (np.asarray(q,float) for q in skull)
        if np.any(radii<=0):
            raise ValueError('Skull radii must be positive.')
        # A root can start below the scalp. Do not undo the authored embed depth.
        minimum = np.minimum(1.,np.linalg.norm((X-centre)/radii,axis=2,keepdims=True))
    out = np.zeros((len(p),*X.shape),'<f4')
    previous, d = np.zeros_like(X), np.zeros_like(X)
    force = X @ inertial[0]+residual[0]
    for frame in range(1,len(p)):
        last,force = force, X @ inertial[frame]+residual[frame]
        for s in range(substeps):
            a = (last + ((s+1)/substeps)*(force-last))*free
            new = d + inv*(d-previous+(a-spring*d)*dt**2)
            # Bend towards the original curvature. Correct segment lengths
            # in parallel, with greater inverse mass close to the tip.
            new[:,1:-1] += .19*(new[:,2:]+new[:,:-2]-2*new[:,1:-1])
            q = X+new
            for _ in range(iterations):
                edges = q[:,1:]-q[:,:-1]
                norm = np.maximum(np.linalg.norm(edges,axis=-1,keepdims=True),1e-8)
                adjust = edges*((1.-lengths/norm)*weight)
                q[:,:-1]+=adjust*masses[:,:-1]
                q[:,1:]-=adjust*masses[:,1:]
            if skull is not None:
                radial = q-centre
                distance = np.linalg.norm(radial/radii,axis=2,keepdims=True)
                q += radial*np.maximum(0.,minimum/np.maximum(distance,1e-8)-1.)
            new = q-X
            new *= np.minimum(1.,bound/np.maximum(np.linalg.norm(new,axis=2,keepdims=True),1e-8))
            new[:,0]=0.
            new[m[:,0,0]==0]=0.
            previous,d = d,new
        out[frame]=d
    if not np.isfinite(out).all():
        raise ValueError('Unstable hair simulation.')
    return out


def write_field(filename,d):
    """One metadata float4 followed by frame-major float4 offsets."""
    frames, guides, points, components = d.shape
    if components!=3 or min(frames,guides,points-1)<1:
        raise ValueError('Expected a strand track.')
    with open(filename,'wb') as f:
        np.asarray([frames,guides,points,0],'<f4').tofile(f)
        np.pad(d.astype('<f4',copy=False),((0,0),(0,0),(0,0),(0,1))).tofile(f)

