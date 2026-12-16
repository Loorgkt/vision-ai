from playwright.sync_api import sync_playwright
import json
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://provider.example/v1');page.locator('#apiModel').fill('primary');page.locator('#apiKey').fill('test-secret');page.get_by_text('Модели для задач и резерв').click();page.locator('#modelArchitect').fill('architect');page.locator('#modelDeveloper').fill('developer');page.locator('#modelReviewer').fill('reviewer');page.locator('#modelFallbacks').fill('reserve, reserve');page.locator('#fallbackEnabled').check();page.get_by_role('button',name='Сохранить настройки').click();calls=[]
 def mock(route):
  req=json.loads(route.request.post_data);model=req['model'];calls.append(model);assert route.request.headers.get('authorization')=='Bearer test-secret'
  if model=='architect':route.fulfill(status=429,body='limit');return
  if model=='developer':route.fulfill(status=401,body='bad credentials');return
  if model=='primary':route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n');return
  assert model=='reserve';plan={'summary':'План','steps':[{'title':'Шаг один','details':'Создать файл'},{'title':'Шаг два','details':'Добавить тест'}]};route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':json.dumps(plan,ensure_ascii=False)}}]}))
 page.route('https://provider.example/**',mock);page.locator('[data-view=developer]').click();page.locator('#projectName').fill('Проект');page.get_by_role('button',name='Создать проект').click();page.locator('#devPrompt').fill('Сделать сайт');page.locator('#planGenerate').click();page.get_by_text('План',exact=True).wait_for();assert calls==['architect','reserve'];assert '429' in page.locator('#buildLog').inner_text()
 page.locator('#devGenerate').click();page.locator('#devError').get_by_text('Ошибка сервера 401',exact=False).wait_for();assert calls==['architect','reserve','developer']
 page.locator('[data-view=chat]').click();page.locator('#prompt').fill('Привет');page.locator('#send').click();page.get_by_text('ok',exact=False).wait_for();assert calls[-1]=='primary';page.reload(wait_until='networkidle');page.locator('[data-view=settings]').click();page.get_by_text('Модели для задач и резерв').click();assert page.locator('#modelArchitect').input_value()=='architect';assert page.locator('#fallbackEnabled').is_checked();assert 'test-secret' not in page.evaluate('localStorage.getItem("vision.web.v1")');assert not errors,errors
 print('PASS: task routing, configured fallback on 429, no fallback on 401, chat model and persistence')
 b.close()
