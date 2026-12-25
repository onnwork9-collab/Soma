"""Fit a plane z+s.x*x+s.y*y=D in camera space, anchored at the first subject."""
import numpy as np

def focal_plane(primary, secondary, limit=1.4, vertical=.12, damping=.055):
    a,b=np.asarray(primary,float),np.asarray(secondary,float)
    if a.shape!=(3,) or b.shape!=(3,) or not np.isfinite([*a,*b,limit,vertical,damping]).all():
        raise ValueError("Two finite camera-space points are required.")
    if min(a[2],b[2])<=.018 or min(limit,vertical,damping)<0:
        raise ValueError("Invalid lens parameters or focus targets.")
    delta=b[:2]-a[:2]
    w=delta*np.array([1.,vertical])
    tilt=w*(a[2]-b[2])/max(1.e-10,float(w@delta)+damping*damping)
    tilt*=min(1.,limit/max(1.e-10,np.linalg.norm(tilt)))
    distance=float(a[2]+tilt@a[:2])
    if distance<=.018:raise ValueError("Focus plane behind camera.")
    return distance,tilt
