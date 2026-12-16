from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox'])
    ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,accept_downloads=True)
    page=ctx.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    page.goto('http://127.0.0.1:8765/',wait_until='networkidle')
    page.locator('[data-view=settings]').click()
    page.locator('#apiUrl').fill('https://provider.example/v1')
    page.locator('#apiModel').fill('model')
    page.locator('#apiKey').fill('private-testing-key')
    assert page.locator('#rememberKey').is_checked()
    page.get_by_role('button',name='Сохранить настройки').click()
    page.reload(wait_until='networkidle')
    page.locator('[data-view=settings]').click()
    assert page.locator('#rememberKey').is_checked()
    assert 'сохранён' in page.locator('#keyStatus').inner_text()
    assert page.locator('#apiKey').input_value()==''
    with page.expect_download() as info: page.locator('#exportData').click()
    with open(info.value.path(),'r') as f: assert 'private-testing-key' not in f.read()
    # Leaving the key field blank while changing a model retains it for same endpoint.
    page.locator('#apiModel').fill('other-model');page.get_by_role('button',name='Сохранить настройки').click()
    def mock(route):
        assert route.request.headers.get('authorization')=='Bearer private-testing-key'
        route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
    page.route('https://provider.example/**',mock)
    page.locator('#prompt').fill('Test');page.locator('#send').click();page.get_by_text('ok',exact=False).wait_for()
    # Switching to a different endpoint with a blank field does not send old key.
    page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://other.example/v1');page.get_by_role('button',name='Сохранить настройки').click()
    def other(route):
        assert 'authorization' not in route.request.headers
        route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"done"}}]}\n\ndata: [DONE]\n\n')
    page.route('https://other.example/**',other);page.locator('#prompt').fill('Other');page.locator('#send').click();page.get_by_text('done',exact=False).wait_for()
    assert page.evaluate('localStorage.getItem("vision.web.apiKey.v1")') is None
    page.locator('[data-view=settings]').click();page.locator('#apiKey').fill('second-key');page.locator('#rememberKey').check();page.get_by_role('button',name='Сохранить настройки').click()
    page.locator('[data-view=settings]').click();page.locator('#removeKey').click();page.reload(wait_until='networkidle');page.locator('[data-view=settings]').click()
    assert page.locator('#rememberKey').is_checked();assert page.evaluate('localStorage.getItem("vision.web.apiKey.v1")') is None
    assert not errors,errors
    print('PASS: default key persistence, reload, no export, origin binding, explicit deletion')
    browser.close()
