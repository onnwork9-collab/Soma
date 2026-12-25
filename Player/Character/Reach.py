"""Contact-aware inverse kinematics for a pose-track bake. Distances in scene units.

A bounded two-link chain selects the elbow on the sphere intersection circle.
See Tolani, Goswami & Badler (2000), section 3. Hand timing follows the
zero-speed, zero-acceleration equation of Flash & Hogan (1985), equation 2.
Shared grips, the extension margin and the launch envelope are Soma additions.
"""
from math import sqrt
import numpy as np


def minimum_jerk(start, end, t):
    """Normalized rest-to-rest motion. Reverse start and end for a release."""
    u = min(1., max(0., (t-start)/(end-start)))
    return u**3 * (10. + u*(6.*u - 15.))


def _quintic(u, p, q, v, w, a, b):
    # Position, velocity and acceleration constraints in normalized time.
    return (p + (q-p)*minimum_jerk(0.,1.,u)
            + v*u*(1.-u)**3*(1.+3.*u) - w*(1.-u)*u**3*(4.-3.*u)
            + .5*a*u**2*(1.-u)**3 + .5*b*(1.-u)**2*u**3)


def launch_height(t, times, heights, rise):
    """C2 lift through crouch, takeoff, landing and compression.

    heights defines the four contact keys in the same order as times. Between
    takeoff and landing, add a constant-acceleration arc to the line between
    the keys. Effective gravity is 8*rise / flight_duration**2 in time units.
    """
    a,b,c,d = times
    p,q,r,s = heights
    if not a < b < c < d or rise < 0:
        raise ValueError('Need four increasing times and a nonnegative rise')
    if t <= a: return p
    if t >= d: return s
    duration = c-b
    if t < b:
        k = (b-a)/duration
        return _quintic((t-a)/(b-a), p, q, 0., k*(r-q+4.*rise), 0., -8.*rise*k*k)
    if t > c:
        k = (d-c)/duration
        return _quintic((t-c)/(d-c), r, s, k*(r-q-4.*rise), 0., -8.*rise*k*k, 0.)
    u = (t-b)/duration
    return q+(r-q)*u+4.*rise*u*(1.-u)


def limit_point(origin, target, radius, softness=0.):
    """Compress movement near the reach limit, preserving other motions."""
    if radius <= 0. or not 0. <= softness < radius:
        raise ValueError('Invalid reach limit')
    arm = np.asarray(target)-origin
    d = np.linalg.norm(arm)
    if d <= radius-softness:
        return np.array(target, dtype=float)
    length = radius
    if d < radius+softness:
        length -= (radius+softness-d)**2/(4.*softness)
    return origin + arm*(length/d)


def _locus(a, b, r, s):
    line = np.asarray(b)-a
    d = np.linalg.norm(line)
    if min(r,s) <= 0. or d <= 1.e-10 or d > r+s+1.e-9 or d < abs(r-s)-1.e-9:
        raise ValueError(f'No unique intersection plane for spacing {d}, radii {r}, {s}')
    unit = line/d
    along = .5*(d+(r*r-s*s)/d)
    return a+unit*along, sqrt(max(0.,r*r-along*along)), unit


def _circle_direction(axis, guide):
    direction = guide-axis*np.dot(axis,guide)
    if np.dot(direction,direction) < 1.e-14:
        seed = np.eye(3)[np.argmin(np.abs(axis))]
        direction = seed-axis*np.dot(axis,seed)
    return direction/np.linalg.norm(direction)


def elbow(root, end, guide, upper, lower):
    """Pick the fixed-length elbow or knee whose bend faces the guide vector."""
    center, radius, axis = _locus(root,end,upper,lower)
    return center+radius*_circle_direction(axis,guide)


def shared_target(goal, first, second, r1, r2):
    """Closest common hand anchor within two reach spheres.

    For each participant, pass the shoulder minus its wrist offset from
    the common anchor. Attachments may have distinct orientations and sizes.
    Radii are the maximum allowed reaches. Infeasible pairings raise an error.
    """
    if min(r1,r2) <= 0.: raise ValueError('Expected positive reach distances')
    first,second,goal = map(np.asarray, (first,second,goal))
    for a,b,r,s in [(first,second,r1,r2),(second,first,r2,r1)]:
        t = limit_point(a,goal,r)
        if np.linalg.norm(t-b) <= s+1.e-10: return t
    center,radius,axis = _locus(first,second,r1,r2)
    return center+radius*_circle_direction(axis,goal-center)
