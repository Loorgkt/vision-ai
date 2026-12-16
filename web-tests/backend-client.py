from playwright.sync_api import sync_playwright
import json
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True);page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto('http://127.0.0.1:8765/',wait_until='networkidle');requests=[];jid='a'*32
 def mock(route):
  req=route.request;requests.append((req.method,req.url,req.headers,req.post_data));assert req.headers.get('authorization')=='Bearer '+('test-token-'+'x'*40);assert 'test-token' not in req.url
  if req.url.endswith('/health'): body={'status':'ok','executor':'disabled'}
  elif req.method=='POST' and req.url.endswith('/jobs'): body={'id':jid,'created':True}
  elif req.method=='DELETE': body={'deleted':True}
  else: body={'id':jid,'state':'done'}
  route.fulfill(status=200,headers={'access-control-allow-origin':'*','content-type':'application/json'},body=json.dumps(body))
 page.route('https://backend.example/**',mock)
 result=page.evaluate('''async (id) => {
  let client=VisionBackendClient.create('https://backend.example/v1','test-token-'+'x'.repeat(40));
  let h=await client.health();let s=await client.submitValidation([{path:'config.json',content:'{}'}],'retry-1');let g=await client.get(id);let d=await client.remove(id);
  let blocked=0;try {VisionBackendClient.create('http://backend.example','test-token-'+'x'.repeat(40));}catch(_){blocked++;}
  try {await client.get('../other');}catch(_){blocked++;}
  try {VisionBackendClient.create('https://user:pass@backend.example','test-token-'+'x'.repeat(40));}catch(_){blocked++;}
  return {h,s,g,d,blocked,local:JSON.stringify(localStorage)};
 }''',jid)
 assert result['h']['executor']=='disabled' and result['s']['id']==jid and result['d']['deleted'] and result['blocked']==3
 assert 'test-token' not in result['local'];assert [r[0] for r in requests]==['GET','POST','GET','DELETE'];assert requests[1][2]['idempotency-key']=='retry-1';assert json.loads(requests[1][3])['kind']=='validate_project';assert not errors,errors
 # A redirect must not forward the bearer token to a second origin.
 page.unroute('https://backend.example/**');other=[]
 page.route('https://backend.example/**',lambda route: route.fulfill(status=302,headers={'location':'https://other.example/leak','access-control-allow-origin':'*'}))
 page.route('https://other.example/**',lambda route: (other.append(route.request.url),route.abort()))
 failed=page.evaluate('''async()=>{try{await VisionBackendClient.create('https://backend.example','test-token-'+'x'.repeat(40)).health();return false}catch(_){return true}}''');assert failed and not other
 print('PASS: HTTPS-only transport, bearer protection, fixed routes, idempotency, redirect rejected, no token persistence')
 b.close()
