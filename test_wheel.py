import logging,tempfile,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
logging.basicConfig(level=logging.INFO)
try:
 with tempfile.TemporaryDirectory(prefix='cxl-wheel-') as tmp,sync_playwright() as pw:
  b=pw.chromium.launch(channel='msedge',headless=True);h=Path(tmp)/'index.html'
  with zipfile.ZipFile('mobile/CodexLink.apk') as z:h.write_bytes(z.read('assets/index.html'));h.with_name('markdown-it.min.js').write_bytes(z.read('assets/markdown-it.min.js'))
  assert h.read_bytes()==Path('mobile/android/index.html').read_bytes()
  page=b.new_page(viewport={'width':410,'height':864},has_touch=True,is_mobile=True,device_scale_factor=2)
  page.set_default_timeout(2500);page.set_default_navigation_timeout(30000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.add_init_script('window.log=[];window.Phone={write:s=>log.push(JSON.parse(s))}')
  cdp=page.context.new_cdp_session(page)
  def dispatch(kind,x=0,y=0):
   cdp.send('Input.dispatchTouchEvent',dict(type='touch'+kind,touchPoints=[] if kind=='End' else [dict(x=x,y=y)]))
  def rx(op,**kw):page.evaluate('m=>handle(m)',dict(op=op,**kw))
  def setup(n):
   page.goto(h.as_uri());rx('status',label='qa',version=9,ready=True,cacheScope='qa');rx('catalog',projects=[dict(id='p',name='手机助手'),dict(id='q',name='工作笔记')],models=[],roots=[])
   names=['整理工作笔记','优化手机端首页','导出测试报告','检查新版本','跟进文件上传','生成项目说明']
   rx('threads',rows=[dict(id=str(i),project='p' if i%2 else 'q',title=names[i] if i<len(names) else '历史 #'+str(i)) for i in range(n)],more=False,scope='')
   return page.locator('.stack').bounding_box()
  def ids():return page.locator('.rollerCard').evaluate_all('els=>els.map(e=>Number(e.dataset.thread))')
  def shot(key):page.screenshot(path='acceptance/wheel-'+key+'.png',scale='css')
  def move(step,mid=False):
   x=190;y=box['y']+(90 if step>0 else 33);dispatch('Start',x,y)
   for j in range(1,7):
    dispatch('Move',x+1,y-step*j*10);page.wait_for_timeout(16)
    if j==3 and mid:
     shot('moving');rx('threads',scope='',more=False,rows=[dict(id='48',project='p',title='补齐历史')]);assert page.evaluate('!!swipe')
   page.wait_for_timeout(100);dispatch('End');page.wait_for_timeout(360);assert page.evaluate('!tid && !swipe')
  box=setup(48);assert box['height']==122 and box['width']==374 and ids()==[47,0,1];shot('start')
  assert page.locator('.resume b').inner_text()=='整理工作笔记'
  assert page.locator('.resume').bounding_box()['height']==78
  assert page.locator('.nextCard').evaluate_all('''els=>els.length===2&&els.every(e=>getComputedStyle(e).opacity==='0.5'&&getComputedStyle(e,'::before').opacity==='0'&&getComputedStyle(e).borderTopColor.endsWith(', 0)'))''')
  assert page.locator('.resume').evaluate("e=>getComputedStyle(e,'::before').opacity==='1'")
  for i in range(1,5):
   move(1,i==1);assert ids()==[i-1,i,i+1],ids()
   if i==1:shot('end')
  move(-1);assert ids()==[2,3,4];logging.info('PASS 122px, vertical touch, both directions, 49 conversations, activity while dragging')
  rx('activityStatus',tid='1',active=True,pending=False);assert ids()==[2,3,4]
  page.evaluate("go('dash');go('home')");assert ids()==[48,0,1]
  move(-1);assert ids()==[47,48,0];move(1);assert ids()==[48,0,1]
  page.evaluate("upsert({id:'49',project:'p',title:'最新会话'},true);refreshDeck()");assert ids()==[49,0,1]
  page.evaluate("go('list');go('home')");assert ids()==[48,49,0]
  logging.info('PASS first centered, wrap, stable after swipe, newest on re-entry')
  for index,y in zip([4,0,1],[13,61,109]):
   box=setup(5);page.touchscreen.tap(195,box['y']+y);page.locator('.chat').wait_for();assert page.evaluate('tid')==str(index)
  for n in [1,2,3]:
   box=setup(n);assert len(ids())==n and page.locator('.resume').get_attribute('data-thread')=='0'
   if n>1:move(1);assert len(set(ids()))==n
  for w,hgt in [(320,700),(360,800),(430,920)]:
   page.set_viewport_size(dict(width=w,height=hgt));box=setup(14);assert box['height']==122 and box['width']==w-36
   page.evaluate("document.body.classList.add('dark')");move(1);assert ids()==[0,1,2]
   if w==360:shot('dark')
  assert not errors,errors;logging.info('PASS tap each position, single/pair/three, 320-430 widths, dark theme');b.close()
except Exception:logging.exception('roller verification');raise
