"""R3 live check on the deployed backend: images and video verified by real tools.

Every produced file is downloaded from the job result and re-verified locally
with real tools (Pillow for rasters/GIF, XML parser for SVG, ISO box + backend
ffprobe result for MP4). Media files are saved to the output directory.
"""
import base64
import io
import json
import os
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else '/home/user/r3_media'
REPORT = os.path.join(OUT_DIR, 'report.json')
os.makedirs(OUT_DIR, exist_ok=True)

from PIL import Image  # local real-tool verification

results = []


def record(name, ok, note):
    results.append({'id': name, 'ok': bool(ok), 'note': str(note)[:400]})
    print(('PASS ' if ok else 'FAIL ') + name + ' :: ' + str(note)[:300], flush=True)


def request(method, path, body=None, timeout=120):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'authorization': 'Bearer ' + TOKEN,
                                          'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        try:
            return err.code, json.loads(err.read())
        except Exception:
            return err.code, {}


def run_job(kind, payload, budget=240):
    status, body = request('POST', '/jobs', {'kind': kind, 'payload': payload})
    if status not in (200, 202):
        return {'state': 'submit-failed %s %s' % (status, body)}
    deadline = time.time() + budget
    while time.time() < deadline:
        st, job = request('GET', '/jobs/' + body['id'])
        if st == 200 and job.get('state') in ('done', 'failed', 'killed', 'cancelled'):
            return job
        time.sleep(3)
    return {'state': 'timeout'}


def un64(text):
    return base64.b64decode(text)


def save(name, data):
    path = os.path.join(OUT_DIR, name)
    with open(path, 'wb') as fh:
        fh.write(data)
    return path


def main():
    # 1. generate PNG and verify with Pillow locally
    job = run_job('image_job', {'op': 'generate', 'prompt': 'green hills and blue sky with sun, gradient',
                               'width': 640, 'height': 360, 'format': 'png', 'label': 'VISION AI media test'})
    res = job.get('result') or {}
    data = un64(res.get('data') or '') if res.get('data') else b''
    ok = job.get('state') == 'done' and data[:8] == b'\x89PNG\r\n\x1a\n'
    local = None
    if ok:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
        local = img.size
        save('generated.png', data)
    record('image_generate_png', ok and local == (640, 360),
           'backend=%s local_size=%s verification=%s' % (job.get('state'), local, res.get('verification')))

    # 2. generate SVG and verify XML
    job = run_job('image_job', {'op': 'generate', 'prompt': 'purple night with stars and grid',
                               'width': 512, 'height': 512, 'format': 'svg', 'label': 'SVG test'})
    res = job.get('result') or {}
    data = un64(res.get('data') or '') if res.get('data') else b''
    ok = False
    if job.get('state') == 'done' and data:
        try:
            root = ET.fromstring(data.decode('utf-8'))
            ok = root.tag.endswith('svg')
            save('generated.svg', data)
        except Exception:
            ok = False
    record('image_generate_svg', ok, 'verification=%s' % (res.get('verification'),))

    # 3-5. crop, scale, convert on the produced PNG
    src_b64 = base64.b64encode(open(os.path.join(OUT_DIR, 'generated.png'), 'rb').read()).decode('ascii')
    job = run_job('image_job', {'op': 'crop', 'source': src_b64, 'box': [40, 30, 240, 180]})
    res = job.get('result') or {}
    ok = False
    if job.get('state') == 'done' and res.get('data'):
        img = Image.open(io.BytesIO(un64(res['data'])))
        ok = img.size == (200, 150)
        save('cropped.png', un64(res['data']))
    record('image_crop', ok, 'verification=%s' % (res.get('verification'),))

    job = run_job('image_job', {'op': 'scale', 'source': src_b64, 'width': 160, 'height': 90})
    res = job.get('result') or {}
    ok = False
    if job.get('state') == 'done' and res.get('data'):
        img = Image.open(io.BytesIO(un64(res['data'])))
        ok = img.size == (160, 90)
        save('scaled.png', un64(res['data']))
    record('image_scale', ok, 'verification=%s' % (res.get('verification'),))

    job = run_job('image_job', {'op': 'convert', 'source': src_b64, 'format': 'jpeg'})
    res = job.get('result') or {}
    ok = False
    if job.get('state') == 'done' and res.get('data'):
        data = un64(res['data'])
        img = Image.open(io.BytesIO(data))
        ok = data[:2] == b'\xff\xd8' and img.format == 'JPEG'
        save('converted.jpg', data)
    record('image_convert_jpeg', ok, 'verification=%s' % (res.get('verification'),))

    # 6. animated GIF from a frame plan — frame count verified locally
    frames = [{'text': 'Frame 1: the idea', 'background': 'navy'},
              {'text': 'Frame 2: the build', 'background': 'teal'},
              {'text': 'Frame 3: the tests', 'background': 'purple'},
              {'text': 'Frame 4: the release', 'background': 'green'}]
    job = run_job('video_job', {'frames': frames, 'width': 480, 'height': 270, 'fps': 4, 'format': 'gif'})
    res = job.get('result') or {}
    ok = False
    if job.get('state') == 'done' and res.get('data'):
        data = un64(res['data'])
        probe = Image.open(io.BytesIO(data))
        ok = data[:6] in (b'GIF89a', b'GIF87a') and probe.n_frames == 4
        save('story.gif', data)
    record('video_gif_4_frames', ok, 'verification=%s' % (res.get('verification'),))

    # 7. real MP4 via ffmpeg on the backend — ffprobe verification + local box check
    job = run_job('video_job', {'frames': frames, 'width': 480, 'height': 270, 'fps': 4, 'format': 'mp4'})
    res = job.get('result') or {}
    ok = False
    if job.get('state') == 'done' and res.get('data'):
        data = un64(res['data'])
        v = res.get('verification') or {}
        ok = data[4:8] == b'ftyp' and v.get('ok') and v.get('tool') == 'ffprobe'
        save('story.mp4', data)
    record('video_mp4_ffprobe', ok, 'verification=%s' % (res.get('verification'),))

    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
    with open(REPORT, 'w') as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    print('SUMMARY %d/%d' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
