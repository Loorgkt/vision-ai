"""R3: local media generation and transformation.

Images: deterministic procedural graphics rendered locally with Pillow (PNG/
JPEG) or hand-built SVG markup — a prompt shapes the palette and composition;
this is honest local drawing, not a pretend AI art model. Conversions, crops
and scaling operate on caller-supplied images.

Video: a real media file is assembled from a frame plan — animated GIF via
Pillow, MP4 (H.264) via the free ffmpeg toolchain. Every produced file is
verified with real tools (Pillow reopen, XML parse, ffprobe) and the
verification result travels with the job output.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

IMAGE_FORMATS = ('png', 'jpeg', 'svg')
CONVERT_FORMATS = ('png', 'jpeg', 'webp', 'gif', 'bmp')
VIDEO_FORMATS = ('gif', 'mp4')
MIN_SIDE, MAX_SIDE = 16, 2048
MAX_SOURCE_BYTES = 2_000_000
MAX_OUTPUT_BYTES = 4_000_000
MIN_FRAMES, MAX_FRAMES = 2, 120

NAMED_COLORS = {
    'red': (220, 60, 50), 'green': (60, 180, 90), 'blue': (60, 110, 220),
    'yellow': (240, 210, 70), 'orange': (240, 150, 50), 'purple': (150, 90, 210),
    'pink': (240, 130, 180), 'black': (25, 25, 30), 'white': (245, 245, 245),
    'gray': (128, 128, 128), 'grey': (128, 128, 128), 'cyan': (70, 210, 220),
    'brown': (150, 100, 70), 'teal': (50, 170, 160), 'navy': (30, 50, 110),
}
HEX_RE = re.compile(r'#([0-9a-fA-F]{6})\b')
FPS_RANGE = (2, 30)


class MediaError(ValueError):
    pass


def _pil():
    try:
        from PIL import Image, ImageDraw
    except ImportError as error:
        raise MediaError('Pillow is required for raster media') from error
    return Image, ImageDraw


def ffmpeg_available():
    return shutil.which('ffmpeg') is not None and shutil.which('ffprobe') is not None


def _palette(prompt):
    """Deterministic palette: explicit colors in the prompt win, hash picks rest."""
    found = []
    for name, rgb in NAMED_COLORS.items():
        if re.search(r'\b' + name + r'\b', prompt, re.I):
            found.append(rgb)
    for hexcolor in HEX_RE.findall(prompt):
        found.append(tuple(int(hexcolor[i:i + 2], 16) for i in (0, 2, 4)))
    digest = hashlib.sha256(prompt.encode('utf-8')).digest()
    while len(found) < 4:
        idx = len(found) * 3
        if idx + 3 > len(digest):
            digest = hashlib.sha256(digest).digest()
            idx = 0
        found.append(tuple(digest[idx:idx + 3]))
    return found[:6]


def _elements(prompt):
    want = []
    mapping = [('circle', 'circles'), ('round', 'circles'), ('square', 'squares'),
               ('rect', 'squares'), ('wave', 'waves'), ('grid', 'grid'),
               ('star', 'stars'), ('mountain', 'mountains'), ('sun', 'sun'),
               ('stripe', 'stripes'), ('dot', 'dots')]
    low = prompt.lower()
    for key, element in mapping:
        if key in low and element not in want:
            want.append(element)
    return want or ['circles', 'grid']


def _gradient_rgb(top, bottom, height):
    rows = []
    for y in range(height):
        t = y / max(1, height - 1)
        rows.append(tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return rows


def _draw_scene(prompt, width, height, label=None):
    Image, ImageDraw = _pil()
    colors = _palette(prompt)
    rows = _gradient_rgb(colors[0], colors[-1], height)
    img = Image.new('RGB', (width, height))
    for y, rgb in enumerate(rows):
        img.paste(rgb, (0, y, width, y + 1))
    draw = ImageDraw.Draw(img, 'RGBA')
    want = _elements(prompt)
    digest = hashlib.sha256(prompt.encode('utf-8')).digest()
    def pick(i):
        return digest[i % len(digest)]
    if 'circles' in want or 'dots' in want:
        for i in range(6):
            r = min(width, height) // (6 + i)
            x, y = pick(i * 2), pick(i * 2 + 1)
            cx, cy = (x * (i + 1) * 37) % width, (y * (i + 2) * 53) % height
            color = colors[i % len(colors)] + (170,)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
    if 'squares' in want:
        for i in range(5):
            side = min(width, height) // (5 + i)
            x, y = pick(i * 3) * (i + 1) * 29 % width, pick(i * 3 + 1) * (i + 3) * 41 % height
            draw.rectangle([x, y, x + side, y + side], fill=colors[i % len(colors)] + (150,))
    if 'waves' in want:
        for i in range(3):
            base = height // 2 + (i - 1) * height // 6
            points = [(x, base + int(height / 12 * ((x // 40 + i) % 3 - 1))) for x in range(0, width + 40, 40)]
            draw.line(points, fill=colors[i % len(colors)] + (200,), width=max(2, height // 128))
    if 'grid' in want:
        step = max(16, min(width, height) // 12)
        for x in range(0, width, step):
            draw.line([(x, 0), (x, height)], fill=(255, 255, 255, 60), width=1)
        for y in range(0, height, step):
            draw.line([(0, y), (width, y)], fill=(255, 255, 255, 60), width=1)
    if 'stars' in want:
        for i in range(24):
            x, y = pick(i) * (i + 1) * 61 % width, pick(i + 24) * (i + 2) * 47 % height
            s = max(1, min(width, height) // 200)
            draw.rectangle([x, y, x + s, y + s], fill=(255, 255, 255, 210))
    if 'mountains' in want:
        for i in range(3):
            peak = height // 2 + i * height // 8
            points = [(0, height)] + [(x, peak + int(abs((x * (i + 1)) % 240 - 120) * height / 320))
                                      for x in range(0, width + 40, 40)] + [(width, height)]
            draw.polygon(points, fill=colors[(i + 1) % len(colors)] + (120,))
    if 'sun' in want:
        r = min(width, height) // 6
        cx, cy = width - r * 2, r * 2
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(250, 220, 90, 230))
    if 'stripes' in want:
        step = max(8, height // 12)
        for y in range(0, height, step * 2):
            draw.rectangle([0, y, width, y + step], fill=colors[1 % len(colors)] + (90,))
    text = (label or prompt)[:60]
    if text:
        try:
            from PIL import ImageFont
            font = ImageFont.load_default(size=max(12, min(width, height) // 16))
        except Exception:
            font = None
        draw.rectangle([0, height - max(18, height // 10), width, height], fill=(0, 0, 0, 120))
        draw.text((12, height - max(16, height // 12)), text, fill=(255, 255, 255, 255), font=font)
    return img


def _svg_scene(prompt, width, height, label=None):
    colors = ['#%02x%02x%02x' % c for c in _palette(prompt)]
    want = _elements(prompt)
    digest = hashlib.sha256(prompt.encode('utf-8')).digest()
    def pick(i):
        return digest[i % len(digest)]
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">' % (
                 width, height, width, height),
             '<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
             '<stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/>'
             '</linearGradient></defs>' % (colors[0], colors[-1]),
             '<rect width="%d" height="%d" fill="url(#bg)"/>' % (width, height)]
    if 'circles' in want or 'dots' in want:
        for i in range(6):
            r = min(width, height) // (6 + i)
            cx, cy = (pick(i * 2) * (i + 1) * 37) % width, (pick(i * 2 + 1) * (i + 2) * 53) % height
            parts.append('<circle cx="%d" cy="%d" r="%d" fill="%s" fill-opacity="0.66"/>' % (
                cx, cy, r, colors[i % len(colors)]))
    if 'squares' in want:
        for i in range(5):
            side = min(width, height) // (5 + i)
            x, y = pick(i * 3) * (i + 1) * 29 % width, pick(i * 3 + 1) * (i + 3) * 41 % height
            parts.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s" fill-opacity="0.6"/>' % (
                x, y, side, side, colors[i % len(colors)]))
    if 'grid' in want:
        step = max(16, min(width, height) // 12)
        for x in range(0, width, step):
            parts.append('<line x1="%d" y1="0" x2="%d" y2="%d" stroke="#ffffff" stroke-opacity="0.23"/>' % (x, x, height))
        for y in range(0, height, step):
            parts.append('<line x1="0" y1="%d" x2="%d" y2="%d" stroke="#ffffff" stroke-opacity="0.23"/>' % (y, width, y))
    if 'waves' in want:
        for i in range(3):
            base = height // 2 + (i - 1) * height // 6
            pts = ' '.join('%d,%d' % (x, base + int(height / 12 * ((x // 40 + i) % 3 - 1)))
                           for x in range(0, width + 40, 40))
            parts.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="%d"/>' % (
                pts, colors[i % len(colors)], max(2, height // 128)))
    text = (label or prompt)[:60]
    if text:
        safe = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        parts.append('<rect x="0" y="%d" width="%d" height="%d" fill="#000" fill-opacity="0.47"/>' % (
            height - max(18, height // 10), width, max(18, height // 10)))
        parts.append('<text x="12" y="%d" font-family="sans-serif" font-size="%d" fill="#fff">%s</text>' % (
            height - max(6, height // 24), max(12, min(width, height) // 16), safe))
    parts.append('</svg>')
    return '\n'.join(parts) + '\n'


# ---------- verification with real tools ----------

def verify_image_bytes(data, expect_format=None, expect_size=None):
    if expect_format == 'svg':
        root = ET.fromstring(data.decode('utf-8'))
        if not root.tag.endswith('svg'):
            raise MediaError('Not an SVG document')
        width, height = root.get('width'), root.get('height')
        out = {'format': 'svg', 'width': int(width), 'height': int(height), 'tool': 'xml-parser'}
    else:
        Image, _ = _pil()
        probe = Image.open(io.BytesIO(data))
        probe.verify()
        probe = Image.open(io.BytesIO(data))
        probe.load()
        out = {'format': probe.format.lower() if probe.format else 'unknown',
               'width': probe.width, 'height': probe.height,
               'tool': 'Pillow-%s' % __import__('PIL').__version__}
        if expect_format and out['format'] != expect_format.replace('jpg', 'jpeg'):
            raise MediaError('Produced image format mismatch: %s' % out['format'])
    if expect_size and (out['width'], out['height']) != tuple(expect_size):
        raise MediaError('Produced image size mismatch')
    out['bytes'] = len(data)
    out['ok'] = True
    return out


def verify_video_bytes(data, expect_format, expect_frames=None):
    out = {'format': expect_format, 'bytes': len(data)}
    if expect_format == 'gif':
        Image, _ = _pil()
        probe = Image.open(io.BytesIO(data))
        probe.verify()
        probe = Image.open(io.BytesIO(data))
        frames = getattr(probe, 'n_frames', 1)
        if expect_frames is not None and frames != expect_frames:
            raise MediaError('GIF frame count mismatch')
        out.update({'width': probe.width, 'height': probe.height, 'frames': frames,
                    'tool': 'Pillow-%s' % __import__('PIL').__version__, 'ok': True})
        return out
    if data[4:8] != b'ftyp':
        raise MediaError('Not an ISO media file (mp4)')
    if not ffmpeg_available():
        out.update({'tool': 'mp4-box-parser', 'ok': True})
        return out
    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                            '-show_entries', 'stream=codec_name,width,height', '-of', 'json',
                            '-'], input=data, capture_output=True, timeout=60)
    if probe.returncode != 0:
        raise MediaError('ffprobe rejected the file')
    info = json.loads(probe.stdout.decode('utf-8', 'replace'))
    stream = (info.get('streams') or [{}])[0]
    if not stream.get('codec_name'):
        raise MediaError('No video stream found')
    out.update({'codec': stream['codec_name'], 'width': stream.get('width'),
                'height': stream.get('height'), 'tool': 'ffprobe', 'ok': True})
    return out


# ---------- jobs ----------

def _decode_source(source):
    if not isinstance(source, str) or not source:
        raise MediaError('Missing source image')
    if ',' in source and source.startswith('data:'):
        source = source.split(',', 1)[1]
    try:
        data = base64.b64decode(source, validate=True)
    except (binascii.Error, ValueError) as error:
        raise MediaError('Source is not valid base64') from error
    if len(data) > MAX_SOURCE_BYTES:
        raise MediaError('Source image too large')
    return data


def _b64(data):
    return base64.b64encode(data).decode('ascii')


def image_job(payload):
    op = payload.get('op')
    if op == 'generate':
        prompt = payload.get('prompt')
        width, height = int(payload.get('width', 512)), int(payload.get('height', 512))
        fmt = payload.get('format', 'png')
        if not isinstance(prompt, str) or not 1 <= len(prompt) <= 500:
            raise MediaError('Invalid prompt')
        if fmt not in IMAGE_FORMATS:
            raise MediaError('Unsupported image format')
        if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
            raise MediaError('Image size out of range')
        if width * height > 4_000_000:
            raise MediaError('Image has too many pixels')
        if fmt == 'svg':
            data = _svg_scene(prompt, width, height, payload.get('label')).encode('utf-8')
        else:
            img = _draw_scene(prompt, width, height, payload.get('label'))
            buf = io.BytesIO()
            img.save(buf, format='PNG' if fmt == 'png' else 'JPEG', quality=92)
            data = buf.getvalue()
        if len(data) > MAX_OUTPUT_BYTES:
            raise MediaError('Produced image too large')
        verification = verify_image_bytes(data, fmt, (width, height))
        return {'op': 'generate', 'format': fmt, 'data': _b64(data), 'verification': verification}

    data = _decode_source(payload.get('source'))
    Image, _ = _pil()
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as error:
        raise MediaError('Source cannot be decoded') from error
    if op == 'crop':
        box = payload.get('box')
        if (not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box)
                or box[0] < 0 or box[1] < 0 or box[2] <= box[0] or box[3] <= box[1]
                or box[2] > img.width or box[3] > img.height):
            raise MediaError('Invalid crop box')
        img = img.crop(tuple(box))
        fmt = payload.get('format') or (img.format or 'png').lower().replace('jpg', 'jpeg')
    elif op == 'scale':
        width, height = int(payload.get('width', img.width)), int(payload.get('height', img.height))
        if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
            raise MediaError('Image size out of range')
        img = img.resize((width, height))
        fmt = payload.get('format') or (img.format or 'png').lower().replace('jpg', 'jpeg')
    elif op == 'convert':
        fmt = payload.get('format')
        if fmt not in CONVERT_FORMATS:
            raise MediaError('Unsupported target format')
    else:
        raise MediaError('Unsupported image operation')
    if fmt not in CONVERT_FORMATS:
        raise MediaError('Unsupported target format')
    buf = io.BytesIO()
    if fmt == 'jpeg' and img.mode not in ('RGB', 'L'):
        img = img.convert('RGB')
    img.save(buf, format={'jpeg': 'JPEG', 'png': 'PNG', 'webp': 'WEBP', 'gif': 'GIF', 'bmp': 'BMP'}[fmt])
    out = buf.getvalue()
    if len(out) > MAX_OUTPUT_BYTES:
        raise MediaError('Produced image too large')
    verification = verify_image_bytes(out, fmt)
    return {'op': op, 'format': fmt, 'data': _b64(out), 'verification': verification}


def video_job(payload):
    frames = payload.get('frames')
    if (not isinstance(frames, list) or not MIN_FRAMES <= len(frames) <= MAX_FRAMES):
        raise MediaError('Invalid frame plan')
    width, height = int(payload.get('width', 480)), int(payload.get('height', 270))
    fps = int(payload.get('fps', 6))
    fmt = payload.get('format', 'gif')
    if fmt not in VIDEO_FORMATS:
        raise MediaError('Unsupported video format')
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
        raise MediaError('Frame size out of range')
    if width * height > 2_000_000:
        raise MediaError('Frames have too many pixels')
    if not (FPS_RANGE[0] <= fps <= FPS_RANGE[1]):
        raise MediaError('fps out of range')
    clean = []
    for frame in frames:
        if not isinstance(frame, dict) or not isinstance(frame.get('text'), str) or len(frame['text']) > 200:
            raise MediaError('Invalid frame')
        clean.append({'text': frame['text'],
                      'background': frame.get('background') if isinstance(frame.get('background'), str) else None})
    if fmt == 'gif':
        Image, _ = _pil()
        imgs = [_draw_scene((f['background'] or 'deep blue night') + ' ' + f['text'],
                            width, height, f['text']) for f in clean]
        buf = io.BytesIO()
        imgs[0].save(buf, format='GIF', save_all=True, append_images=imgs[1:],
                     duration=max(20, 1000 // fps), loop=0, optimize=False)
        data = buf.getvalue()
        if len(data) > MAX_OUTPUT_BYTES:
            raise MediaError('Produced video too large')
        verification = verify_video_bytes(data, 'gif', len(clean))
        return {'op': 'video', 'format': 'gif', 'data': _b64(data), 'verification': verification}
    if not ffmpeg_available():
        raise MediaError('ffmpeg is required for mp4 output on this host')
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for i, frame in enumerate(clean):
            img = _draw_scene((frame['background'] or 'deep blue night') + ' ' + frame['text'],
                              width, height, frame['text'])
            img.save(str(Path(tmp) / ('frame_%03d.png' % i)))
        out_path = Path(tmp) / 'out.mp4'
        proc = subprocess.run(
            ['ffmpeg', '-y', '-framerate', str(fps), '-i', str(Path(tmp) / 'frame_%03d.png'),
             '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
             '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2', str(out_path)],
            capture_output=True, timeout=120)
        if proc.returncode != 0 or not out_path.exists():
            raise MediaError('ffmpeg failed: ' + proc.stderr.decode('utf-8', 'replace')[-200:])
        data = out_path.read_bytes()
    if len(data) > MAX_OUTPUT_BYTES:
        raise MediaError('Produced video too large')
    verification = verify_video_bytes(data, 'mp4')
    verification['frames'] = len(clean)
    return {'op': 'video', 'format': 'mp4', 'data': _b64(data), 'verification': verification}
