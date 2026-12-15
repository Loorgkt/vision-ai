from playwright.sync_api import sync_playwright
import json

with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://api.example.test/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('secret');page.get_by_role('button',name='Сохранить настройки').click()
 counts={'fix':0}
 def mock(route):
  data=json.loads(route.request.post_data);system=data['messages'][0]['content']
  if 'проверяющий инженер' in system: out='Проверьте обработку ошибок в index.js; тесты не запускались.'
  elif 'Исправь предложенные' in system:
   counts['fix']+=1
   out=json.dumps({'summary':'Исправил','files':[{'path':'../evil' if counts['fix']==1 else 'index.js','content':'fixed'}]},ensure_ascii=False)
  else: out=json.dumps({'summary':'Первый вариант','files':[{'path':'index.js','content':'initial'}]},ensure_ascii=False)
  route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':out}}]},ensure_ascii=False))
 page.route('https://api.example.test/**',mock);page.locator('[data-view=developer]').click();page.locator('#projectName').fill('Проект');page.get_by_role('button',name='Создать проект').click();page.locator('#devPrompt').fill('Сделай проект');page.locator('#devGenerate').click();page.locator('#proposal:visible').wait_for();page.locator('#reviewProposal').click();page.get_by_text('Проверьте обработку ошибок',exact=False).wait_for()
 page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert 'Проверьте обработку' in page.locator('#reviewResult').inner_text();page.locator('#fixProposal').click();page.get_by_text('Не удалось завершить исправление',exact=False).wait_for();assert 'initial' in page.locator('#proposalPreview').inner_text();assert 'Проверьте обработку' in page.locator('#reviewResult').inner_text()
 page.locator('#fixProposal').click();page.get_by_text('Исправил',exact=False).wait_for();assert 'fixed' in page.locator('#proposalPreview').inner_text();assert 'повторная проверка' in page.locator('#reviewResult').inner_text();page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert 'fixed' in page.locator('#proposalPreview').inner_text();page.on('dialog',lambda d:d.accept());page.locator('#proposalApply').click();assert 'fixed' in page.evaluate('localStorage.getItem("vision.web.v1")');assert not errors,errors
 print('PASS: AI review, persistence, invalid correction rejection, revised proposal and manual apply')
 b.close()
