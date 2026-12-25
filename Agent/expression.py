"""Edit Soma expression samples. Each column uses the native channel order."""
import numpy as np

from Player.Character.Expression import CHANNELS

MAX_KEYS = 512
MAX_FRAMES = 500000


def values(path, first, last):
    count = last - first + 1
    if first < 0 or not 1 <= count <= MAX_FRAMES:
        raise ValueError('Invalid expression frame range.')
    if path.stat().st_size != count * len(CHANNELS) * 4:
        raise ValueError('Expected one expression record per scene frame.')
    track = np.fromfile(path, dtype='<f4').reshape(count, len(CHANNELS))
    if not np.isfinite(track).all() or track.min() < 0 or track.max() > 1:
        raise ValueError('Each expression weight must be finite and in the range 0 to 1.')
    return track


def describe(scene, first, last, binding):
    if len(binding) != 3 or binding[1] != '2' or binding[2] == '-':
        raise ValueError('An expression binding requires slot 2 and a track file.')
    values(scene.parent / binding[2], first, last)
    return dict(slot=2, file=binding[2], channels=list(CHANNELS), minimum=0, maximum=1,
                units='absolute weight', sides='l is local negative X. r is local positive X.',
                max_keyframes=MAX_KEYS, interpolation='linear between keys for each channel')


def inspect_frames(obj, frames):
    profile = obj.meta.get('expression')
    if frames is None:
        return profile
    if not profile:
        raise ValueError('This scene has no expression track.')
    first, last = obj.meta['first'], obj.meta['last']
    if any(not first <= f <= last for f in frames):
        raise ValueError(f'Expression frames must be in the range {first} to {last}.')
    data = values(obj.folder / profile['file'], first, last)
    rows = [dict(frame=f, **dict(zip(CHANNELS, data[f-first].tolist()))) for f in frames]
    return dict(profile, samples=rows)


def plan(obj, edits):
    """Prepare a complete replacement in memory. Leave the base and other channels intact."""
    from Agent import spec
    spec.check(spec.build()['edit']['inputSchema']['properties']['expression'], edits, 'expression')
    profile = obj.meta.get('expression')
    if not profile:
        raise ValueError('This scene has no expression track. Check inspect before editing.')
    first, last = obj.meta['first'], obj.meta['last']
    keys = edits.get('keyframes', [])
    indices = [key['frame'] for key in keys]
    if indices and (indices != sorted(set(indices)) or indices[0] < first or indices[-1] > last):
        raise ValueError(f'Expression keys must increase within scene frames {first} through {last}.')
    filename = profile['file']
    if filename not in obj.files:
        raise ValueError('The expression track must be a local scene dependency.')
    rows = values(obj.folder / filename, first, last)
    controls = []
    for column, name in enumerate(CHANNELS):
        keyed = [(key['frame'] - first, key[name]) for key in keys if name in key]
        if name not in edits and not keyed:
            continue
        controls.append(name)
        if name in edits:
            rows[:, column] = edits[name]
        if keyed:
            at, weights = zip(*keyed)
            span = slice(at[0], at[-1] + 1)
            rows[span, column] = np.interp(np.arange(span.start, span.stop), at, weights)
    return filename, rows.tobytes(), dict(controls=controls, keyframes=len(keys))

