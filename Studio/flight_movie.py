"""Export a native Soma film. Set SOMA_VIDEO_ENCODER to auto, h264_nvenc or libx264.

The optional PCM WAV can cover the complete scene or only the selected frames.
The caller owns the scene, the movie name and the adjacent .native.log path.
"""
from fractions import Fraction
from pathlib import Path
import json
import os
import shutil
import subprocess as sp
import tempfile
import time
import wave


def _audio(path, fps, lo, hi, first, last):
    with wave.open(str(path), 'rb') as wav:
        hz, total = wav.getframerate(), wav.getnframes()
        if wav.getcomptype() != 'NONE' or wav.getnchannels() not in (1, 2):
            raise ValueError('Use a mono or stereo PCM WAV')
        if total:
            wav.setpos(total - 1)
            if len(wav.readframes(1)) != wav.getsampwidth() * wav.getnchannels():
                raise ValueError('Truncated WAV data')
    selected = (last - first + 1) * hz / fps
    complete = (hi - lo + 1) * hz / fps
    if abs(total - selected) <= 1:
        return []
    if abs(total - complete) > 1:
        raise ValueError(f'WAV contains {total} samples per channel. Expected {round(selected)} for the cut or {round(complete)} for the scene')
    start = round((first - lo) * hz / fps)
    end = round((last - lo + 1) * hz / fps)
    return ['-af', f'atrim=start_sample={start}:end_sample={end},asetpts=PTS-STARTPTS']


def _encoder(ffmpeg, size):
    choice = os.getenv('SOMA_VIDEO_ENCODER', 'auto').strip().lower()
    if choice not in ('auto', 'h264_nvenc', 'libx264'):
        raise ValueError('SOMA_VIDEO_ENCODER must be auto, h264_nvenc or libx264')
    accelerated = ['-c:v', 'h264_nvenc', '-preset', 'p6', '-rc', 'vbr', '-cq', '15',
                   '-rc-lookahead', '0', '-bf', '2', '-surfaces', '8', '-b:v', '0']
    if choice == 'h264_nvenc':
        return accelerated
    if choice == 'auto':
        # A listed hardware codec can still fail to load the graphics driver.
        # Check one synthetic frame in memory before starting the native job.
        try:
            test = sp.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                           'color=size=' + size, '-frames:v', '1', *accelerated,
                           '-f', 'null', '-'], stdout=sp.DEVNULL, stderr=sp.PIPE, timeout=20)
            if not test.returncode:
                return accelerated
        except sp.TimeoutExpired:
            pass
    return ['-c:v', 'libx264', '-threads:v', '4', '-preset', 'fast', '-crf', '16']


def _verify(ffprobe, path, width, height, frames, fps, sound):
    info = json.loads(sp.check_output([
        ffprobe, '-v', 'error', '-count_packets', '-show_entries',
        'stream=codec_type,codec_name,width,height,avg_frame_rate,time_base,start_pts,duration_ts,nb_read_packets,sample_rate',
        '-of', 'json', str(path)]))
    streams = info['streams']
    if len(streams) != 1 + int(sound):
        raise RuntimeError('Unexpected number of output streams')
    video = streams[0]
    duration = frames / fps
    def seconds(stream):
        return int(stream['duration_ts']) * Fraction(stream['time_base'])
    if (video['codec_name'] != 'h264' or (video['width'], video['height']) != (width, height)
            or int(video['nb_read_packets']) != frames or int(video['start_pts']) != 0
            or Fraction(video['avg_frame_rate']) != fps or seconds(video) != duration):
        raise RuntimeError(f'Unexpected video timing, count or dimensions: {video}')
    if sound:
        audio = streams[1]
        if (audio['codec_name'] != 'aac' or int(audio['sample_rate']) != 48000
                or int(audio['start_pts']) != 0 or abs(seconds(audio) - duration) > Fraction(1, 500)):
            raise RuntimeError(f'Unexpected audio format or timing: {audio}')
    return streams


