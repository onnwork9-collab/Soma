"""Verified local movie chunks. This module writes only in the job's Exports folder."""
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
import errno
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time

import soma


def _fingerprint(data):
    raw = json.dumps(data, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def _sha(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _write(path, obj):
    # Never expose half a JSON document to a reader, even after a process restart.
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, suffix='.tmp',
                                     encoding='utf8', delete=False) as f:
        json.dump(obj, f, indent=2, allow_nan=False)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


@contextmanager
def _exclusive(folder, timeout=3.0):
    """The operating system releases this lock if a worker crashes."""
    path = folder / 'export.lock'
    if path.is_symlink():
        raise ValueError('The export lock must be local to this job.')
    with path.open('a+b') as f:
        if f.tell() == 0:
            f.write(b'0')
            f.flush()
        end = time.monotonic() + timeout
        while True:
            try:
                f.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= end:
                    raise BlockingIOError('An agent is exporting this job. Retry the same request.') from exc
                time.sleep(.05)
        yield


def _run(args):
    r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       stdin=subprocess.DEVNULL, encoding='utf8', errors='replace')
    if r.returncode:
        raise RuntimeError(f'{args[0]} failed. {r.stderr[-700:]}')
    return r.stdout


def _decode(path, settings, count, *, final=False):
    """Check actual decoded frames. Use ordered image checksums to test the join."""
    raw = _run([soma.video_program('ffprobe'), '-v', 'error', '-show_entries',
                'stream=codec_name,codec_type,width,height,time_base,avg_frame_rate,nb_frames,duration_ts',
                '-of', 'json', str(path)])
    streams = json.loads(raw)['streams']
    if len(streams) != 1:
        raise RuntimeError('Expected a single silent video stream.')
    track = streams[0]
    fps, w, h = settings['fps'], settings['width'], settings['height']
    if (track.get('codec_type'), track.get('codec_name'), track.get('width'),
        track.get('height'), track.get('nb_frames')) != ('video', 'h264', w, h, str(count)):
        raise RuntimeError(f'Unexpected H.264 stream, size or frame count in {path.name}.')
    tick = Fraction(track['time_base'])
    duration = tick * int(track['duration_ts'])
    # The 2.0 player uses a 24,000 tick time base for each intermediate MP4.
    # The final MP4 uses 1,000 ticks per frame, including at non-divisor rates.
    if final:
        if Fraction(track['avg_frame_rate']) != fps or duration * fps != count:
            raise RuntimeError('The movie frame rate or duration differs from the request.')
    elif tick != Fraction(1, 24000) or abs(duration - Fraction(count, fps)) > 2 * tick:
        raise RuntimeError(f'Unexpected timing for {path.name}.')
    raw = _run([soma.video_program('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
                '-map', '0:v:0', '-fps_mode', 'passthrough', '-enc_time_base', '-1',
                '-f', 'framecrc', 'pipe:1'])
    if f'#tb 0: {tick.numerator}/{tick.denominator}' not in raw or f'#dimensions 0: {w}x{h}' not in raw:
        raise RuntimeError('Decoded size or time base differs from the MP4 header.')
    checks = []
    for line in raw.splitlines():
        if not line or line.startswith('#'):
            continue
        row = line.split(',')
        pts = int(row[2])
        if abs(pts * tick * fps - len(checks)) > (0 if final else tick * fps):
            raise RuntimeError(f'Decoded frame {len(checks)} has an incorrect timestamp.')
        if int(row[4]) != w * h * 3 // 2:
            raise RuntimeError('Unexpected decoded frame size.')
        checks.append(row[5].strip())
    if len(checks) != count:
        raise RuntimeError(f'Expected {count} decoded frames and received {len(checks)}.')
    return checks


def _receipt(path, job, first, last):
    """Verify both the checkpoint record and its media bytes before reuse."""
    if path.is_symlink():
        return None
    try:
        entry = json.loads(path.read_text(encoding='utf8'))
        record_hash = entry.pop('record_sha256')
        if _fingerprint(entry) != record_hash:
            return None
        if (entry['job'], entry['first'], entry['last']) != (job, first, last):
            return None
        if not re.fullmatch(r'[a-z0-9-]+\.mp4', entry['file']):
            return None
        movie = path.parent / entry['file']
        if (movie.is_symlink() or not movie.is_file() or movie.stat().st_size != entry['bytes']
                or _sha(movie) != entry['sha256']):
            return None
        return entry
    except (FileNotFoundError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _publish(temp, folder, tag, job, first, last, checks):
    """Keep even a damaged previous copy separate from the replacement."""
    sha = _sha(temp)
    name = tag + '-' + sha[:16]
    for index in range(10000):
        dest = folder / (name + (f'-{index}' if index else '') + '.mp4')
        if not os.path.lexists(dest):
            temp.rename(dest)
            break
        if not dest.is_symlink() and dest.is_file() and _sha(dest) == sha:
            break
    else:
        raise RuntimeError('No unused output filename is available.')
    return dict(job=job, first=first, last=last, file=dest.name, bytes=dest.stat().st_size,
                sha256=sha, decoded_frames=len(checks), frame_checks_sha256=_fingerprint(checks))


def _save_receipt(path, entry):
    _write(path, dict(entry, record_sha256=_fingerprint(entry)))


def _join(folder, entries, settings, stage):
    fps = settings['fps']
    timescale = fps * 1000
    # The MP4 duration of a short segment can be rounded to milliseconds.
    # Supply exact boundaries to the demuxer. A short last group can also have
    # a different B-frame delay. Rebuild decode timestamps in packet order and
    # retain display order. No frame passes through another encoder.
    lines = ['ffconcat version 1.0']
    for item in entries:
        seconds = (item['last'] - item['first'] + 1) / fps
        lines.extend(['file ' + item['file'], f'duration {seconds:.9f}'])
    listing = folder / 'parts.ffconcat'
    if listing.is_symlink():
        raise ValueError('The export list must be local to this job.')
    listing.write_text('\n'.join(lines) + '\n', encoding='ascii')
    timing = (f'setts=pts=round(PTS*{fps}/24000)*1000:'
              f'dts=(round(STARTDTS*{fps}/24000)+N)*1000:'
              f'duration=1000:time_base=1/{timescale}')
    movie = stage / 'movie.mp4'
    _run([soma.video_program('ffmpeg'), '-nostdin', '-n', '-v', 'error', '-xerror', '-f', 'concat',
          '-safe', '1', '-i', str(listing), '-map', '0:v:0', '-an', '-c:v', 'copy',
          '-bsf:v', timing, '-video_track_timescale', str(timescale), '-movflags',
          '+faststart', str(movie)])
    checks = _decode(movie, settings, settings['last'] - settings['first'] + 1, final=True)
    for item in entries:
        start = item['first'] - settings['first']
        seq = checks[start:start + item['decoded_frames']]
        if _fingerprint(seq) != item['frame_checks_sha256']:
            raise RuntimeError(f"Decoded frames changed at the join near {item['first']}.")
    return movie, checks


def export(scene: Path, revision: str, out: Path, *, first: int, last: int, width: int,
           height: int, samples: int, fps: int, crf: int = 14, chunk: int = 24,
           max_chunks=None) -> dict:
    """Export an inclusive range. Repeat the same request to resume or recover."""
    started = time.perf_counter()
    if not isinstance(revision, str) or not revision.strip():
        raise ValueError('Supply a nonempty revision.')
    scene = soma.resolve(scene)
    meta = soma.inspect(scene, content=True)
    soma.integer(first, meta['first'], meta['last'])
    soma.integer(last, first, meta['last'])
    soma.dimensions(width, height)
    if width % 2 or height % 2:
        raise ValueError('The video needs even dimensions.')
    soma.integer(samples, 0, 512)
    soma.integer(fps, 1, 120)
    soma.integer(crf, 0, 40)
    soma.integer(chunk, 1, 500000)
    if max_chunks is not None:
        soma.integer(max_chunks, 0, 500000)
    frames = last - first + 1
    if chunk < frames:
        for line in scene.read_text(encoding='utf8').splitlines():
            row = line.split()
            if (len(row) >= 4 and row[0] == 'group' and row[3] == 'once'
                    and int(row[1]) <= last and int(row[2]) >= first):
                raise ValueError(f'A once-only pass needs an uninterrupted render. Set chunk to {frames}.')
    settings = dict(version=2, device=soma.device_mode(),revision=revision, scene_sha256=meta['revision'],
                    native_sha256=_sha(soma.NATIVE), first=first, last=last,
                    width=width, height=height, samples=samples, fps=fps, crf=crf, chunk=chunk)
    job = _fingerprint(settings)
    root = Path(out).resolve() / 'Exports'
    folder = root / job[:32]
    if root.resolve() != root or folder.resolve() != folder:
        raise ValueError('Export folders must stay inside the selected workspace.')
    folder.mkdir(exist_ok=True, parents=True)
    manifest = folder / 'manifest.json'
    total = (frames + chunk - 1) // chunk
    reused = rendered = 0

    def respond(entry=None, cached=False):
        reply = dict(complete=entry is not None, job=job, manifest=str(manifest),
                     total_chunks=total, reused_chunks=reused, rendered_chunks=rendered,
                     pending_chunks=total - reused - rendered, cached=cached,
                     elapsed_s=round(time.perf_counter() - started, 4), frames=frames,
                     first=first, last=last, width=width, height=height, fps=fps,
                     samples=samples, duration_s=round(frames / fps, 6))
        if entry is not None:
            reply.update(file=str(folder / entry['file']), bytes=entry['bytes'],
                         sha256=entry['sha256'], decoded_frames=entry['decoded_frames'])
        return reply

    def check_input():
        if (soma.inspect(scene, content=True)['revision'] != meta['revision']
                or _sha(soma.NATIVE) != settings['native_sha256']):
            raise RuntimeError('The scene or player changed during export. Retry with the latest revision.')

    with _exclusive(folder):
        complete = _receipt(manifest, job, first, last)
        if complete:
            reused = total
            return respond(complete, True)
        entries = []
        for index, a in enumerate(range(first, last + 1, chunk)):
            b = min(a + chunk - 1, last)
            tag = f'p{index:06d}'
            proof = folder / (tag + '.json')
            entry = _receipt(proof, job, a, b)
            if entry:
                reused += 1
            elif max_chunks is None or rendered < max_chunks:
                with tempfile.TemporaryDirectory(dir=folder, prefix='w') as tmp:
                    stage = Path(tmp)
                    target = stage / 'part.mp4'
                    info = soma.render(scene, a, b, width, height, samples, target,
                                        stage / 'part.log', exe=soma.NATIVE, fps=fps, crf=crf)
                    checks = _decode(target, settings, b - a + 1)
                    check_input()
                    entry = _publish(target, folder, tag, job, a, b, checks)
                    entry['render_s'] = info['elapsed_s']
                    _save_receipt(proof, entry)
                    rendered += 1
            if entry:
                entries.append(entry)
        summary = dict(job=job, settings=settings, total_chunks=total, ready_chunks=len(entries))
        if len(entries) < total or max_chunks == 0:
            _write(manifest, dict(summary, complete=False))
            return respond()
        with tempfile.TemporaryDirectory(dir=folder, prefix='w') as tmp:
            movie, checks = _join(folder, entries, settings, Path(tmp))
            check_input()
            entry = _publish(movie, folder, 'movie', job, first, last, checks)
            entry.update(summary, complete=True, render_s=round(sum(p['render_s'] for p in entries), 4))
            _save_receipt(manifest, entry)
        return respond(entry)

