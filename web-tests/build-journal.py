from playwright.sync_api import sync_playwright
import json

with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox'])
 c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,accept_downloads=True)
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle')
 page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://api.example.test/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('test-secret');page.get_by_role('button',name='Сохранить настройки').click()
 def mock(route):
  req=json.loads(route.request.post_data);assert 'Сделай сайт' in req['messages'][1]['content']
  content={'summary':'Создать сайт','files':[{'path':'index.html','content':'<h1>Привет</h1>'}]}
  route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':json.dumps(content,ensure_ascii=False)}}]}))
 page.route('https://api.example.test/**',mock);page.locator('[data-view=developer]').click();page.locator('#projectName').fill('Сайт');page.locator('#projectDescription').fill('Сделай сайт');page.get_by_role('button',name='Создать проект').click()
 page.locator('#proposal:visible').wait_for();assert 'index.html' in page.locator('#buildLog').inner_text();assert 'Код не запускался' in page.locator('#buildLog').inner_text()
 page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert page.locator('#proposal').is_visible();assert '<h1>Привет</h1>' in page.locator('#proposalPreview').inner_text();assert 'Ожидает' in page.locator('#buildStatus').inner_text()
 with page.expect_download() as report:page.locator('#journalExport').click()
 text=open(report.value.path(),encoding='utf-8').read();assert 'index.html' in text and 'тесты не проводились' in text and 'test-secret' not in text
 page.on('dialog',lambda dialog:dialog.accept());page.locator('#proposalApply').click();assert 'применены' in page.locator('#buildStatus').inner_text();page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert page.locator('#proposal').is_hidden();assert 'index.html' in page.locator('#fileList').inner_text()
 # Simulate an interrupted request recorded before browser restart.
 page.evaluate('''() => {const state=JSON.parse(localStorage.getItem('vision.web.v1'));state.projects[0].buildStatus='Запрос выполняется';localStorage.setItem('vision.web.v1',JSON.stringify(state));}''')
 page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert 'прерван' in page.locator('#buildStatus').inner_text();assert 'не поддерживается' in page.locator('#buildLog').inner_text()
 assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');assert not errors,errors
 print('PASS: description, mock generation, journal, pending proposal recovery, report, apply and interrupted request')
 b.close()
