"""Measure rendered 8-bit frames. The checks do not assess artistic quality.

Values use display RGB codes from 0 to 255. Luma uses Rec. 709 weights.
Alpha is excluded from RGB comparisons. An exposure suggestion is a bounded
step for a new render. This module never modifies the image or the scene.
"""
from math import log2, sqrt

import numpy as np
from PIL import Image


def _strips(image):
    if image.mode not in ('L', 'LA', 'P', 'RGB', 'RGBA'):
        raise ValueError('Expected an 8-bit grayscale, indexed or RGB frame')
    if getattr(image, 'n_frames', 1) != 1:
        raise ValueError('Select a single frame before inspection')
    w, h = image.size
    step = max(1, 524288 // w)
    for top in range(0, h, step):
        part = image.crop((0, top, w, min(top + step, h)))
        yield np.asarray(part.convert('RGB'), dtype=np.uint8).reshape(-1, 3)


def _quantile(hist, fraction):
    # Nearest rank. The integer counts include every pixel.
    cdf = hist.cumsum()
    return int(np.searchsorted(cdf, np.ceil(fraction * cdf[-1])))


def inspect_frame(path):
    """Return measurements, technical issues, warnings and a suggested EV delta.

    A blank or almost uniform image fails. Clipping and exposure warnings
    alone do not fail an image. A black background may be intentional.
    """
    luma = np.zeros(256, dtype=np.int64)
    peak = np.zeros_like(luma)
    low, high = np.full(3, 255), np.zeros(3, dtype=int)
    white = grey = 0
    with Image.open(path) as image:
        width, height = image.size
        for rgb in _strips(image):
            low = np.minimum(low, rgb.min(axis=0))
            high = np.maximum(high, rgb.max(axis=0))
            r, g, b = rgb.astype(np.int32).T
            y = (2126 * r + 7152 * g + 722 * b + 5000) // 10000
            luma += np.bincount(y, minlength=256)
            peak += np.bincount(rgb.max(axis=1), minlength=256)
            white += int(np.count_nonzero(rgb.min(axis=1) >= 253))
            grey += int(np.count_nonzero((r == g) & (g == b)))

    n = width * height
    levels = np.arange(256, dtype=float)
    mean = float(levels @ luma / n)
    spread = int((high - low).max())
    dark = float(peak[:3].sum() / n)
    light = white / n
    saturated = float(peak[253:].sum() / n)
    p10 = _quantile(luma, .10)
    p90 = _quantile(luma, .90)
    bright = _quantile(peak, .999)
    metrics = dict(width=width, height=height, pixels=n, grayscale=grey == n,
                   max_channel_range=spread, mean_luma=mean,
                   std_luma=sqrt(float((levels - mean) ** 2 @ luma / n)),
                   p10_luma=p10, p50_luma=_quantile(luma, .5), p90_luma=p90,
                   p999_peak=bright, near_black_fraction=dark,
                   near_white_fraction=light, channel_high_fraction=saturated)
    issues, warnings = [], []
    delta = 0.0
    if spread == 0:
        issues.append('Blank frame. All pixels have the same RGB value.')
    elif spread <= 3:
        issues.append('Flat frame. Each channel spans at most three code values.')
    else:
        if light >= .02:
            warnings.append('At least 2% of pixels are near white. Check highlight clipping.')
        elif saturated >= .10:
            warnings.append('At least 10% of pixels have a channel near its upper limit.')
        if dark >= .10:
            warnings.append('At least 10% of pixels are near black. Check shadow detail.')
        # Do not brighten a dark background with a visible subject or a small
        # bright accent. Test all three channels to protect saturated colours.
        # A stray reflection can exceed 96 even when almost the whole set is
        # underexposed. Permit a one-stop test if the background has detail
        # and even the brightest pixel has headroom for that stop.
        headroom = int(high.max()) < 96 or (dark < .50 and int(high.max()) < 186)
        if p90 <= 32 and bright <= 48 and headroom:
            delta = min(1.0, 2 * log2(56 / max(bright, 1)))
            warnings.append('Very low exposure. Test a brighter render.')
        elif p10 >= 208 and light >= .08 and int(low.min()) >= 96:
            delta = -min(1.0, 2 * log2(p10 / 160))
            warnings.append('Very high exposure. Test a darker render.')
    return dict(ok=not issues, issues=issues, warnings=warnings, metrics=metrics,
                exposure_delta_ev=round(delta, 3))


def compare_frames(reference, candidate):
    """Compare matching frame numbers and settings. The caller checks those.

    MAE and RMSE count each RGB channel separately. A changed pixel has one
    or more changed channels. No resize, registration or exposure adjustment
    is applied. The metrics describe a difference, not an improvement.
    """
    absolute = squared = largest = changed = 0
    with Image.open(reference) as a, Image.open(candidate) as b:
        if a.size != b.size:
            raise ValueError(f'Frame sizes differ. Reference {a.size}, candidate {b.size}')
        width, height = a.size
        for left, right in zip(_strips(a), _strips(b), strict=True):
            d = np.abs(left.astype(np.int16) - right)
            absolute += int(d.sum(dtype=np.int64))
            squared += int(np.square(d, dtype=np.int32).sum(dtype=np.int64))
            largest = max(largest, int(d.max()))
            changed += int(np.count_nonzero(d.any(axis=1)))
    count = 3 * width * height
    return dict(width=width, height=height, mae=absolute / count,
                rmse=sqrt(squared / count), max_abs=largest, changed_pixels=changed)
