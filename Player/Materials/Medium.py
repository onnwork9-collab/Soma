"""File order, scene ranges and agent fields for the b3 native volume model."""
from math import isfinite

LIMITS = {
    "direct_r": (0.,4.), "direct_g": (0.,4.), "direct_b": (0.,4.), "range_m": (.1,2000.),
    "veil_r": (0.,4.), "veil_g": (0.,4.), "veil_b": (0.,4.), "anisotropy": (-.95,.95),
    "ambient_r": (0.,32.), "ambient_g": (0.,32.), "ambient_b": (0.,32.), "shaft_gain": (0.,32.)
}

def read(values):
    if len(values)!=len(LIMITS):
        raise ValueError("Expected twelve medium parameters.")
    out=dict(zip(LIMITS,map(float,values)))
    for key,(low,high) in LIMITS.items():
        if not isfinite(out[key]) or not low<=out[key]<=high:
            raise ValueError(f"Invalid medium {key}. Expected {low} to {high}.")
    return out

def declaration(options):
    values=read([options[k] for k in LIMITS])
    return "medium "+" ".join(format(values[k],".15g") for k in LIMITS)
