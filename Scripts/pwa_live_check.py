#!/usr/bin/env python3
"""Live PWA check against the deployed VISION backend.

Opens the real PWA on GitHub Pages, saves real settings, sends a chat message
(streamed model reply), runs one creator through the UI and verifies the
ZIP export button produces a real ZIP archive.

Usage: LIVE_BASE=https://... LIVE_TOKEN=... python3 Scripts/pwa_live_check.py
"""
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

BASE = os.environ['LIVE_BASE'].rstrip('/')
TOKEN = os.environ['LIVE_TOKEN']
PWA = os.environ.get('LIVE_PWA', 'https://loorgkt.github.io/vision-ai/')
CHROME = '/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome'

results = []


def record(name, ok, detail=''):
    results.append({'name': name, 'ok': bool(ok), 'detail': str(detail)[:300]})
    print(('PASS ' if ok else 'FAIL ') + name + (' :: ' + str(detail)[:150] if detail else ''), flush=True)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=['--no-sandbox'])
        context = browser.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2,
                                      is_mobile=True, has_touch=True, accept_downloads=True)
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))

        page.goto(PWA, wait_until='networkidle')
        record('pwa_loads', page.locator('h1:visible').count() > 0, page.title())

        # Settings: real backend in both URL fields, one token in both key fields.
        page.locator('[data-view=settings]').click()
        page.locator('#apiUrl').fill(BASE)
        page.locator('#apiModel').fill('nvidia/nemotron-3.5-lightning')
        page.locator('#apiKey').fill(TOKEN)
        page.locator('#backendUrl').fill(BASE)
        page.locator('#backendToken').fill(TOKEN)
        page.get_by_role('button', name='Сохранить настройки').click()
        page.wait_for_timeout(1500)
        status_text = page.locator('#backendStatus').inner_text() if page.locator('#backendStatus').count() else ''
        record('settings_saved', page.locator('#apiUrl').input_value() == BASE, status_text[:120])

        # Chat: streamed real-model reply rendered in the UI.
        page.locator('[data-view=chat]').click()
        page.locator('#prompt').fill('Напиши ровно одно слово: VISION')
        page.locator('#send').click()
        try:
            page.locator('#messages').get_by_text('VISION', exact=False).first.wait_for(timeout=120000)
            record('chat_reply_in_pwa', True)
        except Exception:
            body = page.locator('body').inner_text()[:400]
            record('chat_reply_in_pwa', False, body)

        # Creators: run the fastest kind through the UI, then export ZIP.
        page.locator('[data-view=creators]').click()
        page.locator('#creatorKinds .kind', has_text='Видео').click()
        page.locator('#creatorGoal').fill('Пятисекундная реклама наушников: три сцены с текстом.')
        page.locator('#creatorConsentModel').check()
        page.locator('#creatorConsentExec').check()
        page.locator('#creatorStart').click()
        ok_creator = False
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            page.wait_for_timeout(5000)
            if page.locator('#creatorResult').is_visible() and page.locator('#creatorChecks li').count() > 0:
                ok_creator = True
                break
        checks_text = ''
        if ok_creator:
            checks_text = page.locator('#creatorChecks').inner_text()[:200]
        record('creator_run_in_pwa', ok_creator, checks_text)

        if ok_creator:
            with page.expect_download(timeout=30000) as info:
                page.locator('#creatorZip').click()
            download = info.value
            path = '/tmp/pwa_creator_export.zip'
            download.save_as(path)
            with open(path, 'rb') as fh:
                magic = fh.read(4)
            size = os.path.getsize(path)
            record('zip_export', magic == b'PK\x03\x04' and size > 100, 'magic=%r size=%d' % (magic, size))
        else:
            record('zip_export', False, 'skipped: creator did not finish')

        record('no_page_errors', not errors, '; '.join(errors)[:200])
        browser.close()

    summary = {'passed': sum(1 for r in results if r['ok']), 'total': len(results), 'results': results}
    with open(os.environ.get('LIVE_PWA_REPORT', '/home/user/pwa_live_report.json'), 'w') as fh:
        json.dump(summary, fh, indent=2)
    print('SUMMARY %s/%s' % (summary['passed'], summary['total']), flush=True)
    return 0 if summary['passed'] == summary['total'] else 1


if __name__ == '__main__':
    sys.exit(main())
