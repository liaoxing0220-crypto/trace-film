#!/usr/bin/env python3
"""Shot-based still-photo previs. Coordinates live in a pre-cropped, unzoomed frame."""
import argparse
import csv
import json
import math
from contextlib import ExitStack, contextmanager
from pathlib import Path
import shutil
import subprocess
import tempfile

import cv2 as cv
import numpy as np

HERE = Path(__file__).resolve().parents[1]
cv.setNumThreads(2)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def image(path):
    require(path.is_file(), f"Photo missing: {path}")
    a = cv.imdecode(np.fromfile(path, dtype=np.uint8), cv.IMREAD_COLOR)
    require(a is not None, f"Cannot decode {path}")
    return a


def motion():
    samples = {}
    with (HERE / 'references' / 'motion.csv').open(encoding='utf-8-sig') as handle:
        for row in csv.DictReader(handle):
            z, x, y = (float(row[k]) for k in ('zoom', 'dx_px', 'dy_px'))
            samples.setdefault(int(row['shot']), []).append((z, x / 1920, y / 1080))
    return samples


def camera(shot, profiles):
    n = shot['frames']
    require(isinstance(n, int) and n > 0, 'Shot needs a positive integer frame count')
    if 'ref' in shot:
        require('camera' not in shot and shot['ref'] in range(1, 43),
                'Use either ref 1..42 or a custom camera')
        keys = np.array(profiles[shot['ref']], float)
    else:
        keys = np.array(shot.get('camera', [[1, 0, 0]]), float)
    require(keys.ndim == 2 and keys.shape[1] == 3 and len(keys), 'Expect camera rows [zoom, dx, dy]')
    t = np.linspace(0, len(keys)-1, n)
    values = np.column_stack([np.interp(t, np.arange(len(keys)), c) for c in keys.T])
    # Zoom is about frame center. Check both axes, allowing only tiny CSV round-off.
    margin = (values[:, 0] - 1) * .5 - np.max(abs(values[:, 1:]), axis=1)
    require(np.isfinite(values).all() and margin.min() >= -1e-5,
            f"Camera exposes border in {shot['file']}. Increase zoom or reduce offsets")
    return values


