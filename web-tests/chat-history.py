from playwright.sync_api import sync_playwright
import json

with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox'])
    c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    page=c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto('http://127.0.0.1:8765/',wait_until='networkidle')
    page.locator('[data-view=settings]').click();page.locator('#apiUrl').fill('https://api.example.test/v1');page.locator('#apiModel').fill('model');page.locator('#apiKey').fill('test-key');page.get_by_role('button',name='Сохранить настройки').click()
    requests=[]
    def mock(route):
        requests.append(json.loads(route.request.post_data)['messages'])
        route.fulfill(status=200,content_type='text/event-stream',body='data: {"choices":[{"delta":{"content":"Ответ"}}]}\n\ndata: [DONE]\n\n')
    page.route('https://api.example.test/**',mock)
    page.locator('#prompt').fill('Первый разговор');page.locator('#send').click();page.locator('#messages .message.assistant').wait_for()
    page.get_by_role('button',name='Новый чат').click();assert page.get_by_text('Начните с идеи').is_visible();page.locator('#prompt').fill('Второй разговор');page.locator('#send').click();page.locator('#messages .message.assistant').wait_for();assert [m['content'] for m in requests[1] if m['role']=='user']==['Второй разговор'];assert 'Первый разговор' in requests[1][0]['content']
    assert page.locator('#conversationList button').count()==2
    page.locator('#conversationList button',has_text='Первый разговор').click();assert 'Первый разговор' in page.locator('#messages').inner_text();assert 'Второй разговор' not in page.locator('#messages').inner_text()
    page.on('dialog',lambda d:d.accept('Важный чат') if d.type=='prompt' else d.accept())
    page.locator('#renameChat').click();assert page.locator('#conversationTitle').inner_text()=='Важный чат'
    page.reload(wait_until='networkidle');page.locator('[data-view=chat]').click();assert page.locator('#conversationTitle').inner_text()=='Важный чат';page.locator('#deleteChat').click();assert page.locator('#conversationList button').count()==1;assert 'Второй разговор' in page.locator('#messages').inner_text();assert not errors,errors
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    print('PASS: new chat, context isolation, switching, rename, reload, delete, mobile layout')
    b.close()
