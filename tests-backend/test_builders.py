"""Build & Deploy (module 5): deterministic packaging, PWA injection, honest
refusals for toolchain-gated builds, safe paths."""
import base64
import importlib.util
import tarfile
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builders = load('builders_t', 'backend/builders.py')

SITE = [
    {'path': 'index.html', 'content': '<!doctype html><html><head><title>App</title></head>'
                                      '<body><h1>Hi</h1></body></html>'},
    {'path': 'app.js', 'content': 'console.log("app");\n'},
]


def unpack_tgz(b64):
    raw = base64.b64decode(b64)
    with tarfile.open(fileobj=BytesIO(raw)) as tar:
        return {m.name: tar.extractfile(m).read().decode() for m in tar.getmembers()}


def unpack_zip(b64):
    raw = base64.b64decode(b64)
    with zipfile.ZipFile(BytesIO(raw)) as z:
        return {n: z.read(n).decode() for n in z.namelist()}


def test_web_static_packages_and_injects_pwa():
    result = builders.build_bundle('web_static', SITE, name='demo')
    assert result['ok']
    files = unpack_tgz(result['artifact']['b64'])
    assert {'index.html', 'app.js', 'manifest.webmanifest', 'sw.js', 'icon.svg'} <= set(files)
    assert 'manifest.webmanifest' in files['index.html']
    assert result['artifact']['name'] == 'demo-web.tar.gz'


def test_pwa_requires_index_html():
    with pytest.raises(builders.BuildError):
        builders.build_bundle('pwa', [{'path': 'app.js', 'content': 'x=1'}])


def test_deterministic_bytes():
    a = builders.build_bundle('web_static', SITE)
    b = builders.build_bundle('web_static', list(SITE))
    assert a['artifact']['b64'] == b['artifact']['b64']


def test_unsafe_paths_rejected():
    with pytest.raises(builders.BuildError):
        builders.build_bundle('web_static', [{'path': '../evil.txt', 'content': 'x'}])
    with pytest.raises(builders.BuildError):
        builders.build_bundle('web_static', [{'path': '/abs.txt', 'content': 'x'}])


def test_godot_validates_main_scene():
    bad = [{'path': 'project.godot', 'content': '[application]\nrun/main_scene="res://missing.tscn"\n'}]
    result = builders.build_bundle('godot_pc', bad)
    assert result['ok'] is False
    assert 'missing.tscn' in result['refusals'][0]
    good = bad + [{'path': 'missing.tscn', 'content': '[gd_scene format=3]\n'}]
    result = builders.build_bundle('godot_pc', good)
    assert result['ok'] and result['artifact']['format'] == 'zip'


def test_godot_dotnet_refused_honestly():
    files = [{'path': 'project.godot', 'content': '[application]\n'},
             {'path': 'Game.csproj', 'content': '<Project Sdk="Godot.NET.Sdk"/>'}]
    result = builders.build_bundle('godot_pc', files)
    assert result['ok'] is False
    assert 'Godot editor' in result['refusals'][0]


def test_unity_and_roblox_refuse_but_package_source():
    for kind in ('unity_build', 'roblox_build'):
        result = builders.build_bundle(kind, SITE, name='src')
        assert result['ok'] is True
        assert result['refusals'] and 'not available on this server' in result['refusals'][0]
        assert result['artifact']['format'] == 'zip'


def test_android_context_is_honest():
    result = builders.build_bundle('android_context', SITE)
    assert result['ok']
    files = unpack_zip(result['artifact']['b64'])
    assert 'settings.gradle' in files
    assert any('Android SDK' in r for r in result['refusals'])


def test_docker_context_buildable():
    result = builders.build_bundle('docker_context', SITE)
    files = unpack_tgz(result['artifact']['b64'])
    assert 'Dockerfile' in files and 'FROM python' in files['Dockerfile']
    assert '.dockerignore' in files


def test_unknown_kind_rejected():
    with pytest.raises(builders.BuildError):
        builders.build_bundle('quantum_build', SITE)
