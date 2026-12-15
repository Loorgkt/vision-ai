from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome', args=['--no-sandbox'])
    context = browser.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    page = context.new_page()
    errors=[]
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto('http://127.0.0.1:8765/',wait_until='networkidle')
    assert page.locator('h1:visible').inner_text() == 'Добро пожаловать в VISION'
    page.locator('[data-view=memory]').click()
    page.locator('#memoryInput').fill('Отвечай по-русски')
    page.get_by_role('button',name='Добавить',exact=True).click()
    assert page.locator('#memoryList').inner_text().find('Отвечай по-русски') >= 0
    page.locator('[data-view=settings]').click()
    page.locator('#apiUrl').fill('https://api.example.test/v1')
    page.locator('#apiModel').fill('test-model')
    page.locator('#apiKey').fill('secret-test-only')
    page.get_by_role('button',name='Сохранить настройки').click()
    def mock(route):
        request=route.request
        assert request.url == 'https://api.example.test/v1/chat/completions'
        assert request.headers.get('authorization') == 'Bearer secret-test-only'
        assert 'Отвечай по-русски' in request.post_data
        route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"Привет"}}]}\n\ndata: {"choices":[{"delta":{"content":"!"}}]}\n\ndata: [DONE]\n\n')
    page.route('https://api.example.test/**',mock)
    page.locator('#prompt').fill('Проверка')
    page.locator('#send').click()
    page.get_by_text('Привет!',exact=False).wait_for()
    assert 'secret-test-only' not in page.evaluate('localStorage.getItem("vision.web.v1")')
    page.reload(wait_until='networkidle')
    assert 'Привет!' in page.locator('#messages').inner_text()
    assert page.locator('#apiKey').input_value() == ''
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    assert not errors, errors
    page.screenshot(path='/home/user/vision-web-mobile.png',full_page=True)
    print('PASS: mobile Chromium viewport, memory, settings, mocked streaming, persistence, key not stored, layout')
    browser.close()
