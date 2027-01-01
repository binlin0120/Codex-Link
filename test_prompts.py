"""APK UI regression tests. No live account, network, inputs or actions."""
import logging, tempfile,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
logging.basicConfig(level=logging.INFO)
def run(width,height,night):
 p=browser.new_page(viewport=dict(width=width,height=max(660,height)),has_touch=True,is_mobile=True,reduced_motion="reduce",color_scheme="dark" if night else "light")
 errors=[];p.on("pageerror",lambda e:errors.append(str(e)));p.set_default_timeout(2000);p.set_default_navigation_timeout(30000)
 p.add_init_script("window.out=[];window.Phone={write:s=>out.push(JSON.parse(s)),copyCode:()=>true}")
 p.goto((root/'index.html').as_uri())
 def rx(op,**attrs):
  p.evaluate('m=>handle(m)',dict(op=op,tid='t1')|attrs)
  assert not errors,errors
 def hit(k):p.locator('[data-a="'+k+'"]:visible').last.click()
 def modal(name):
  p.wait_for_function("name=>modal===name",arg=name)
  assert p.evaluate("Array.from(document.querySelectorAll('.sheet,.inlineAsk,.pick,.sheet h3,.sheet h2,.sheet textarea')).every(x=>x.scrollWidth-x.clientWidth<=2)"),name
  assert not errors,errors
 rx('status',ready=True,version=9,computer='测试电脑',label='已共享',extras=True)
 rx('catalog',projects=[dict(id='p',name='隔离测试')],models=[],roots=[])
 rx('threads',scope='',rows=[dict(id='t1',title='测试手机选项卡',project='p',active=True)],more=False)
 p.locator('.resume').first.tap()
 rx('snapshot',turn='live',messages=[dict(text='已经完成检查，请选择下一步。')])
 title='测试设备已连接。请选择接下来的验证方式。覆盖升级会重启手机应用，切换电脑端则需要先退出当前共享会话。'
 def ask(tag):rx('question',turn='live',id=tag,rows=[dict(title=title,options=['先用独立验收包，保留日常双端','测试机覆盖升级，稍后再切换电脑','只打包和隔离测试，暂不操作手机'],free=True)])
 def approval(tag):rx('ask',id=tag,title='文件修改确认 · '+'long-filename-'*8,command='测试请求 · 不会执行',choices=['accept','decline'])
 editor=p.locator('.compose textarea');editor.fill('输入中的文字');editor.focus();p.set_viewport_size(dict(width=width,height=height))
 ask('a');modal('question');assert editor.input_value()=='输入中的文字'
 if width==390:p.screenshot(path='acceptance/beta-question.png')
 hit('choice:0:1');ask('a');modal('question')
 assert p.locator('.pick.chosen').count()==1
 approval('b');modal('question');hit('reply')
 assert p.evaluate("out.at(-1).op==='respond' && out.at(-1).answers[0].includes('覆盖升级')")
 rx('dismiss',id='a');modal('approve');rx('resolved',id='b');modal('')
 hit('moremenu');ask('c');modal('moremenu');hit('close');modal('question')
 hit('close');modal('');ask('c');p.wait_for_timeout(120);modal('')
 assert p.locator('.inlineAsk').count()==0 and title not in p.inner_text('.chat')
 hit('moremenu');hit('question:0');modal('question');rx('dismiss',id='c');modal('')
 editor.focus();approval('d');modal('approve');hit('reject');ask('e');modal('')
 rx('resolved',id='d');modal('question')
 rx('turn',turn='live');modal('question');rx('turn',turn='');modal('')
 rx('question',id='foreign',tid='t2',turn='other',rows=[]);modal('')
 rx('turn',turn='live')
 p.evaluate("Phone.isVisible=()=>false");ask('background');modal('')
 p.evaluate("Phone.isVisible=()=>true;notificationOpen('t1')");modal('question');rx('dismiss',id='background');modal('')
 ask('old');modal('question');rx('network',s='lost');modal('')
 assert p.evaluate("out.filter(x=>['answer','respond'].includes(x.op)).length===2")
 logging.info('PASS %s x %s dark=%s focused editor, approval queue, delayed prompt, manual close, same turn, disconnect, foreign id, no duplicate actions',width,height,night);p.close()
try:
 with tempfile.TemporaryDirectory() as t,sync_playwright() as pw:
  root=Path(t)
  with zipfile.ZipFile('mobile/CodexLink.apk') as z:
   for a in ['index.html','markdown-it.min.js']:(root/a).write_bytes(z.read('assets/'+a))
  browser=pw.chromium.launch(channel='msedge',headless=True)
  for args in [(390,844,False),(320,600,False),(360,360,True),(430,900,True)]:run(*args)
  browser.close()
except Exception:
 logging.exception("prompt test failed");raise
