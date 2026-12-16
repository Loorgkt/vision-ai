from playwright.sync_api import sync_playwright
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=settings]').click();assert page.locator('#rememberKey').is_checked();page.locator('#apiUrl').fill('https://provider.example/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('fake-secret');page.get_by_role('button',name='Сохранить настройки').click();storage=c.storage_state();c.close()
 c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,storage_state=storage);page=c.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=settings]').click();assert 'Ключ сохранён' in page.locator('#keyStatus').inner_text();assert page.locator('#apiKey').input_value()=='';assert 'Ключ сохранён' in page.locator('#apiKey').get_attribute('placeholder')
 def mock(route):
  assert route.request.headers.get('authorization')=='Bearer fake-secret';route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"ready"}}]}\n\ndata: [DONE]\n\n')
 page.route('https://provider.example/**',mock);page.locator('[data-view=chat]').click();page.locator('#prompt').fill('Hi');page.locator('#send').click();page.get_by_text('ready',exact=False).wait_for()
 page.locator('[data-view=settings]').click();page.locator('#rememberKey').uncheck();page.get_by_role('button',name='Сохранить настройки').click();page.reload(wait_until='networkidle');page.locator('[data-view=settings]').click();assert 'Ключ не введён' in page.locator('#keyStatus').inner_text();assert page.evaluate('localStorage.getItem("vision.web.apiKey.v1")') is None;assert not errors,errors
 print('PASS: default save, fresh context with restored storage, authenticated mock, session-only choice')
 b.close()
