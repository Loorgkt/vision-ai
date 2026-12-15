from playwright.sync_api import sync_playwright
import json

with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://api.example.test/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('secret');page.get_by_role('button',name='Сохранить настройки').click()
 def mock(route):
  data=json.loads(route.request.post_data);system=data['messages'][0]['content']
  if 'планировщик' in system:
   out={'summary':'Создадим сайт по этапам','steps':[{'title':'Каркас','details':'Создать HTML'},{'title':'Оформление','details':'Добавить CSS'}]}
  else:
   assert 'Выполни только этап 1' in data['messages'][1]['content'];out={'summary':'Каркас','files':[{'path':'index.html','content':'<p>Привет</p>'}]}
  route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':json.dumps(out,ensure_ascii=False)}}]}))
 page.route('https://api.example.test/**',mock);page.locator('[data-view=developer]').click();page.locator('#projectName').fill('Проект');page.get_by_role('button',name='Создать проект').click();page.locator('#devPrompt').fill('Сделай большой сайт');page.locator('#planGenerate').click();page.get_by_text('Создадим сайт по этапам').wait_for();assert page.locator('#planSteps li').count()==2
 page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert page.locator('#planSteps li').count()==2;page.locator('#planSteps li').nth(0).get_by_role('button').click();page.locator('#proposal:visible').wait_for();page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert page.locator('#proposal').is_visible();page.on('dialog',lambda d:d.accept());page.locator('#proposalApply').click();assert 'Применено' in page.locator('#planSteps li').nth(0).inner_text();page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert 'Применено' in page.locator('#planSteps li').nth(0).inner_text();assert 'Ожидает' in page.locator('#planSteps li').nth(1).inner_text();assert 'index.html' in page.locator('#fileList').inner_text();assert not errors,errors
 print('PASS: model plan, saved steps, generation, proposal recovery, explicit apply and step progress')
 b.close()
