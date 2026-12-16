from playwright.sync_api import sync_playwright
import json
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://provider.example/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('test-secret');page.get_by_role('button',name='Сохранить настройки').click()
 def mock(route):
  req=json.loads(route.request.post_data)
  if 'проверяющий инженер' in req['messages'][0]['content']:
   assert 'bad.json' in req['messages'][1]['content'] and 'ошибок: 1' in req['messages'][1]['content'];text='Исправьте bad.json.'
  else:text=json.dumps({'summary':'Набор','files':[{'path':'bad.json','content':'{not valid'},{'path':'ok.json','content':'{"ok":true}'},{'path':'index.js','content':'this is invalid js'}]},ensure_ascii=False)
  route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':text}}]},ensure_ascii=False))
 page.route('https://provider.example/**',mock);page.locator('[data-view=developer]').click();page.locator('#projectName').fill('Проект');page.get_by_role('button',name='Создать проект').click();page.locator('#devPrompt').fill('Сделай проект');page.locator('#devGenerate').click();page.locator('#proposal:visible').wait_for();txt=page.locator('#proposalChecks').inner_text();assert '2 файлов' in txt and 'ошибок: 1' in txt and 'bad.json' in txt and 'Другие языки' in txt;page.locator('#reviewProposal').click();page.get_by_text('Исправьте bad.json.').wait_for();assert 'bad.json' in page.locator('#buildLog').inner_text();assert not errors,errors
 print('PASS: real JSON syntax checks, errors fed to reviewer, no claim of JS execution')
 b.close()
