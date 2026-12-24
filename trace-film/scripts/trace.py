#!/usr/bin/env python3
"""Shot-based still-photo previs. Coordinates live in the project-aspect (post-crop), unzoomed frame."""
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


def image(path, unchanged=False):
    require(path.is_file(), f"Photo missing: {path}")
    flag = cv.IMREAD_UNCHANGED if unchanged else cv.IMREAD_COLOR
    a = cv.imdecode(np.fromfile(path, dtype=np.uint8), flag)
    require(a is not None, f"Cannot decode {path}")
    return a


def load_shot_image(path, shot, size):
    """Load shot photo, applying optional [cx, cy, zoom] crop or enforcing project aspect ratio."""
    im = image(path)
    w, h = int(size[0]), int(size[1])
    ih, iw = im.shape[:2]
    if 'crop' in shot:
        crop = shot['crop']
        require(isinstance(crop, (list, tuple)) and len(crop) == 3,
                f"crop must be [cx, cy, zoom] in {shot['file']}")
        cx, cy, zoom = (float(v) for v in crop)
        require(all(math.isfinite(v) for v in (cx, cy, zoom)) and
                0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0 and zoom >= 1.0,
                f"Invalid crop [cx, cy, zoom] in {shot['file']}: cx/cy in 0..1, zoom >= 1")
        target_ar = w / h
        if iw / ih >= target_ar:
            ch = ih / zoom
            cw = ch * target_ar
        else:
            cw = iw / zoom
            ch = cw / target_ar
        cw, ch = min(cw, float(iw)), min(ch, float(ih))
        # Clamp crop center so the crop box always stays inside the source image.
        px = min(max(cx * iw, cw * 0.5), iw - cw * 0.5)
        py = min(max(cy * ih, ch * 0.5), ih - ch * 0.5)
        x0 = max(0, int(round(px - cw * 0.5)))
        y0 = max(0, int(round(py - ch * 0.5)))
        x1 = min(iw, max(x0 + 1, int(round(px + cw * 0.5))))
        y1 = min(ih, max(y0 + 1, int(round(py + ch * 0.5))))
        im = im[y0:y1, x0:x1]
    else:
        if abs(iw / ih * h / w - 1.0) > 0.005:
            raise ValueError(
                f"Crop {path.name} to the project aspect ratio before marking paths, or add \"crop\": [cx, cy, zoom]")
    if im.shape[:2] != (h, w):
        interp = cv.INTER_AREA if im.shape[1] >= w else cv.INTER_CUBIC
        im = cv.resize(im, (w, h), interpolation=interp)
    return im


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
    t = np.linspace(0, len(keys) - 1, n)
    values = np.column_stack([np.interp(t, np.arange(len(keys)), c) for c in keys.T])
    # Zoom is about frame center. Check both axes, allowing only tiny CSV round-off.
    margin = (values[:, 0] - 1) * 0.5 - np.max(abs(values[:, 1:]), axis=1)
    require(np.isfinite(values).all() and margin.min() >= -1e-5,
            f"Camera exposes border in {shot['file']}. Increase zoom or reduce offsets")
    return values


def _arc_length(p):
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    require(len(s) >= 2 and s[-1] > 1e-5, 'Degenerate polyline')
    return s / s[-1]


def key_shape(key, size):
    require(('arc' in key) != ('points' in key), 'Each key requires arc OR points')
    if 'arc' in key:
        x, y, rx, ry, start, stop = key['arc']
        require(rx > 0 and ry > 0 and abs(stop - start) > 0.001, 'Empty arc')
        a = np.deg2rad(np.linspace(start, stop, 241))
        p = np.column_stack([x + rx * np.cos(a), y + ry * np.sin(a)])
    else:
        p = np.array(key['points'], dtype=float)
    require(p.ndim == 2 and p.shape[1] == 2 and len(p) >= 2 and np.isfinite(p).all(), 'Bad polyline')
    p = p * size
    s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    require(np.min(np.diff(s)) > 1e-5, 'Remove repeated successive points')
    return s / s[-1], p


def _is_closed(p, size):
    return len(p) >= 4 and float(np.linalg.norm(p[0] - p[-1])) < float(min(size)) * 0.005


def _resample_periodic(s, p, m):
    u = np.linspace(0.0, 1.0, m, endpoint=False)
    return np.column_stack([np.interp(u, s, p[:, 0]), np.interp(u, s, p[:, 1])])


