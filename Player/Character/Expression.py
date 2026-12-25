"""Soma 2.3. Sampled muscle tracks shared by the authoring kit and native player."""
from pathlib import Path
import numpy as np

# The four rows are also the register layout of Expression.hlsl.
CHANNELS = ('brow_inner_l','brow_inner_r','brow_outer_l','brow_outer_r',
            'lid_l','lid_r','cheek_l','cheek_r',
            'corner_l','corner_r','sneer_l','sneer_r',
            'jaw','purse','press','chin')

def encode(path, frames, **actions):
    """Write one float per named action per frame. Omitted actions are relaxed."""
    if type(frames) is not int or not 1 <= frames <= 500000:
        raise ValueError('Expected 1 to 500000 frames')
    data = np.zeros((frames, len(CHANNELS)), '<f4')
    for name, value in actions.items():
        if name not in CHANNELS:
            raise ValueError('Unknown expression channel: '+name)
        x = np.asarray(value)
        if x.dtype.kind not in 'uif' or x.shape not in [(), (frames,)] or not np.all(np.isfinite(x) & (x>=0) & (x<=1)):
            raise ValueError('Supply a weight in 0..1 or one weight for each frame: '+name)
        data[:, CHANNELS.index(name)] = x
    Path(path).write_bytes(data.tobytes())
    return data