def key_shape(key, size):
    require(('arc' in key) != ('points' in key), 'Each key requires arc OR points')
    if 'arc' in key:
        x, y, rx, ry, start, stop = key['arc']
        require(rx > 0 and ry > 0 and abs(stop-start) > .001, 'Empty arc')
        a = np.deg2rad(np.linspace(start, stop, 241))
        p = np.column_stack([x+rx*np.cos(a), y+ry*np.sin(a)])
    else:
        p = np.array(key['points'], dtype=float)
    require(p.ndim == 2 and p.shape[1] == 2 and len(p) >= 2 and np.isfinite(p).all(), 'Bad polyline')
    p = p * size
    s = np.r_[0., np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    require(np.min(np.diff(s)) > 1e-5, 'Remove repeated successive points')
    return s / s[-1], p


def compile_stroke(stroke, size, length):
    keys = stroke['keys']
    frames = [row['f'] for row in keys]
    require(frames and all(isinstance(n, int) and 0 <= n < length for n in frames)
            and all(a < b for a, b in zip(frames, frames[1:])), 'Unordered or invalid path keys')
    # Share arc-length stations. Include all original vertices so corners survive.
    curves = [key_shape(k, size) for k in keys]
    pos = np.unique(np.round(np.concatenate([x for x, _ in curves]), 9))
    values = []
    for row, (s, p) in zip(keys, curves):
        attach = float(row.get('attach', 1))
        require(0 <= attach <= 1, 'attach is in 0..1')
        values.append((np.column_stack([np.interp(pos, s, c) for c in p.T]), attach))
    start, full = stroke['draw']
    end = stroke.get('end', length)
    fade = stroke.get('fade', 0)
    require(all(isinstance(v, int) for v in (start, full, end, fade)) and
            0 <= start <= full < end <= length and 0 <= fade <= end-full, 'Bad draw, end, or fade')
    width = float(stroke.get('width', .006))
    require(0 < width < .2, 'Width is a fraction of the short side')
    return frames, values, start, full, end, fade, width


def smooth(t):
    t = np.clip(t, 0., 1.)
    return t*t*(3.-2.*t)


def path_at(compiled, f, pose, size):
    frames, values, start, full, end, fade, width = compiled
    if f < start or f >= end:
        return None
    z, dx, dy = pose

    def project(i):
        p, follow = values[i]
        return p + follow * ((p - size*.5)*(z-1.) + size*[dx, dy])

    i = max(0, int(np.searchsorted(frames, f, side='right'))-1)
    p = project(i)
    if i+1 < len(values) and f > frames[i]:
        t = smooth((f-frames[i])/(frames[i+1]-frames[i]))
        p = p*(1.-t) + project(i+1)*t
    if f < full:
        if f == start:
            return None
        s = np.r_[0., np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        stop = smooth((f-start)/(full-start)) * s[-1]
        j = min(len(p)-1, int(np.searchsorted(s, stop, side='right')))
        u = (stop-s[j-1])/max(s[j]-s[j-1], 1e-9)
        p = np.vstack([p[:j], p[j-1]*(1-u)+p[j]*u])
    alpha = smooth((end-f)/fade) if fade else 1.
    thick = max(1, round(min(size)*width))
    require((p >= thick/2).all() and (p < size-thick/2).all(), f'Stroke outside frame {f}')
    return p, thick, int(round(255*alpha))


def transform(im, pose, width, height):
    z, dx, dy = pose
    mat = np.array([[z, 0, width*((1-z)*.5+dx)], [0, z, height*((1-z)*.5+dy)]])
    return cv.warpAffine(im, mat, (width, height), flags=cv.INTER_CUBIC,
                         borderMode=cv.BORDER_REPLICATE)


def draw_lines(lines, size, colour):
    w, h = size
    mask = np.zeros((h, w), np.uint8)
    for p, width, alpha in lines:
        single = np.zeros_like(mask)
        xy = np.rint(16*p).astype('int32')
        cv.polylines(single, [xy], False, alpha, width, cv.LINE_AA, shift=4)
        np.maximum(mask, single, out=mask)
    blur = max(.6, min(size)*.0023)
    shade = cv.GaussianBlur(mask, (0, 0), blur)
    shift = max(1, round(blur*.55))
    shade = np.roll(shade, shift, axis=0)
    shade[:shift] = 0
    alpha = cv.addWeighted(mask, 1., shade, .62, 0)
    lum = cv.divide(mask, alpha, scale=255)
    return cv.merge([*(cv.convertScaleAbs(lum, alpha=c/255.) for c in colour[::-1]), alpha])


def blend(a, overlay):
    x, y, w, h = cv.boundingRect(overlay[:, :, 3])
    if w and h:
        sl = np.s_[y:y+h, x:x+w]
        sub = overlay[sl]
        k = sub[:, :, 3:4].astype(np.float32)/255.
        a[sl] = np.rint(a[sl]*(1.-k)+sub[:, :, :3]*k).astype(np.uint8)
    return a


def encoder():
    path = shutil.which('ffmpeg')
    if path:
        return path
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


@contextmanager
def pipe(file, size, fps, seconds, credits='', audio=None):
    alpha = file.suffix == '.mov'
    cmd = [encoder(), '-v', 'error', '-nostdin', '-n', '-f', 'rawvideo', '-pix_fmt',
           'bgra' if alpha else 'bgr24', '-s', '%dx%d' % tuple(size), '-r', str(fps),
           '-i', '-']
    if audio and file.name == 'preview.mp4':
        cmd += ['-i', str(audio), '-map', '0:v:0', '-map', '1:a:0', '-c:a', 'aac',
                '-b:a', '192k', '-af', 'apad', '-t', str(seconds)]
    else:
        cmd += ['-an']
    cmd += ['-threads', '3', '-filter_threads', '2', '-vf',
           'scale=out_color_matrix=bt709:out_range=tv', '-color_range', 'tv',
           '-colorspace', 'bt709', '-color_trc', 'bt709', '-color_primaries', 'bt709']
    if alpha:
        cmd += ['-c:v', 'prores_ks', '-profile:v', '4', '-pix_fmt', 'yuva444p10le', '-alpha_bits', '16']
    else:
        cmd += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'fast', '-crf', '16',
                '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709',
                '-movflags', '+faststart', '-metadata', 'comment='+credits]
    proc = subprocess.Popen(cmd+[str(file)], stdin=subprocess.PIPE)
    try:
        yield proc.stdin
    finally:
        try:
            proc.stdin.close()
        finally:
            status = proc.wait()
        if status:
            raise RuntimeError(f'ffmpeg failed ({status}) writing {file.name}')


def prepare(plan, width):
    data = json.loads(plan.read_text(encoding='utf-8-sig'))
    fps = data['fps']
    require(isinstance(fps, int) and 1 <= fps <= 120, 'Use a whole-number fps in 1..120')
    w, h = data['size']
    require(all(isinstance(n, int) and n > 0 and n%2 == 0 for n in (w,h)), 'Use even dimensions')
    if width is not None:
        require(width > 0 and width%2 == 0, 'Preview width must be even')
        w, h = width, int(round(width*h/w/2)*2)
    require(min(w,h) >= 32, 'Frame too small')
    size = np.array([w,h])
    profiles = motion() if any('ref' in s for s in data['shots']) else {}
    credits = (plan.parent/data['credits']).read_text() if 'credits' in data else ''
    audio = plan.parent / data['audio'] if 'audio' in data else None
    require(audio is None or audio.is_file(), f"Audio file missing: {audio}")
    colour = data.get('rgb', [255, 253, 245])
    require(len(colour) == 3 and all(0 <= v <= 255 for v in colour), 'Bad RGB')
    clips = [(plan.parent/s['file'], camera(s,profiles)) for s in data['shots']]
    require(clips and data['strokes'], 'Need shots and strokes')
    n = sum(len(c) for _, c in clips)
    strokes = [compile_stroke(line, size, n) for line in data['strokes']]
    animation = []
    for file, cam in clips:
        im = image(file)
        if abs(im.shape[1]/im.shape[0]*h/w-1) > .005:
            raise ValueError(f'Crop {file.name} to the project aspect ratio before marking paths')
        for pose in cam:
            lines = [path_at(s, len(animation), pose, size) for s in strokes]
            animation.append([line for line in lines if line is not None])
    require(any(animation), 'Paths never appear')
    print(f'{len(clips)} shots, {n} frames / {fps} fps, {w}x{h}, {n/fps:.2f} s')
    return clips, animation, size, fps, colour, credits, audio


def render(args):
    clips, animation, size, fps, colour, credits, audio = prepare(args.plan.resolve(), args.width)
    if args.check:
        return
    require(args.out is not None, 'Set --out to a new folder, or use --check')
    files = ['preview.mp4'] + (['plate.mp4', 'strokes.mov'] if args.layers else [])
    args.out.mkdir(parents=True, exist_ok=True)
    require(not any((args.out/p).exists() for p in files), 'Output exists. Choose a fresh --out')
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        with ExitStack() as stack:
            streams = [stack.enter_context(pipe(Path(tmp)/p, size, fps, len(animation)/fps, credits, audio)) for p in files]
            f = 0
            for file, poses in clips:
                photo = image(file)
                if photo.shape[:2] != tuple(size[::-1]):
                    photo = cv.resize(photo, tuple(size), interpolation=cv.INTER_AREA if photo.shape[1] > size[0] else cv.INTER_CUBIC)
                for cam in poses:
                    plate = transform(photo, cam, *size)
                    top = draw_lines(animation[f], size, colour)
                    if args.layers:
                        streams[1].write(plate.tobytes())
                        streams[2].write(top.tobytes())
                    streams[0].write(blend(plate, top).tobytes())
                    f += 1
        for p in files:
            cap = cv.VideoCapture(str(Path(tmp)/p))
            require(cap.isOpened() and round(cap.get(cv.CAP_PROP_FRAME_COUNT)) == f, f'Check {p}')
            cap.release()
        for p in files:
            (Path(tmp)/p).rename(args.out/p)
    print(args.out.resolve())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--width', type=int)
    parser.add_argument('--layers', action='store_true', help='Also export clean plate and ProRes 4444 line matte')
    parser.add_argument('--check', action='store_true', help='Preflight all frames and sources, without encoding')
    cli = parser.parse_args()
    try:
        render(cli)
    except (ValueError, KeyError, OSError, RuntimeError, ImportError, TypeError) as exc:
        parser.error(str(exc))