def _rotate_closed_exact(s, p, s0):
    """Cyclically shift a closed polyline's start to arc-length s0 while preserving all original corners."""
    s0 = float(s0) % 1.0
    if s0 < 1e-6 or 1.0 - s0 < 1e-6:
        return s, p
    p0 = np.array([np.interp(s0, s, p[:, 0]), np.interp(s0, s, p[:, 1])], dtype=float)
    open_s = s[:-1]
    open_p = p[:-1]
    after = open_p[open_s > s0 + 1e-7]
    before = open_p[open_s < s0 - 1e-7]
    # Include the original seam vertex if it sits strictly before s0 (already at open_s == 0).
    parts = [p0[None, :]]
    if len(after):
        parts.append(after)
    if len(before):
        parts.append(before)
    parts.append(p0[None, :])
    new_p = np.vstack(parts)
    # Remove any accidental near-duplicate consecutive vertices.
    seg = np.linalg.norm(np.diff(new_p, axis=0), axis=1)
    keep = np.r_[True, seg > 1e-5]
    new_p = new_p[keep]
    if float(np.linalg.norm(new_p[0] - new_p[-1])) > 1e-5:
        new_p = np.vstack([new_p, new_p[0:1]])
    return _arc_length(new_p), new_p


def _align_closed_pair(prev_s, prev_p, curr_s, curr_p, m=128):
    """Pick cyclic start offset and winding direction for curr that minimizes point-to-point distance to prev."""
    ref = _resample_periodic(prev_s, prev_p, m)
    best = (float('inf'), False, 0.0)
    for rev in (False, True):
        cand_p = curr_p[::-1] if rev else curr_p
        cand_s = _arc_length(cand_p) if rev else curr_s
        pts = _resample_periodic(cand_s, cand_p, m)
        for k in range(m):
            shifted = np.roll(pts, -k, axis=0)
            dist = float(np.mean(np.linalg.norm(ref - shifted, axis=1)))
            if dist < best[0]:
                best = (dist, rev, k / m)
    _, rev, s0 = best
    out_p = curr_p[::-1] if rev else curr_p
    out_s = _arc_length(out_p) if rev else curr_s
    return _rotate_closed_exact(out_s, out_p, s0)


def compile_stroke(stroke, size, length):
    keys = stroke['keys']
    frames = [row['f'] for row in keys]
    require(frames and all(isinstance(n, int) and 0 <= n < length for n in frames)
            and all(a < b for a, b in zip(frames, frames[1:])), 'Unordered or invalid path keys')
    curves = [key_shape(k, size) for k in keys]
    align = stroke.get('align', True)
    require(isinstance(align, bool), 'align must be boolean')
    if align and len(curves) > 1:
        for i in range(1, len(curves)):
            ps, pp = curves[i - 1]
            cs, cp = curves[i]
            if _is_closed(pp, size) and _is_closed(cp, size):
                curves[i] = _align_closed_pair(ps, pp, cs, cp)
    # Share arc-length stations. Include all original vertices so corners survive.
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
            0 <= start <= full < end <= length and 0 <= fade <= end - full, 'Bad draw, end, or fade')
    width = float(stroke.get('width', 0.006))
    require(0 < width < 0.2, 'Width is a fraction of the short side')
    taper = stroke.get('taper', [1.0, 1.0])
    require(isinstance(taper, (list, tuple)) and len(taper) == 2, 'taper must be [start_ratio, end_ratio]')
    t0, t1 = float(taper[0]), float(taper[1])
    require(0.0 <= t0 <= 1.0 and 0.0 <= t1 <= 1.0, 'taper ratios must be in 0..1')
    return frames, values, start, full, end, fade, width, (t0, t1)


