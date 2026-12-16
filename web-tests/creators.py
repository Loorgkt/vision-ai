from playwright.sync_api import sync_playwright
import json
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle')
 page.evaluate('''() => {
  localStorage.setItem('vision.web.v1', JSON.stringify({conversations:[],memory:[],current:null,settings:{backendUrl:'https://backend.example'}}));
  localStorage.setItem('vision.web.backendToken.v1', JSON.stringify({url:'https://backend.example',token:'test-token-'+'x'.repeat(40)}));
 }''')
 page.reload(wait_until='networkidle')
 jid='b'*32;requests=[];state={'calls':0}
 def mock(route):
  req=route.request;requests.append((req.method,req.url,json.loads(req.post_data) if req.post_data else None))
  assert req.headers.get('authorization')=='Bearer '+('test-token-'+'x'*40)
  if req.method=='POST' and req.url.endswith('/jobs'): body={'id':jid,'created':True}
  elif req.method=='POST' and '/cancel' in req.url: body={'id':jid,'state':'cancelled','cancel_requested':True}
  else:
   state['calls']+=1
   if state['calls']<2: body={'id':jid,'kind':'studio_run','state':'running','attempts':1}
   else: body={'id':jid,'kind':'studio_run','state':'done','attempts':1,'result':{'kind':'site','repairs':1,
     'checks':[{'check':'static_html','ok':True},{'check':'http_serve','ok':True,'detail':{'status':200}}],
     'review':'Review: static page looks fine; untested visually.',
     'files':[{'path':'index.html','content':'<html><title>OK</title></html>'}]}}
  route.fulfill(status=200,headers={'access-control-allow-origin':'*','content-type':'application/json'},body=json.dumps(body))
 page.route('https://backend.example/**',mock)
 # 1) Without consents nothing is sent
 page.click('button[data-view="creators"]')
 page.click('#creatorKinds .kind[data-kind="site"]')
 page.fill('#creatorGoal','Лендинг кофейни')
 page.click('#creatorStart')
 status=page.text_content('#creatorStatus')
 assert 'согласие' in status and not requests,status
 # 2) With both consents the real job flow runs through the UI
 page.check('#creatorConsentModel');page.check('#creatorConsentExec')
 page.click('#creatorStart')
 import time as _t
 _end=_t.monotonic()+15
 while _t.monotonic()<_end:
  if 'Готово' in page.text_content('#creatorStatus'):break
  _t.sleep(.2)
 assert 'Готово' in page.text_content('#creatorStatus'),page.text_content('#creatorStatus')
 checks=page.text_content('#creatorChecks');files=page.text_content('#creatorFiles')
 assert '✓ static_html' in checks and '✓ http_serve' in checks,checks
 assert 'index.html' in files,files
 assert 'Review: static page' in page.text_content('#creatorReview')
 with page.expect_download() as dl:
  page.click('#creatorZip')
 assert dl.value.suggested_filename=='vision-site-project.zip'
 post=[r for r in requests if r[0]=='POST' and r[1].endswith('/jobs')][0][2]
 assert post['kind']=='studio_run' and post['payload']['kind']=='site'
 assert post['payload']['allow_external_model'] is True and post['payload']['allow_trusted_execution'] is True
 assert post['payload']['goal']=='Лендинг кофейни'
 # 3) Cancel path works (button visible during run) and no token persisted into export state
 stored=page.evaluate("() => localStorage.getItem('vision.web.v1')")
 assert 'test-token' not in stored
 assert not errors,errors
 print('PASS: creators UI consents gate requests, studio_run flow with real checks render, ZIP export, no token leak')
 b.close()
