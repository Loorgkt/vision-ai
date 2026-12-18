"""Shared Playwright smoke checks for R7 (used by unit tests and the live battery).

game: load the HTML, press a key, verify the page state actually changed
(canvas pixels or visible text) — the real «playable smoke».
site: load at 375px phone width, verify no horizontal overflow and that
relative navigation works between pages.
"""
from __future__ import annotations


def smoke_game(html_path, timeout_ms=8000):
    from playwright.sync_api import sync_playwright
    result = {'loaded': False, 'input_changed_state': False, 'error': None}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={'width': 800, 'height': 600})
            page.goto('file://' + str(html_path), timeout=timeout_ms)
            result['loaded'] = True
            before_text = page.evaluate('document.body.innerText')
            before_canvas = page.evaluate(
                "(()=>{const c=document.querySelector('canvas');return c?c.toDataURL():'';})()")
            for key in ('ArrowRight', 'ArrowUp', ' ', 'Enter'):
                page.keyboard.press(key)
                page.wait_for_timeout(120)
            page.wait_for_timeout(300)
            after_text = page.evaluate('document.body.innerText')
            after_canvas = page.evaluate(
                "(()=>{const c=document.querySelector('canvas');return c?c.toDataURL():'';})()")
            result['input_changed_state'] = (before_text != after_text) or (before_canvas != after_canvas)
            browser.close()
    except Exception as error:  # noqa: BLE001 - honest smoke result
        result['error'] = '%s: %s' % (type(error).__name__, error)
    return result


def smoke_site(dir_path, timeout_ms=8000):
    from playwright.sync_api import sync_playwright
    result = {'loaded': False, 'no_horizontal_overflow': False, 'nav_works': False, 'error': None}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={'width': 375, 'height': 667})
            page.goto('file://' + str(dir_path / 'index.html'), timeout=timeout_ms)
            result['loaded'] = True
            overflow = page.evaluate(
                'document.documentElement.scrollWidth - document.documentElement.clientWidth')
            result['no_horizontal_overflow'] = overflow <= 2
            href = page.evaluate(
                "(()=>{const a=[...document.querySelectorAll('a[href]')]"
                ".find(a=>!a.href.startsWith('http')&&!a.href.startsWith('mailto:')&&!a.getAttribute('href').startsWith('#'));"
                "return a?a.getAttribute('href'):null;})()")
            if href:
                page.click('a[href="%s"]' % href)
                page.wait_for_load_state('domcontentloaded')
                result['nav_works'] = not page.url.endswith('index.html') or href == 'index.html'
            else:
                result['nav_works'] = False
            browser.close()
    except Exception as error:  # noqa: BLE001
        result['error'] = '%s: %s' % (type(error).__name__, error)
    return result