def smooth(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def path_at(compiled, f, pose, size, global_alpha=1.0):
    frames, values, start, full, end, fade, width, taper = compiled
    if f < start or f >= end or global_alpha <= 1e-4:
        return None
    z, dx, dy = pose

    def project(i):
        p, follow = values[i]
        return p + follow * ((p - size * 0.5) * (z - 1.0) + size * [dx, dy])

    i = max(0, int(np.searchsorted(frames, f, side='right')) - 1)
    p = project(i)
    if i + 1 < len(values) and f > frames[i]:
        t = smooth((f - frames[i]) / (frames[i + 1] - frames[i]))
        p = p * (1.0 - t) + project(i + 1) * t
    if f < full:
        if f == start:
            return None
        s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        stop = smooth((f - start) / (full - start)) * s[-1]
        j = min(len(p) - 1, int(np.searchsorted(s, stop, side='right')))
        u = (stop - s[j - 1]) / max(s[j] - s[j - 1], 1e-9)
        p = np.vstack([p[:j], p[j - 1] * (1 - u) + p[j] * u])
    alpha = (smooth((end - f) / fade) if fade else 1.0) * global_alpha
    thick = max(1, round(min(size) * width))
    require((p >= thick / 2).all() and (p < size - thick / 2).all(), f'Stroke outside frame {f}')
    return p, thick, int(round(255 * alpha)), taper


def transform(im, pose, width, height):
    z, dx, dy = pose
    mat = np.array([[z, 0, width * ((1 - z) * 0.5 + dx)], [0, z, height * ((1 - z) * 0.5 + dy)]])
    return cv.warpAffine(im, mat, (width, height), flags=cv.INTER_CUBIC,
                         borderMode=cv.BORDER_REPLICATE)


def _draw_tapered_polyline(mask, p, width, alpha, taper):
    """Render an anti-aliased tapered stroke with smooth width ramp near both ends."""
    t0, t1 = taper
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    total = float(seg.sum())
    if total < 1e-5:
        return
    # Subdivide into ~2.5px steps so taper transitions smoothly even on long straight segments.
    steps = max(len(p), min(800, int(math.ceil(total / 2.5)) + 1))
    s = np.r_[0.0, np.cumsum(seg)] / total
    u = np.unique(np.concatenate([s, np.linspace(0.0, 1.0, steps)]))
    pts = np.column_stack([np.interp(u, s, p[:, 0]), np.interp(u, s, p[:, 1])])
    # Smooth ramp over first/last 25% of arc length.
    ramp = 0.25
    w_scale = np.ones_like(u)
    if t0 < 1.0:
        w_scale = np.minimum(w_scale, t0 + (1.0 - t0) * smooth(u / ramp))
    if t1 < 1.0:
        w_scale = np.minimum(w_scale, t1 + (1.0 - t1) * smooth((1.0 - u) / ramp))
    radii = np.maximum(0.5, 0.5 * width * w_scale)

    for k in range(len(pts) - 1):
        a, b = pts[k], pts[k + 1]
        d = b - a
        L = float(math.hypot(d[0], d[1]))
        ra, rb = float(radii[k]), float(radii[k + 1])
        if L > 1e-4:
            nx, ny = -d[1] / L, d[0] / L
            quad = np.array([
                [a[0] + nx * ra, a[1] + ny * ra],
                [b[0] + nx * rb, b[1] + ny * rb],
                [b[0] - nx * rb, b[1] - ny * rb],
                [a[0] - nx * ra, a[1] - ny * ra],
            ])
            cv.fillConvexPoly(mask, np.rint(16 * quad).astype('int32'), alpha, cv.LINE_AA, shift=4)
        cv.circle(mask, (int(round(16 * a[0])), int(round(16 * a[1]))),
                  max(1, int(round(16 * ra))), alpha, -1, cv.LINE_AA, shift=4)
    cv.circle(mask, (int(round(16 * pts[-1][0])), int(round(16 * pts[-1][1]))),
              max(1, int(round(16 * float(radii[-1])))), alpha, -1, cv.LINE_AA, shift=4)


def draw_lines(lines, size, colour):
    w, h = size
    mask = np.zeros((h, w), np.uint8)
    for p, width, alpha, taper in lines:
        single = np.zeros_like(mask)
        if taper[0] >= 0.999 and taper[1] >= 0.999:
            xy = np.rint(16 * p).astype('int32')
            cv.polylines(single, [xy], False, alpha, width, cv.LINE_AA, shift=4)
        else:
            _draw_tapered_polyline(single, p, width, alpha, taper)
        np.maximum(mask, single, out=mask)
    blur = max(0.6, min(size) * 0.0023)
    shade = cv.GaussianBlur(mask, (0, 0), blur)
    shift = max(1, round(blur * 0.55))
    shade = np.roll(shade, shift, axis=0)
    shade[:shift] = 0
    alpha = cv.addWeighted(mask, 1.0, shade, 0.62, 0)
    lum = cv.divide(mask, alpha, scale=255)
    return cv.merge([*(cv.convertScaleAbs(lum, alpha=c / 255.0) for c in colour[::-1]), alpha])


def blend(a, overlay):
    x, y, w, h = cv.boundingRect(overlay[:, :, 3])
    if w and h:
        sl = np.s_[y:y + h, x:x + w]
        sub = overlay[sl]
        k = sub[:, :, 3:4].astype(np.float32) / 255.0
        a[sl] = np.rint(a[sl] * (1.0 - k) + sub[:, :, :3] * k).astype(np.uint8)
    return a


def _alpha_composite_bgra(dst, src, cx, cy, opacity):
    """Straight-alpha composite BGRA src centered at (cx, cy) onto BGRA dst with opacity."""
    if opacity <= 1e-4:
        return
    dh, dw = dst.shape[:2]
    sh, sw = src.shape[:2]
    x0 = int(round(cx - sw * 0.5))
    y0 = int(round(cy - sh * 0.5))
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(dw, x0 + sw), min(dh, y0 + sh)
    if dx0 >= dx1 or dy0 >= dy1:
        return
    sub = src[dy0 - y0:dy1 - y0, dx0 - x0:dx1 - x0]
    sa = (sub[:, :, 3:4].astype(np.float32) / 255.0) * float(opacity)
    sc = sub[:, :, :3].astype(np.float32)
    reg = dst[dy0:dy1, dx0:dx1]
    da = reg[:, :, 3:4].astype(np.float32) / 255.0
    dc = reg[:, :, :3].astype(np.float32)
    out_a = sa + da * (1.0 - sa)
    out_c = np.where(out_a > 1e-5, (sc * sa + dc * da * (1.0 - sa)) / np.maximum(out_a, 1e-5), 0.0)
    reg[:, :, :3] = np.clip(np.rint(out_c), 0, 255).astype(np.uint8)
    reg[:, :, 3:4] = np.clip(np.rint(out_a * 255.0), 0, 255).astype(np.uint8)


def _render_endcard_text(text, font_path, font_px, rgb):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise ImportError(
            'endcard.text requires Pillow for font rendering. Install it with: pip install pillow'
        ) from exc
    require(font_path is not None and Path(font_path).is_file(),
            f'Endcard font file missing: {font_path}')
    font = ImageFont.truetype(str(font_path), max(8, int(round(font_px))))
    lines = text.splitlines() or [text]
    line_boxes = [font.getbbox(ln) if ln else (0, 0, 0, font_px) for ln in lines]
    line_ws = [b[2] - b[0] for b in line_boxes]
    line_hs = [max(b[3] - b[1], int(round(font_px * 0.9))) for b in line_boxes]
    gap = int(round(font_px * 0.35))
    pad = max(16, int(round(font_px * 0.45)))
    cw = max(line_ws, default=0) + 2 * pad
    ch = sum(line_hs) + gap * max(0, len(lines) - 1) + 2 * pad
    mask_im = Image.new('L', (cw, ch), 0)
    draw = ImageDraw.Draw(mask_im)
    y = pad
    for ln, lw, lh, b in zip(lines, line_ws, line_hs, line_boxes):
        x = (cw - lw) // 2 - b[0]
        if ln:
            draw.text((x, y - b[1]), ln, fill=255, font=font)
        y += lh + gap
    mask = np.array(mask_im, dtype=np.uint8)
    blur = max(1.5, font_px * 0.07)
    shade = cv.GaussianBlur(mask, (0, 0), blur)
    shift = max(1, int(round(blur * 0.6)))
    shade = np.roll(shade, shift, axis=0)
    shade[:shift] = 0
    alpha = cv.addWeighted(mask, 1.0, shade, 0.58, 0)
    lum = cv.divide(mask, alpha, scale=255)
    return cv.merge([*(cv.convertScaleAbs(lum, alpha=c / 255.0) for c in rgb[::-1]), alpha])


def _find_default_font():
    candidates = [
        '/System/Library/Fonts/STHeiti Medium.ttc',
        '/System/Library/Fonts/Hiragino Sans GB.ttc',
        '/System/Library/Fonts/Helvetica.ttc',
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        'C:/Windows/Fonts/msyh.ttc',
        'C:/Windows/Fonts/arial.ttf',
    ]
    for p in candidates:
        if Path(p).is_file():
            return Path(p)
    return None


def compile_endcard(ec, plan_dir, size, length):
    if not ec:
        return None
    require(isinstance(ec, dict), 'endcard must be an object')
    start = ec['start']
    require(isinstance(start, int) and 0 <= start < length, 'endcard.start must be an integer frame in range')
    clear_strokes = ec.get('clear_strokes', True)
    require(isinstance(clear_strokes, bool), 'endcard.clear_strokes must be boolean')
    clear_fade = ec.get('clear_fade', 6)
    require(isinstance(clear_fade, int) and clear_fade >= 0, 'endcard.clear_fade must be integer >= 0')

    w, h = int(size[0]), int(size[1])
    img_layer = None
    img_pos = (w * 0.5, h * 0.42)
    img_fade = (start, min(length - 1, start + 15))
    if 'image' in ec and ec['image']:
        raw = image(plan_dir / ec['image'], unchanged=True)
        if raw.ndim == 2:
            raw = cv.cvtColor(raw, cv.COLOR_GRAY2BGRA)
        elif raw.shape[2] == 3:
            raw = cv.cvtColor(raw, cv.COLOR_BGR2BGRA)
        box = ec.get('image_box', [0.5, 0.42, 0.30])
        require(isinstance(box, (list, tuple)) and len(box) == 3, 'endcard.image_box must be [cx, cy, h_frac]')
        cx, cy, hf = (float(v) for v in box)
        require(0 < hf <= 1.0, 'endcard.image_box height fraction must be in (0, 1]')
        th = max(2, int(round(h * hf)))
        tw = max(2, int(round(raw.shape[1] * (th / raw.shape[0]))))
        interp = cv.INTER_AREA if raw.shape[0] >= th else cv.INTER_CUBIC
        img_layer = cv.resize(raw, (tw, th), interpolation=interp)
        img_pos = (cx * w, cy * h)
        if 'image_fade' in ec:
            f0, f1 = ec['image_fade']
            require(isinstance(f0, int) and isinstance(f1, int) and 0 <= f0 <= f1 < length, 'Bad endcard.image_fade')
            img_fade = (f0, f1)

    txt_layer = None
    txt_pos = (w * 0.5, h * 0.72)
    txt_fade = (min(length - 1, start + 10), min(length - 1, start + 25))
    if 'text' in ec and ec['text']:
        if ec.get('font'):
            font_p = Path(ec['font'])
            if not font_p.is_absolute():
                font_p = plan_dir / font_p
        else:
            font_p = _find_default_font()
            require(font_p is not None, 'Specify endcard.font pointing to a .ttf/.ttc/.otf font file')
        tpos = ec.get('text_pos', [0.5, 0.72])
        require(isinstance(tpos, (list, tuple)) and len(tpos) == 2, 'endcard.text_pos must be [cx, cy]')
        tsize = float(ec.get('text_size', 0.06))
        require(0 < tsize < 0.5, 'endcard.text_size is a fraction of the short side')
        trgb = ec.get('text_rgb', [255, 252, 245])
        require(len(trgb) == 3 and all(0 <= v <= 255 for v in trgb), 'Bad endcard.text_rgb')
        txt_layer = _render_endcard_text(str(ec['text']), font_p, min(w, h) * tsize, trgb)
        txt_pos = (float(tpos[0]) * w, float(tpos[1]) * h)
        if 'text_fade' in ec:
            f0, f1 = ec['text_fade']
            require(isinstance(f0, int) and isinstance(f1, int) and 0 <= f0 <= f1 < length, 'Bad endcard.text_fade')
            txt_fade = (f0, f1)

    return {
        'start': start, 'clear_strokes': clear_strokes, 'clear_fade': clear_fade,
        'img_layer': img_layer, 'img_pos': img_pos, 'img_fade': img_fade,
        'txt_layer': txt_layer, 'txt_pos': txt_pos, 'txt_fade': txt_fade,
    }


def endcard_stroke_alpha(ec, f):
    if not ec or not ec['clear_strokes'] or f < ec['start']:
        return 1.0
    if ec['clear_fade'] == 0:
        return 0.0
    return float(1.0 - smooth((f - ec['start']) / ec['clear_fade']))


def draw_endcard(ec, f, size):
    w, h = int(size[0]), int(size[1])
    out = np.zeros((h, w, 4), np.uint8)
    if not ec or f < ec['start']:
        return out
    if ec['img_layer'] is not None:
        f0, f1 = ec['img_fade']
        if f >= f0:
            op = 1.0 if f1 == f0 else float(smooth((f - f0) / (f1 - f0)))
            _alpha_composite_bgra(out, ec['img_layer'], *ec['img_pos'], op)
    if ec['txt_layer'] is not None:
        f0, f1 = ec['txt_fade']
        if f >= f0:
            op = 1.0 if f1 == f0 else float(smooth((f - f0) / (f1 - f0)))
            _alpha_composite_bgra(out, ec['txt_layer'], *ec['txt_pos'], op)
    return out


def _annotate_grid(im, label):
    """Overlay a semi-transparent 0.05 normalized coordinate grid onto an unzoomed plate."""
    h, w = im.shape[:2]
    ov = im.copy()
    thick_major = max(1, round(min(w, h) / 720))
    for i in range(1, 20):
        x = int(round(w * i / 20.0))
        y = int(round(h * i / 20.0))
        major = (i % 2 == 0)
        col = (0, 240, 255) if major else (175, 220, 220)
        t = thick_major if major else 1
        cv.line(ov, (x, 0), (x, h), col, t, cv.LINE_AA)
        cv.line(ov, (0, y), (w, y), col, t, cv.LINE_AA)
    out = cv.addWeighted(im, 0.58, ov, 0.42, 0)
    scale = max(0.42, min(w, h) / 1400.0)
    ft = max(1, round(scale * 2.2))
    for i in range(2, 20, 2):
        x = int(round(w * i / 20.0))
        y = int(round(h * i / 20.0))
        txt = f'{i * 0.05:.1f}'
        for pos in ((x + 4, int(24 * scale + 10)), (6, y - 5)):
            cv.putText(out, txt, pos, cv.FONT_HERSHEY_SIMPLEX, scale, (10, 10, 10), ft + 2, cv.LINE_AA)
            cv.putText(out, txt, pos, cv.FONT_HERSHEY_SIMPLEX, scale, (0, 245, 255), ft, cv.LINE_AA)
    cv.rectangle(out, (0, h - int(36 * scale + 12)), (min(w, int(len(label) * 16 * scale + 28)), h), (12, 12, 12), -1)
    cv.putText(out, label, (10, h - int(10 * scale + 4)), cv.FONT_HERSHEY_SIMPLEX, scale * 1.1,
               (120, 255, 140), ft, cv.LINE_AA)
    return out


def export_grids(grid_dir, clips, size):
    grid_dir.mkdir(parents=True, exist_ok=True)
    thumbs = []
    tw = 480
    th = max(2, int(round(tw * size[1] / size[0])))
    for idx, (path, shot, _) in enumerate(clips, 1):
        im = load_shot_image(path, shot, size)
        label = f'{idx:02d} {path.name}'
        gridded = _annotate_grid(im, label)
        dest = grid_dir / f'{idx:02d}_{path.stem}.jpg'
        ok, buf = cv.imencode('.jpg', gridded, [cv.IMWRITE_JPEG_QUALITY, 90])
        require(ok, f'Failed encoding grid {dest}')
        dest.write_bytes(buf.tobytes())
        thumbs.append(cv.resize(gridded, (tw, th), interpolation=cv.INTER_AREA))
    cols = min(4, len(thumbs))
    while len(thumbs) % cols != 0:
        thumbs.append(np.zeros((th, tw, 3), np.uint8))
    sheet = np.vstack([np.hstack(thumbs[i:i + cols]) for i in range(0, len(thumbs), cols)])
    ov_path = grid_dir / 'overview.jpg'
    ok, buf = cv.imencode('.jpg', sheet, [cv.IMWRITE_JPEG_QUALITY, 90])
    require(ok, f'Failed encoding {ov_path}')
    ov_path.write_bytes(buf.tobytes())
    print(f'Grids written to {grid_dir.resolve()} ({len(clips)} shots + overview.jpg)')


def select_contact_frames(clips, strokes_raw, endcard, n):
    """Select key QC frames: cut-2, cut, cut+2 for every cut, stroke draw completion frames, endcard & final frame."""
    tags = {}

    def mark(f, tag):
        f = max(0, min(n - 1, int(f)))
        tags.setdefault(f, [])
        if tag not in tags[f]:
            tags[f].append(tag)

    mark(0, 'start')
    offset = 0
    for idx, (_, _, poses) in enumerate(clips):
        if idx > 0:
            mark(offset - 2, f'c{idx:02d}-2')
            mark(offset, f'c{idx:02d}')
            mark(offset + 2, f'c{idx:02d}+2')
        offset += len(poses)
    for idx, s in enumerate(strokes_raw, 1):
        mark(s['draw'][1], f'draw{idx}')
    if endcard:
        mark(endcard['start'], 'ec-start')
        if endcard['img_layer'] is not None:
            mark(endcard['img_fade'][1], 'ec-img')
        if endcard['txt_layer'] is not None:
            mark(endcard['txt_fade'][1], 'ec-txt')
    mark(n - 1, 'end')
    return [(f, ','.join(tags[f][:2])) for f in sorted(tags)]


def export_contact(contact_path, clips, animation, endcard, size, fps, colour, strokes_raw):
    n = len(animation)
    picks = select_contact_frames(clips, strokes_raw, endcard, n)
    # Build shot lookup by frame
    bounds = []
    cur = 0
    for idx, (path, shot, poses) in enumerate(clips):
        bounds.append((cur, cur + len(poses), idx))
        cur += len(poses)
    cache = {}
    tw = 480
    th = max(2, int(round(tw * size[1] / size[0])))
    tiles = []
    for f, tag in picks:
        shot_idx = next(idx for a, b, idx in bounds if a <= f < b)
        shot_start = bounds[shot_idx][0]
        if shot_idx not in cache:
            path, shot, _ = clips[shot_idx]
            cache[shot_idx] = load_shot_image(path, shot, size)
        pose = clips[shot_idx][2][f - shot_start]
        plate = transform(cache[shot_idx], pose, int(size[0]), int(size[1]))
        top = draw_lines(animation[f], size, colour)
        frame = blend(plate, top)
        if endcard:
            frame = blend(frame, draw_endcard(endcard, f, size))
        tile = cv.resize(frame, (tw, th), interpolation=cv.INTER_AREA)
        label = f'f{f:04d} {f / fps:05.2f}s {tag}'
        cv.rectangle(tile, (0, 0), (min(tw, len(label) * 9 + 14), 24), (10, 10, 10), -1)
        cv.putText(tile, label, (6, 17), cv.FONT_HERSHEY_SIMPLEX, 0.46, (242, 242, 242), 1, cv.LINE_AA)
        tiles.append(tile)
    cols = min(4, len(tiles))
    while len(tiles) % cols != 0:
        tiles.append(np.zeros((th, tw, 3), np.uint8))
    sheet = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
    contact_path.parent.mkdir(parents=True, exist_ok=True)
    ext = contact_path.suffix.lower() or '.jpg'
    params = [cv.IMWRITE_JPEG_QUALITY, 92] if ext in ('.jpg', '.jpeg') else []
    ok, buf = cv.imencode(ext, sheet, params)
    require(ok, f'Failed encoding contact sheet {contact_path}')
    contact_path.write_bytes(buf.tobytes())
    print(f'Contact sheet written to {contact_path.resolve()} ({len(picks)} frames)')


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
                '-movflags', '+faststart', '-metadata', 'comment=' + credits]
    proc = subprocess.Popen(cmd + [str(file)], stdin=subprocess.PIPE)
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
    require(all(isinstance(n, int) and n > 0 and n % 2 == 0 for n in (w, h)), 'Use even dimensions')
    if width is not None:
        require(width > 0 and width % 2 == 0, 'Preview width must be even')
        w, h = width, int(round(width * h / w / 2) * 2)
    require(min(w, h) >= 32, 'Frame too small')
    size = np.array([w, h])
    profiles = motion() if any('ref' in s for s in data['shots']) else {}
    credits = (plan.parent / data['credits']).read_text(encoding='utf-8-sig') if 'credits' in data else ''
    audio = plan.parent / data['audio'] if 'audio' in data else None
    require(audio is None or audio.is_file(), f"Audio file missing: {audio}")
    colour = data.get('rgb', [255, 253, 245])
    require(len(colour) == 3 and all(0 <= v <= 255 for v in colour), 'Bad RGB')
    clips = [(plan.parent / s['file'], s, camera(s, profiles)) for s in data['shots']]
    require(clips and data['strokes'], 'Need shots and strokes')
    n = sum(len(c) for _, _, c in clips)
    strokes = [compile_stroke(line, size, n) for line in data['strokes']]
    endcard = compile_endcard(data.get('endcard'), plan.parent, size, n)
    animation = []
    for file, shot, cam in clips:
        # Validate photo decoding and aspect/crop before computing per-frame paths.
        load_shot_image(file, shot, size)
        for pose in cam:
            f = len(animation)
            ga = endcard_stroke_alpha(endcard, f)
            lines = [path_at(s, f, pose, size, global_alpha=ga) for s in strokes]
            animation.append([line for line in lines if line is not None])
    require(any(animation), 'Paths never appear')
    print(f'{len(clips)} shots, {n} frames / {fps} fps, {w}x{h}, {n / fps:.2f} s')
    return clips, animation, endcard, size, fps, colour, credits, audio, data['strokes']


