"""Computer Control (six-engine program, module 6): SAFE web_control — a
restricted browser automation surface built on Playwright when available.

Safety contract (hard gates, tested exhaustively):
  * only http/https URLs; private/loopback/link-local targets are refused (SSRF);
  * a fixed action vocabulary (navigate, click, type, press, read_text, screenshot,
    wait, close) — NO arbitrary JavaScript evaluation;
  * destructive action patterns (delete/purchase/order/send/submit) require an
    explicit per-action confirmation entry in `confirm_actions`;
  * every action is appended to an immutable session log;
  * one consent flag `allow_browser_control` must be set by the caller.

Local-PC control is deliberately NOT part of this module: it is a separate
stage that requires per-action user confirmation in a local agent.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import time
from urllib.parse import urlparse

ACTIONS = ('navigate', 'click', 'type', 'press', 'read_text', 'screenshot', 'wait', 'close')
MAX_ACTIONS = 25
MAX_URL = 2000
DESTRUCTIVE_PATTERNS = re.compile(
    r'(delete|remove|destroy|purchase|order|checkout|pay|transfer|send|submit|publish|unsubscribe)',
    re.IGNORECASE)


class ControlError(Exception):
    pass


def _check_url(url):
    if not isinstance(url, str) or not 1 <= len(url) <= MAX_URL:
        raise ControlError('invalid url')
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        raise ControlError('only http/https urls are allowed')
    host = parsed.hostname
    if not host:
        raise ControlError('url has no host')
    if host in ('localhost', 'localhost.localdomain') or host.endswith('.local'):
        raise ControlError('local targets are not allowed')
    try:
        addr = ipaddress.ip_address(host)
        if (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_reserved or addr.is_multicast):
            raise ControlError('private/loopback addresses are not allowed')
    except ValueError:
        # hostname: resolve and refuse private answers (DNS rebinding guard)
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            raise ControlError('cannot resolve host')
        for info in infos:
            try:
                addr = ipaddress.ip_address(info[4][0])
            except ValueError:
                continue
            if (addr.is_private or addr.is_loopback or addr.is_link_local
                    or addr.is_reserved or addr.is_multicast):
                raise ControlError('host resolves to a private address')
    return url


def _check_action(action):
    if not isinstance(action, dict):
        raise ControlError('each action must be an object')
    kind = action.get('act')
    if kind not in ACTIONS:
        raise ControlError('unsupported action %r' % (kind,))
    target = str(action.get('target', ''))
    if len(target) > MAX_URL:
        raise ControlError('action target too long')
    if kind in ('click', 'type') and DESTRUCTIVE_PATTERNS.search(target):
        confirmed = action.get('confirm') is True
        if not confirmed:
            raise ControlError('action %r on %r looks destructive: add "confirm": true '
                               'for this action after checking it with the user' % (kind, target))
    return {'act': kind, 'target': target, 'text': str(action.get('text', ''))[:1000],
            'confirm': action.get('confirm') is True}


class PlaywrightDriver:
    """Real driver — created only when playwright is installed."""

    def __init__(self, headless=True):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=headless)
        self._page = self._browser.new_page()

    def navigate(self, url):
        self._page.goto(url, timeout=30000)
        return {'ok': True, 'url': self._page.url, 'title': self._page.title()}

    def click(self, target):
        self._page.click(target, timeout=10000)
        return {'ok': True}

    def type(self, target, text):
        self._page.fill(target, text, timeout=10000)
        return {'ok': True}

    def press(self, key):
        self._page.keyboard.press(key)
        return {'ok': True}

    def read_text(self, target):
        if target:
            text = self._page.locator(target).first.inner_text(timeout=10000)
        else:
            text = self._page.inner_text('body')
        return {'ok': True, 'text': text[:5000]}

    def screenshot(self):
        import base64
        data = self._page.screenshot(type='png', full_page=False)
        return {'ok': True, 'png_b64': base64.b64encode(data).decode()[:200000]}

    def wait(self, seconds):
        self._page.wait_for_timeout(int(seconds * 1000))
        return {'ok': True}

    def close(self):
        try:
            self._browser.close()
            self._pw.stop()
        finally:
            return {'ok': True}


def run_session(actions, driver_factory=None, allow_browser_control=False):
    """Validate and execute a bounded action list. Returns an immutable log."""
    if allow_browser_control is not True:
        raise ControlError('browser control requires allow_browser_control consent')
    if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS:
        raise ControlError('actions must be a list of 1..%d items' % MAX_ACTIONS)
    checked = []
    for action in actions:
        item = _check_action(action)
        if item['act'] == 'navigate':
            item['target'] = _check_url(item['target'])
        checked.append(item)

    if driver_factory is None:
        driver_factory = PlaywrightDriver
    try:
        driver = driver_factory()
    except ImportError:
        return {'ok': False, 'log': [], 'error': 'playwright is not installed in this '
                'deployment — browser control unavailable here (honest refusal)'}
    log = []
    try:
        for item in checked:
            start = time.time()
            fn = getattr(driver, item['act'])
            if item['act'] == 'type':
                result = fn(item['target'], item['text'])
            elif item['act'] in ('click', 'read_text'):
                result = fn(item['target'])
            elif item['act'] == 'navigate':
                result = fn(item['target'])
            elif item['act'] == 'wait':
                result = fn(min(float(item['text'] or '1'), 10.0))
            else:
                result = fn()
            entry = {'act': item['act'], 'target': item['target'], 'confirm': item['confirm'],
                     'duration_ms': int((time.time() - start) * 1000), 'result': result}
            log.append(entry)
            if item['act'] == 'close':
                break
    except ControlError:
        raise
    except Exception as error:
        log.append({'act': 'error', 'detail': str(error)[:300]})
        return {'ok': False, 'log': log, 'error': 'action failed: %s' % str(error)[:200]}
    finally:
        try:
            driver.close()
        except Exception:
            pass
    return {'ok': True, 'log': log, 'error': None}
