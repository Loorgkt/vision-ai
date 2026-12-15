from playwright.sync_api import sync_playwright
import json
import zipfile

with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox'])
 c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle')
 page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://api.example.test/v1');page.locator('#apiModel').fill('test-model');page.locator('#apiKey').fill('test-secret');page.get_by_role('button',name='Сохранить настройки').click()
 page.locator('[data-view=developer]').click();page.locator('#projectName').fill('Мой проект');page.get_by_role('button',name='Создать проект').click()
 page.locator('#filePath').fill('../escape.js');page.locator('#fileAdd button').click();assert 'Недопустимый путь' in page.locator('#devError').inner_text()
 page.locator('#filePath').fill('src/app.js');page.locator('#fileAdd button').click();page.locator('#fileContent').fill('let x = 1;');page.locator('#fileSave').click();assert 'сохранён' in page.locator('#devStatus').inner_text()
 def mock(route):
  req=route.request;payload=json.loads(req.post_data);assert payload['stream'] is False;assert 'let x = 1;' in payload['messages'][1]['content']
  content={'summary':'План: улучшить файл','files':[{'path':'src/app.js','content':'let x = 2;'}, {'path':'README.md','content':'# Проект'}]}
  route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':json.dumps(content,ensure_ascii=False)}}]}))
 page.route('https://api.example.test/**',mock);page.locator('#devPrompt').fill('Улучши проект');page.locator('#devGenerate').click();page.locator('#proposal:visible').wait_for();assert 'let x = 2;' in page.locator('#proposalPreview').inner_text();assert 'let x = 1;' in page.evaluate('localStorage.getItem("vision.web.v1")')
 page.on('dialog',lambda dialog:dialog.accept());page.locator('#proposalApply').click();assert 'Изменения сохранены' in page.locator('#devStatus').inner_text();assert 'let x = 2;' in page.evaluate('localStorage.getItem("vision.web.v1")');assert 'test-secret' not in page.evaluate('localStorage.getItem("vision.web.v1")')
 page.reload(wait_until='networkidle');page.locator('[data-view=developer]').click();assert page.locator('#projectTitle').inner_text()=='Мой проект';assert 'src/app.js' in page.locator('#fileList').inner_text()
 bad={'format':'vision-web-project','version':1,'project':{'name':'bad','kind':'web','files':[{'path':'../escape','content':'bad'}]}}
 page.locator('#projectImport').set_input_files({'name':'bad.json','mimeType':'application/json','buffer':json.dumps(bad).encode()});page.wait_for_timeout(100);assert 'недопустимый путь' in page.locator('#devError').inner_text().lower();assert page.locator('#projectTitle').inner_text()=='Мой проект'
 good={'format':'vision-web-project','version':1,'project':{'name':'Резервная копия','kind':'web','files':[{'path':'readme.txt','content':'тест'}, {'path':'папка/файл.txt','content':'Привет'}]}}
 page.locator('#projectImport').set_input_files({'name':'good.json','mimeType':'application/json','buffer':json.dumps(good,ensure_ascii=False).encode()});page.get_by_text('Проект импортирован.').wait_for();assert page.locator('#projectTitle').inner_text()=='Резервная копия'
 with page.expect_download() as downloaded: page.locator('#projectZip').click()
 with zipfile.ZipFile(downloaded.value.path()) as archive:
  assert archive.namelist()==['readme.txt','папка/файл.txt'];assert archive.read('readme.txt').decode()=='тест';assert archive.read('папка/файл.txt').decode()=='Привет';assert archive.testzip() is None
 page.unroute('https://api.example.test/**');page.route('https://api.example.test/**',lambda route:route.fulfill(status=200,content_type='application/json',body=json.dumps({'choices':[{'message':{'content':json.dumps({'summary':'bad','files':[{'path':'../../evil','content':'<script>alert(1)</script>'}]})}}]})))
 page.locator('#devPrompt').fill('Принять вредный ответ');page.locator('#devGenerate').click();page.get_by_text('Не удалось подготовить изменения:',exact=False).wait_for();assert page.locator('#proposal').is_hidden();assert 'readme.txt' in page.locator('#fileList').inner_text();assert not errors,errors
 print('PASS: project/files, path traversal rejection, mock model proposal, explicit apply, persistence, ephemeral API key')
 b.close()
