from playwright.sync_api import sync_playwright
import json
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://api.example.test/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('secret');page.get_by_role('button',name='Сохранить настройки').click();calls=[]
 def mock(route):
  req=json.loads(route.request.post_data);system=req['messages'][0]['content'];calls.append(system)
  if 'проверяющий инженер' in system: result='Возможная ошибка: не обработан пустой ввод.'
  elif 'Исправь предложенные' in system: result=json.dumps({'summary':'Исправленный вариант','files':[{'path':'index.js','content':'fixed'}]},ensure_ascii=False)
  else: result=json.dumps({'summary':'Первый вариант','files':[{'path':'index.js','content':'initial'}]},ensure_ascii=False)
  route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':result}}]},ensure_ascii=False))
 page.route('https://api.example.test/**',mock);page.locator('[data-view=developer]').click();page.locator('#projectName').fill('Проект');page.get_by_role('button',name='Создать проект').click();assert not page.locator('#autoRefine').is_checked();page.locator('#autoRefine').check();page.locator('#devPrompt').fill('Сделай проект');page.locator('#devGenerate').click();page.get_by_text('Исправленный вариант',exact=False).wait_for();assert len(calls)==3;assert 'fixed' in page.locator('#proposalPreview').inner_text();assert 'Возможная ошибка' in page.locator('#reviewResult').inner_text();assert 'повторная проверка' in page.locator('#reviewResult').inner_text();assert 'исправленное предложение' in page.locator('#buildLog').inner_text();assert 'index.js' not in page.locator('#fileList').inner_text();page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert page.locator('#autoRefine').is_checked();assert 'fixed' in page.locator('#proposalPreview').inner_text();assert len(calls)==3;assert not errors,errors
 print('PASS: opt-in bounded automatic AI review/fix, no automatic apply or retry, persistence')
 b.close()
