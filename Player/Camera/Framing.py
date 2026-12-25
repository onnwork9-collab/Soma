"""Screen constraints for a moving perspective camera. All coordinates use top-left pixels.

Gleicher and Witkin, Through-the-Lens Camera Control, SIGGRAPH 1992,
https://graphics.cs.wisc.edu/Papers/1992/GW92/ . This adaptation moves the
subject along the pinhole rays. It keeps the lens and the camera path fixed.
"""
import cv2
import numpy as np


class Lens:
    """Soma's central aperture sample, without pixel jitter, motion blur or dispersion."""
    def __init__(self, record, resolution=(3840, 2160), origin=(0.,0.,0.), basis=None):
        """Use the scene's local-to-world rotation and translation for local points."""
        a=np.asarray(record,dtype=float)
        size=np.asarray(resolution,dtype=float)
        R=np.eye(3) if basis is None else np.asarray(basis,dtype=float)
        if a.ndim!=1 or len(a)<30 or not np.isfinite(a).all() or a[3]<=0:
            raise ValueError('Expected a valid camera record')
        if size.shape!=(2,) or (size<=0).any() or not np.isfinite(size).all():
            raise ValueError('Expected width and height in pixels')
        self.axes=np.stack([a[4:7],a[8:11],a[12:15]])@R
        if not np.allclose(self.axes@self.axes.T,np.eye(3),atol=1.e-5):
            raise ValueError('Lens axes must be orthonormal')
        self.eye=(a[:3]-origin)@R
        self.center=(.5+a[28:30])*size
        self.focal=np.array([1.,-1.])*(size[1]*a[3]*.5)

    def project(self, points):
        q=(np.asarray(points,dtype=float)-self.eye)@self.axes.T
        if (q[...,2]<=.018).any() or not np.isfinite(q).all():
            raise ValueError('Framing points must be beyond the near clip plane')
        return q[...,:2]/q[...,2:]*self.focal+self.center

    def pin(self, pixels, point, normal):
        """Place the projected pivot on a plane through point with the given normal."""
        uv=(np.asarray(pixels,dtype=float)-self.center)/self.focal
        ray=self.axes[2]+uv@self.axes[:2]
        n=np.asarray(normal,dtype=float)
        den=ray@n
        if (abs(den)<1.e-9).any():
            raise ValueError('Pivot plane is parallel to a view ray')
        distance=((np.asarray(point)-self.eye)@n)/den
        if (distance<=.018).any() or not np.isfinite(distance).all():
            raise ValueError('Pivot must be beyond the near clip plane')
        return self.eye+ray*distance[...,None]


def clearance(contour, pixels, step=4.):
    """Conservative clearance in pixels from a convex envelope to a simple polygon.

    Sample each edge at intervals <= step. Signed distance can fall no faster
    than displacement. Subtracting half an interval bounds the gaps between
    samples, including the corner of a concave outline. A negative result may
    therefore include a near miss. A positive result certifies containment.
    """
    contour=np.ascontiguousarray(contour,dtype=np.float32)
    points=np.ascontiguousarray(pixels,dtype=np.float32)
    if (step<=0. or contour.ndim!=2 or points.ndim!=2 or contour.shape[1]!=2
            or points.shape[1]!=2 or len(contour)<3 or len(points)==0
            or not np.isfinite(points).all() or not np.isfinite(contour).all()):
        raise ValueError('Expected a simple contour, projected points and a positive step')
    hull=cv2.convexHull(points).reshape(-1,2)
    delta=np.roll(hull,-1,axis=0)-hull
    count=np.maximum(1,np.ceil(np.linalg.norm(delta,axis=1)/step).astype(int))
    start=np.cumsum(count)-count
    i=np.repeat(np.arange(len(hull)),count)
    t=(np.arange(len(i))-start[i])/count[i]
    samples=hull[i]+t[:,None]*delta[i]
    return min(cv2.pointPolygonTest(contour,tuple(p),True) for p in samples)-.5*step


def fit_scale(samples, upper, border=0., steps=12):
    """Find one uniform scale for all poses. Each sample supplies a Lens,
    a pixel contour, a local pivot and deformed vertex offsets from the pivot.
    All scales expand radially from a fixed pivot. Once the enclosing hull
    fails the border constraint, larger nested hulls also fail.
    """
    samples=list(samples)
    if not samples or upper<=0 or border<0 or steps<1:
        raise ValueError('Supply poses, a positive maximum scale and non-negative border')
    def fits(scale):
        for lens,mask,pivot,offset in samples:
            if clearance(mask,lens.project(pivot+offset*scale))<border:
                return False
        return True
    if fits(upper):
        return upper
    lower=0.
    for _ in range(steps):
        test=(lower+upper)*.5
        if fits(test):
            lower=test
        else:
            upper=test
    if lower==0.:
        raise ValueError('Cannot fit a subject at the supplied pivots')
    return lower
