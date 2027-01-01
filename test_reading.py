import logging,base64,tempfile,zipfile,sys,json
from pathlib import Path
from playwright.sync_api import sync_playwright
from documents098 import read_document,PART
logging.basicConfig(level=logging.INFO)
TABLE='''| 测试项目 | 修复前 | 修复后 |
|---|---|---|
| 缩略图加载 | ❌ | ✅ |
| 点击查看大图 | ❌ | ✅ |
| 重新打开对话 | ❌ | ✅ |
| 首次加载后临时文件被清理 | ❌ | ✅ 缓存有效期内 |

同时增加了加载失败自动重试和图片缓存。'''
RICH='''## 预览文件

**验收清单**

- [x] 预览表格
- [ ] 导出结果

> 说明：文件保留在当前项目中。

1. 在手机上查看 `报告.md`。
2. 长按选中需要的文字。

```python
if ready:
    print("整理工作笔记，导出最后一份验收报告")
```

|文件|说明|
|:---|---:|
| [预览](/D:/qa/预览.html) | **文档** |
| [交互](/D:/qa/长文档.HTM) | A \\| B |'''
try:
 with tempfile.TemporaryDirectory(prefix='cxl-reading-') as tmp,sync_playwright() as pw:
  root=Path(tmp);errors=[]
  with zipfile.ZipFile('mobile/CodexLink.apk') as z:
   for name in ('index.html','markdown-it.min.js'):
    data=z.read('assets/'+name);assert data==Path('mobile/android',name).read_bytes();(root/name).write_bytes(data)
  b=pw.chromium.launch(channel='msedge',headless=True);p=b.new_page(viewport={'width':390,'height':844},has_touch=True,is_mobile=True,device_scale_factor=2);p.set_default_timeout(2800);p.set_default_navigation_timeout(30000)
  p.on('pageerror',lambda e:errors.append(str(e)))
  p.add_init_script('''window.calls=[];window.out=[];window.Phone={write:s=>out.push(JSON.parse(s)),documentChunk:(...a)=>{calls.push(a);return true},useDocument:(...a)=>{calls.push(a);return true},cancelDocument(){},copyCode:s=>{window.copied=s;return true}}''')
  p.goto((root/'index.html').as_uri());assert p.evaluate('!!markdown'),errors
  def rx(op,**kw):p.evaluate('m=>handle(m)',dict(op=op,**kw))
  def snap(text):
   rx('snapshot',tid='t',turn='',messages=[dict(text=text)]);p.evaluate('draw(true)');p.evaluate("$('.chat').scrollTop=0")
  def shot(name):p.screenshot(path='acceptance/'+name+'.png',scale='css')
  rx('status',version=9,ready=True,label='qa',computer='我的电脑',cacheScope='qa',documentLinks=True,documentParts=True)
  rx('catalog',projects=[dict(id='p',name='手机助手')],models=[],roots=[])
  rx('threads',rows=[dict(id='t',project='p',title='检查图片加载')],more=False,scope='');p.locator('.resume').tap()
  snap(TABLE);shot('table');assert p.locator('.md th').count()==3 and p.locator('.md td').count()==12
  for w in (320,360,390,430):
   p.set_viewport_size({'width':w,'height':800});assert p.evaluate("$('.chat').scrollWidth===$('.chat').clientWidth&&$('.tablebox').scrollWidth<=$('.tablebox').clientWidth+1"),w
   if w==320:p.evaluate("document.body.classList.add('dark')");p.wait_for_timeout(360);shot('table-dark');p.evaluate("document.body.classList.remove('dark')")
  p.set_viewport_size(dict(width=390,height=844));snap(RICH);shot('rich');assert p.locator('li.check').count()==2 and p.locator('.docLink').count()==2
  assert p.locator('td').last.inner_text()=='A | B';p.locator('[data-a=copyCode]').tap();assert p.evaluate('copied').startswith('if ready:\n    print(')
  logging.info('PASS screenshot table, 320-430 widths, dark mode, headings, links, task list, quote, copy code')
  sample='<!doctype html><meta charset=utf-8><button id="go" onclick="this.textContent=123">预览</button><script>document.title=typeof Phone</script>'
  for i,name in enumerate(['预览.html','长文档.HTM']):
   data=(sample+('<!--'+'字'*100000+'-->' if i else '')).encode();(root/name).write_bytes(data);target='/'+(root/name).as_posix();meta=read_document(root,target)
   p.evaluate('calls.length=0');p.locator('.docLink').nth(i).tap();q=p.evaluate('out.at(-1)');rx('document',req=q['req'],tid='t',**meta)
   if i:
    for offset in range(0,len(data),PART):
     q=p.evaluate('out.at(-1)');assert q['offset']==offset and q['revision']==meta['revision'];rx('document',req=q['req'],tid='t',**read_document(root,target,offset,meta['revision']))
   calls=p.evaluate('calls');assert calls[-1][1]=='html' and b''.join(base64.b64decode(c[-1]) for c in calls[:-1])==data
   assert p.locator('#go').count()==0 and not p.locator('.document script').count();p.locator('[data-a=close]').tap()
  java=Path('mobile/android/Probe.java').read_text('utf8');head=json.loads(java.split('String HTML_HEAD=')[1].split(';\n')[0]);v=b.new_page();v.goto('data:text/html;base64,'+base64.b64encode((head+sample).encode()).decode());assert v.title()=='undefined';v.locator('#go').click();assert v.inner_text('#go')=='123';v.close()
  viewer=java.split('private void openPreview(')[1].split('private Document saving;')[0]
  assert 'setBlockNetworkLoads(true)' in viewer and 'addJavascriptInterface' not in viewer
  intercept=viewer.split('shouldInterceptRequest(')[1].split('\n   }')[0]
  assert intercept.index('if("data".equalsIgnoreCase(r.getUrl().getScheme()))return null;') < intercept.index('403,"Offline"')
  logging.info('PASS HTML sample and chunked bytes, no HTML in bridge page, offline payload interaction in separate browser page')
  snap('示例\n\n```md\n'+TABLE+'\n```\n\n<script>bad()</script>\n\n![图](https://example.invalid/a.jpg)')
  assert not p.locator('.md table,.md script,.md img').count() and '|---|' in p.locator('pre').inner_text()
  wide='| 名称 | 一月 | 二月 | 三月 | 四月 | 五月 | 六月 | 七月 |\n'+'|---'*8+'|\n|统计|1|2|3|4|5|6|7|'
  snap(wide);assert p.evaluate("$('.tablebox').scrollWidth>$('.tablebox').clientWidth&&$('.chat').scrollWidth===$('.chat').clientWidth")
  cdp=p.context.new_cdp_session(p);y=p.locator('table').bounding_box()['y']+30
  for kind,x in [('Start',300),('Move',265),('Move',230),('Move',180),('Move',155),('End',0)]:cdp.send('Input.dispatchTouchEvent',dict(type='touch'+kind,touchPoints=[] if kind=='End' else [dict(x=x,y=y)]))
  p.wait_for_timeout(420);x=p.evaluate("$('.tablebox').scrollLeft");assert x>20,x
  p.evaluate("messages[0].text+='\\n\\n继续回复';refreshChat()");assert abs(p.evaluate("$('.tablebox').scrollLeft")-x)<2
  assert not errors,errors;b.close();logging.info('PASS escaped content, wide touch scroll and streaming position')
except Exception:logging.exception('reading');raise