def render(args):
    clips, animation, endcard, size, fps, colour, credits, audio, strokes_raw = prepare(
        args.plan.resolve(), args.width)
    if args.grid is not None:
        export_grids(args.grid, clips, size)
    if args.contact is not None and (args.check or (args.out is None and args.grid is not None)):
        export_contact(args.contact, clips, animation, endcard, size, fps, colour, strokes_raw)
    if args.check or (args.out is None and (args.grid is not None or args.contact is not None)):
        return
    require(args.out is not None, 'Set --out to a new folder, or use --check / --grid / --contact')
    files = ['preview.mp4']
    if args.layers:
        files += ['plate.mp4', 'strokes.mov']
        if endcard is not None:
            files.append('endcard.mov')
    args.out.mkdir(parents=True, exist_ok=True)
    require(not any((args.out / p).exists() for p in files), 'Output exists. Choose a fresh --out')
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        with ExitStack() as stack:
            streams = [
                stack.enter_context(pipe(Path(tmp) / p, size, fps, len(animation) / fps, credits, audio))
                for p in files
            ]
            f = 0
            for file, shot, poses in clips:
                photo = load_shot_image(file, shot, size)
                for cam in poses:
                    plate = transform(photo, cam, *size)
                    top = draw_lines(animation[f], size, colour)
                    ec_top = draw_endcard(endcard, f, size) if endcard is not None else None
                    if args.layers:
                        streams[1].write(plate.tobytes())
                        streams[2].write(top.tobytes())
                        if ec_top is not None:
                            streams[3].write(ec_top.tobytes())
                    frame = blend(plate, top)
                    if ec_top is not None:
                        frame = blend(frame, ec_top)
                    streams[0].write(frame.tobytes())
                    f += 1
        for p in files:
            cap = cv.VideoCapture(str(Path(tmp) / p))
            require(cap.isOpened() and round(cap.get(cv.CAP_PROP_FRAME_COUNT)) == f, f'Check {p}')
            cap.release()
        for p in files:
            (Path(tmp) / p).rename(args.out / p)
    print(args.out.resolve())
    if args.contact is not None:
        export_contact(args.contact, clips, animation, endcard, size, fps, colour, strokes_raw)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path, help='Path to plan.json')
    parser.add_argument('--out', type=Path, help='Output directory for rendered video(s)')
    parser.add_argument('--width', type=int, help='Override output width (even pixels, preserves aspect)')
    parser.add_argument('--layers', action='store_true',
                        help='Also export clean plate.mp4, ProRes 4444 strokes.mov, and endcard.mov (if configured)')
    parser.add_argument('--check', action='store_true',
                        help='Preflight all frames and sources without encoding video')
    parser.add_argument('--grid', type=Path,
                        help='Export 0.05 normalized coordinate grid overlays for each shot into DIR (no video encoding)')
    parser.add_argument('--contact', type=Path,
                        help='Export a QC contact sheet (cut-2/cut/cut+2, draw completions, endcard, last frame) to FILE')
    cli = parser.parse_args()
    try:
        render(cli)
    except (ValueError, KeyError, OSError, RuntimeError, ImportError, TypeError) as exc:
        parser.error(str(exc))
