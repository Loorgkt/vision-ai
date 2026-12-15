from playwright.sync_api import sync_playwright
import json
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox']);c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
 page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto('http://127.0.0.1:8765/',wait_until='networkidle');assert page.locator('[data-view=memory]').count()==0
 page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://api.example.test/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('secret');page.get_by_role('button',name='Сохранить настройки').click()
 requests=[]
 def mock(route):
  requests.append(json.loads(route.request.post_data)['messages']);route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
 page.route('https://api.example.test/**',mock);page.locator('#prompt').fill('Первый разговор об играх');page.locator('#send').click();page.locator('#messages .assistant').wait_for();page.get_by_role('button',name='Новый чат').click();page.locator('#prompt').fill('Помнишь о чём говорили?');page.locator('#send').click();page.locator('#messages .assistant').wait_for();assert 'Первый разговор об играх' in json.dumps(requests[-1],ensure_ascii=False)
 page.locator('[data-view=settings]').click();page.locator('#crossChat').uncheck();page.locator('[data-view=chat]').click();page.locator('#prompt').fill('Без прошлого');page.locator('#send').click();page.locator('#messages .assistant').nth(1).wait_for();assert 'Первый разговор об играх' not in json.dumps(requests[-1],ensure_ascii=False)
 # Seed a long current conversation, ensuring first turn and latest turn survive.
 page.evaluate('''() => {let s=JSON.parse(localStorage.getItem('vision.web.v1'));let ch=s.conversations.find(c=>c.id===s.current);ch.messages=[{role:'user',content:'НАЧАЛО ПРОЕКТА'},...Array.from({length:40},(_,i)=>({role:i%2?'assistant':'user',content:'промежуток'+i+'x'.repeat(1200)}))];s.memory=['старая заметка'];localStorage.setItem('vision.web.v1',JSON.stringify(s));}''')
 page.reload(wait_until='networkidle');page.locator('[data-view=chat]').click();page.locator('#prompt').fill('ПОСЛЕДНИЙ ВОПРОС');page.locator('#send').click();page.locator('#messages .assistant').last.wait_for();data=requests[-1];encoded=json.dumps(data,ensure_ascii=False);assert 'НАЧАЛО ПРОЕКТА' in encoded and 'ПОСЛЕДНИЙ ВОПРОС' in encoded and 'промежуточные части пропущены' in encoded and 'старая заметка' in encoded;assert len(encoded)<40000
 page.locator('[data-view=settings]').click();assert not page.locator('#crossChat').is_checked();assert page.locator('#legacyMemory').is_visible();page.locator('#legacyMemory summary').click();assert 'старая заметка' in page.locator('#memoryList').inner_text();page.locator('#memoryList button').click();assert page.locator('#legacyMemory').is_hidden();assert not errors,errors
 print('PASS: prior chats, opt-out, bounded long history with start and recent, legacy memory preservation')
 b.close()
