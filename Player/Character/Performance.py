"""Directed gaze and expression timing for the Soma character baker.

All input times are frame indices. Supply positions in a common coordinate frame
in metres. Values are evaluated before generating the shutter samples.
"""
from dataclasses import dataclass
import numpy as np


def transition(t, start, end):
    """Quintic move with zero velocity and acceleration at both ends."""
    if end <= start:
        raise ValueError("A move must end after it starts")
    x = np.clip((np.asarray(t) - start)/(end - start), 0., 1.)
    return x*x*x*(10.+x*(-15.+6.*x))


def pulse(t, start, peak, release, end):
    """Separate onset, apex and release times."""
    if release < peak:
        raise ValueError("Release cannot precede the peak")
    return transition(t, start, peak)*(1.-transition(t, release, end))


def follow(signal, fps, rise, fall):
    """Integrate a continuous first-order response with separate time constants."""
    v = np.asarray(signal, dtype=float)
    if v.ndim != 1 or not v.size or min(fps, rise, fall) <= 0 or not np.isfinite(v).all():
        raise ValueError("Supply a finite one-dimensional curve and positive times")
    up, down = -np.expm1(-1./(float(fps)*np.array([rise,fall])))
    out = np.empty_like(v)
    out[0] = v[0]
    for i,x in enumerate(v[1:], 1):
        d = x - out[i-1]
        out[i] = out[i-1] + (up if d > 0 else down)*d
    return out


@dataclass(frozen=True)
class Fixation:
    """Aim at a point or a moving target. Use a null point to release control."""
    start: float
    arrive: float
    point: object
    lead: float = 0.
    bias: tuple = (0., 0.)


def direct_gaze(pose, pivots, rest, events, radii=(.019, .015),
                travel=(.0065,.0042), disparity=.48, neutral=(0.,.00047)):
    """Solve two independent lines of sight, then limit convergence and travel.

    pose[n,3,4] contains the rigid local-to-stage transform. rest[n,2] gives
    direction cosines in the head frame. The two pivots are in head space.
    Offset each iris in the rig's local XY plane, in metres. The projection
    is an approximation for a stylized shell. It is independent of the camera.
    """
    pose, pivots, rest, radii, travel = map(lambda x: np.asarray(x, dtype=float),
                                          (pose, pivots, rest, radii, travel))
    count = len(pose)
    if pose.shape != (count,3,4) or pivots.shape != (2,3) or rest.shape != (count,2):
        raise ValueError("Check pose, pivot and direction dimensions")
    if radii.shape != (2,) or travel.shape != (2,) or np.any(radii<=0) or np.any(travel<=0):
        raise ValueError("Supply positive horizontal and vertical distances")
    if not 0 <= disparity <= 1:
        raise ValueError("The binocular disparity control must be in the unit interval")
    t = np.arange(count,dtype=float)
    last = -np.inf
    idle = rest[:,None,:]+np.array([[[.016,0.],[-.016,0.]]])
    xy = idle.copy()
    for e in events:
        if e.start < last:
            raise ValueError("Use ordered transitions without overlap")
        last = e.arrive
        q = transition(t,e.start,e.arrive)[:,None,None]
        if e.point is None:
            goal = idle
        else:
            point = np.array([e.point(x+e.lead) for x in t]) if callable(e.point) else np.asarray(e.point)
            local = np.einsum('nij,ni->nj',pose[:,:,:3],point-pose[:,:,3])
            delta = local[:,None,:] - pivots
            length = np.linalg.norm(delta,axis=2,keepdims=True)
            goal = delta[:,:,:2]/np.maximum(length,1.e-8) + np.asarray(e.bias)
        xy += (goal-xy)*q
    xy = disparity*xy + (1.-disparity)*xy.mean(axis=1,keepdims=True)
    # Preserve the full response for small changes. Compress the last third
    # of the range to keep each iris behind the visible opening.
    v = (xy*radii+neutral)/travel
    mag = np.abs(v)
    sat = np.minimum(mag,.65)+.35*np.tanh(np.maximum(mag-.65,0.)/.35)
    result = (np.sign(v)*sat*travel).reshape(count,4)
    if not np.isfinite(result).all():
        raise ValueError("Non-finite iris track")
    return result


def smile_pair(drive, fps, lead, delay_s=.048):
    """Return separate mouth and cheek weights on the two sides of the face.

    Positive lead starts the right side first. The cheeks soften more slowly
    after the smile. The output is bounded and can be edited by the agent.
    """
    drive = np.asarray(drive, dtype=float)
    lead = np.clip(lead, -1., 1.)
    t = np.arange(len(drive),dtype=float)
    sides = []
    for sign in (-1.,1.):
        side = sign*lead
        target = np.interp(t - fps*delay_s*.5*(1.-side),t,drive)
        corner = np.clip(follow(target,fps,.024,.058)*(1.+.112*side),0.,1.)
        cheek = np.clip(follow(corner,fps,.045,.112)*(.81+.16*corner),0.,1.)
        sides.append((corner,cheek))
    return tuple(np.stack(a,axis=-1) for a in zip(*sides))

