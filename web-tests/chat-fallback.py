from playwright.sync_api import sync_playwright
import json
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=c.new_page();errs=[];page.on('pageerror',lambda e:errs.append(str(e)));page.goto('http://127.0.0.1:8765/',wait_until='networkidle')
 page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://provider.example/v1');page.locator('#apiModel').fill('main-model');page.locator('#apiKey').fill('dummy-key');page.get_by_text('Модели для задач и резерв').click();page.locator('#modelFallbacks').fill('reserve-model');page.locator('#fallbackEnabled').check();page.get_by_role('button',name='Сохранить настройки').click();calls=[]
 def mock(route):
  req=json.loads(route.request.post_data);calls.append(req['model']);
  if req['model']=='main-model':route.fulfill(status=429,body='limit')
  else:route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
 page.route('https://provider.example/**',mock);page.locator('#prompt').fill('Hi');page.locator('#send').click();page.locator('#messages .assistant').wait_for();assert calls==['main-model','reserve-model'];assert 'reserve-model' in page.locator('#modelStatus').inner_text();page.reload(wait_until='networkidle');page.locator('[data-view=chat]').click();assert 'reserve-model' in page.locator('#modelStatus').inner_text();assert not errs,errs
 print('PASS: explicitly configured chat fallback displays actual response model and persists it')
 b.close()
