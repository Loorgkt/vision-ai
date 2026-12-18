"""R3: media jobs verified with real tools.

PNG/JPEG/GIF/SVG outputs are opened with real Pillow (or parsed as XML), crops
and scales are checked against the produced sizes, animated GIF frame counts
are real, and MP4 runs through ffprobe when the free ffmpeg toolchain is
available (it is in CI and in the backend image; the live script covers it too).
"""
import base64
import importlib.util
import io
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('media', ROOT / 'backend' / 'media.py')
media = importlib.util.module_from_spec(spec)
spec.loader.exec_module(media)

PIL = pytest.importorskip('PIL.Image')


def b64(data):
    return base64.b64encode(data).decode('ascii')


def un64(text):
    return base64.b64decode(text)


def test_generate_png_is_real_image():
    result = media.image_job({'op': 'generate', 'prompt': 'green hills and blue sky with sun',
                              'width': 320, 'height': 200, 'format': 'png'})
    data = un64(result['data'])
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    img = PIL.open(io.BytesIO(data))
    assert img.size == (320, 200)
    v = result['verification']
    assert v['ok'] and v['format'] == 'png' and v['width'] == 320 and v['height'] == 200
    assert 'Pillow' in v['tool']


def test_generate_svg_is_valid_xml():
    result = media.image_job({'op': 'generate', 'prompt': 'purple night with stars and grid',
                              'width': 256, 'height': 256, 'format': 'svg'})
    data = un64(result['data'])
    root = ET.fromstring(data.decode('utf-8'))
    assert root.tag.endswith('svg')
    assert result['verification']['ok'] and result['verification']['format'] == 'svg'


def test_convert_crop_scale_roundtrip():
    png = un64(media.image_job({'op': 'generate', 'prompt': 'orange stripes', 'width': 300,
                                'height': 200, 'format': 'png'})['data'])
    jpeg = media.image_job({'op': 'convert', 'source': b64(png), 'format': 'jpeg'})
    assert jpeg['verification']['format'] == 'jpeg'
    assert un64(jpeg['data'])[:2] == b'\xff\xd8'

    cropped = media.image_job({'op': 'crop', 'source': b64(png), 'box': [10, 20, 110, 120]})
    assert cropped['verification']['width'] == 100 and cropped['verification']['height'] == 100

    scaled = media.image_job({'op': 'scale', 'source': b64(png), 'width': 64, 'height': 48})
    assert scaled['verification']['width'] == 64 and scaled['verification']['height'] == 48


def test_gif_is_animated_with_all_frames():
    frames = [{'text': 'frame one', 'background': 'navy'},
              {'text': 'frame two', 'background': 'teal'},
              {'text': 'frame three', 'background': 'purple'}]
    result = media.video_job({'frames': frames, 'width': 160, 'height': 90, 'fps': 4, 'format': 'gif'})
    data = un64(result['data'])
    assert data[:6] in (b'GIF89a', b'GIF87a')
    probe = PIL.open(io.BytesIO(data))
    assert probe.n_frames == 3
    v = result['verification']
    assert v['ok'] and v['frames'] == 3 and v['width'] == 160 and v['height'] == 90


@pytest.mark.skipif(not media.ffmpeg_available(), reason='ffmpeg/ffprobe not present on this host')
def test_mp4_verified_by_ffprobe():
    frames = [{'text': 'hello', 'background': 'navy'}, {'text': 'world', 'background': 'green'},
              {'text': 'again', 'background': 'red'}]
    result = media.video_job({'frames': frames, 'width': 160, 'height': 90, 'fps': 4, 'format': 'mp4'})
    data = un64(result['data'])
    assert data[4:8] == b'ftyp'
    v = result['verification']
    assert v['ok'] and v['codec'] in ('h264', 'hevc', 'mpeg4')
    assert v['width'] == 160 and v['height'] == 90


def test_bad_inputs_rejected():
    with pytest.raises(media.MediaError):
        media.image_job({'op': 'generate', 'prompt': '', 'width': 64, 'height': 64, 'format': 'png'})
    with pytest.raises(media.MediaError):
        media.image_job({'op': 'generate', 'prompt': 'x', 'width': 4, 'height': 4, 'format': 'png'})
    with pytest.raises(media.MediaError):
        media.image_job({'op': 'crop', 'source': b64(b'not an image'), 'box': [0, 0, 10, 10]})
    with pytest.raises(media.MediaError):
        media.video_job({'frames': [{'text': 'only one'}], 'width': 64, 'height': 64})