def movie(player, scene, width, first, last, rate, out, audio=None):
    """Write a verified MP4 and return the measured settings and native timing."""
    player, scene = Path(player).resolve(strict=True), Path(scene).resolve(strict=True)
    out = Path(out).absolute()
    log = out.with_suffix('.native.log')
    if out.suffix.lower() != '.mp4':
        raise ValueError('Choose an MP4 output')
    for path in (out, log):
        if os.path.lexists(path):
            raise FileExistsError(path)
    if width not in (960, 1280, 1920, 2560, 3840):
        raise ValueError('Unsupported movie width')
    try:
        fps = Fraction(str(rate))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError('Use a positive frame rate such as 24000/1001') from exc
    if fps <= 0 or max(fps.numerator, fps.denominator) > 2147483647:
        raise ValueError('Frame rate is outside the supported rational range')
    ranges = [t for t in map(str.split, scene.read_text(encoding='utf-8-sig').splitlines()) if t and t[0] == 'range']
    if len(ranges) != 1 or len(ranges[0]) < 3:
        raise ValueError('Expected one scene range')
    lo, hi = map(int, ranges[0][1:3])
    if not 0 <= lo <= first <= last <= hi <= 499999:
        raise ValueError(f'Choose an inclusive frame range between {lo} and {hi}')
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        raise RuntimeError('Add ffmpeg and ffprobe to PATH')
    height, frames = width * 9 // 16, last - first + 1
    size = f'{width}x{height}'
    inputs, sound = [], ['-an']
    if audio is not None:
        audio = Path(audio).resolve(strict=True)
        inputs = ['-i', str(audio)]
        sound = ['-map', '1:a:0', *_audio(audio, fps, lo, hi, first, last),
                 '-c:a', 'aac', '-b:a', '192k', '-ar', '48000']
    codec = _encoder(ffmpeg, size)
    native = [str(player), str(scene), '--film', size, '0', str(first), str(last)]
    encode = [ffmpeg, '-nostdin', '-n', '-v', 'error', '-xerror', '-f', 'rawvideo',
              '-pix_fmt', 'rgba', '-video_size', size, '-framerate', str(fps),
              '-i', 'pipe:0', *inputs, '-map', '0:v:0', *sound, '-filter_threads', '1',
              '-vf', 'scale=out_color_matrix=bt709,format=yuv420p', '-colorspace', 'bt709',
              '-color_trc', 'bt709', '-color_primaries', 'bt709', *codec,
              '-g', str(max(1, round(fps * 2))), '-fps_mode:v', 'passthrough',
              '-enc_time_base:v', f'{fps.denominator}:{fps.numerator}',
              '-video_track_timescale', str(fps.numerator), '-movflags', '+faststart']
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='soma-', dir=out.parent) as work:
        part = Path(work) / 'movie.mp4'
        with log.open('xb') as err:
            started = time.perf_counter()
            with sp.Popen(native, stdout=sp.PIPE, stderr=err, env={**os.environ, 'SOMA_METRICS': '1'}) as proc:
                try:
                    writer = sp.run([*encode, str(part)], stdin=proc.stdout, stderr=sp.PIPE)
                    if writer.returncode:
                        raise RuntimeError(f'Encoder failed. See {log}. ' + writer.stderr.decode('utf-8', 'replace')[-1600:])
                    if proc.wait(timeout=60):
                        raise RuntimeError(f'Soma failed. See {log}')
                finally:
                    proc.stdout.close()
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            elapsed = time.perf_counter() - started
        metrics = [json.loads(line[13:]) for line in log.read_text(errors='replace').splitlines()
                   if line.startswith('SOMA_METRICS ')]
        if (len(metrics) != 1 or not metrics[0].get('ok') or metrics[0].get('frames') != frames
                or metrics[0].get('first') != first or metrics[0].get('last') != last):
            raise RuntimeError(f'Incomplete native render. See {log}')
        streams = _verify(ffprobe, part, width, height, frames, fps, audio is not None)
        # Publish only after validation. Never replace an output from another job.
        if os.name == 'nt':
            part.rename(out)
        else:
            os.link(part, out)
    return dict(ok=True, file=str(out), log=str(log), first=first, last=last, frames=frames,
                resolution=[width, height], rate=str(fps), seconds=elapsed,
                duration_s=float(frames / fps), encoder=codec[1], native=metrics[0], streams=streams)
