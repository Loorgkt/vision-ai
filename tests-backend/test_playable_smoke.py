"""R7: real-browser smoke for generated games and sites (Playwright)."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip('playwright.sync_api')


def _browser_or_skip():
    from playwright.sync_api import sync_playwright, Error
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            browser.close()
    except Exception as error:  # noqa: BLE001
        if 'Executable doesn' in str(error) or 'playwright install' in str(error):
            pytest.skip('playwright browser binary not installed in this environment')
        raise

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('browser_smoke', ROOT / 'Scripts' / 'browser_smoke.py')
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

GAME_HTML = '''<!doctype html><html><head><meta charset="utf-8"><title>Dodge</title></head>
<body><canvas id="c" width="320" height="240"></canvas><div id="score">0</div>
<script>
let x=50,score=0;const c=document.getElementById('c'),ctx=c.getContext('2d'),el=document.getElementById('score');
function draw(){ctx.clearRect(0,0,c.width,c.height);ctx.fillRect(x,100,20,20);ctx.fillText('Score: '+score,8,16);}
function loop(){draw();requestAnimationFrame(loop);}
window.addEventListener('keydown',e=>{if(e.key==='ArrowRight'){x+=10;score+=1;el.textContent=score;}});
window.addEventListener('touchstart',()=>{x+=10;score+=1;el.textContent=score;});
loop();
</script></body></html>'''

SITE_INDEX = '''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>Home</title>
<style>body{margin:0;font-size:16px}@media (max-width:600px){body{font-size:14px}}</style></head>
<body><h1>Home page</h1><nav><a href="about.html">About</a></nav></body></html>'''
SITE_ABOUT = '''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>About</title></head>
<body><h1>About page</h1><a href="index.html">Home</a></body></html>'''


def test_game_playable_smoke(tmp_path):
    _browser_or_skip()
    path = tmp_path / 'index.html'
    path.write_text(GAME_HTML)
    result = smoke.smoke_game(path)
    assert result['loaded'] and result['input_changed_state'], result
    assert result['error'] is None


def test_game_smoke_detects_dead_input(tmp_path):
    _browser_or_skip()
    path = tmp_path / 'index.html'
    path.write_text('<html><body><div id="score">0</div></body></html>')
    result = smoke.smoke_game(path)
    assert result['loaded'] and not result['input_changed_state'], result


def test_site_phone_width_and_nav(tmp_path):
    _browser_or_skip()
    (tmp_path / 'index.html').write_text(SITE_INDEX)
    (tmp_path / 'about.html').write_text(SITE_ABOUT)
    result = smoke.smoke_site(tmp_path)
    assert result['loaded'], result
    assert result['no_horizontal_overflow'], result
    assert result['nav_works'], result


def test_site_overflow_detected(tmp_path):
    _browser_or_skip()
    (tmp_path / 'index.html').write_text(
        '<html><head><meta name="viewport" content="width=device-width"><title>t</title></head>'
        '<body><div style="width:1200px">wide</div></body></html>')
    (tmp_path / 'about.html').write_text('<html><head><title>a</title></head><body><a href="index.html">h</a></body></html>')
    result = smoke.smoke_site(tmp_path)
    assert result['loaded'] and not result['no_horizontal_overflow'], result
