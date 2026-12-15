from playwright.sync_api import sync_playwright
from PIL import Image
import io

def image(w,h,color):
    b=io.BytesIO();Image.new('RGBA',(w,h),color).save(b,format='PNG');return b.getvalue()
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox'])
    ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,accept_downloads=True)
    page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto('http://127.0.0.1:8765/',wait_until='networkidle');page.locator('[data-view=platform]').click()
    page.locator('#imageFiles').set_input_files([{'name':'large.png','mimeType':'image/png','buffer':image(800,400,(255,0,0,255))},{'name':'small.png','mimeType':'image/png','buffer':image(80,100,(0,0,0,0))}])
    page.locator('#imageMax').fill('200');page.locator('#imageFormat').select_option('image/png');page.locator('#imageStart').click()
    page.get_by_text('Обработка завершена.',exact=False).wait_for();assert page.locator('.image-job').count()==2
    assert '200 × 100' in page.locator('.image-job').nth(0).inner_text();assert '80 × 100' in page.locator('.image-job').nth(1).inner_text()
    with page.expect_download() as info:page.locator('.image-job a').nth(0).click()
    result=Image.open(info.value.path());assert result.size==(200,100) and result.format=='PNG'
    with page.expect_download() as info:page.locator('.image-job a').nth(1).click()
    result=Image.open(info.value.path()).convert('RGBA');assert result.getpixel((0,0))[3]==0
    page.locator('#imageClear').click();assert page.locator('.image-job').count()==0
    page.locator('#imageFiles').set_input_files([{'name':'bad.png','mimeType':'image/png','buffer':b'not an image'}]);page.locator('#imageStart').click();page.get_by_text('Не удалось прочитать изображение.').wait_for()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth');assert not errors,errors
    print('PASS: local batch queue, resize, PNG downloads, alpha, errors, clearing, mobile layout')
    browser.close()
