from pathlib import Path
import logging,base64,tempfile,json
from playwright.sync_api import sync_playwright
logging.basicConfig(level=logging.INFO)
base=Path(__file__).parent;tmp=Path(tempfile.gettempdir())/'cxl-design-render';errors=[]
models=[dict(id='astra',label='GPT-6.3-Astra',default='high',preferred=True,levels='low medium high xhigh max ultra persistent'.split())]+[dict(id=str(i),label='模型 '+str(i),default='low',levels='low medium high xhigh max ultra'.split()) for i in range(10)]
projects=[dict(id='p'+str(i),name=n,paths=['D:/Dev/'+n]) for i,n in enumerate(['Codex Link','视频工作台','个人网站','桌面工具'])]
rows=[dict(id='t'+str(i),title=n,project='p'+str(i//3),active=i==0,pending=i==1) for i,n in enumerate(['优化移动端项目列表','修改深色模式','增加新的登录页','整理视频素材','修改配色'])]
def rx(op,**kw):
 p.evaluate('s=>receive(s)',base64.b64encode(json.dumps([dict(op=op,**kw)],ensure_ascii=False).encode()).decode());assert not errors,errors

def last(op):
 m=p.evaluate('events.at(-1)');assert m['op']==op,(m,op);return m

def hit(a):p.locator('[data-a="'+a+'"]:visible').last.click()
def shot(k):p.screenshot(path=tmp/('real-'+k+'.png'))
def load():
 rx('status',version=9,computer='工作室电脑',ready=True,label='已共享 · 服务 12345');last('catalog');rx('catalog',projects=projects,models=models,roots=['D:/Projects','D:/Work']);rx('threads',scope='',more=False,rows=rows)
def check():
 r=p.evaluate("[...document.querySelectorAll('.rail,.body,.sheet,.drawer,.chat,.welcome,.phone')].map(e=>[e.className,e.scrollWidth-e.clientWidth])");assert all(x[1]<3 for x in r),r
try:
 with sync_playwright() as pw:
  b=pw.chromium.launch(channel='msedge',headless=True)
  for width,height in [(390,844),(320,700),(360,800)]:
   p=b.new_page(viewport=dict(width=width,height=height),is_mobile=True,has_touch=True,reduced_motion='reduce');p.set_default_timeout(1800);p.set_default_navigation_timeout(30000);p.on('pageerror',lambda e:errors.append(str(e)));p.add_init_script('window.events=[];window.Phone={trace(s){throw Error(s)},write(s){events.push(JSON.parse(s))},retry(){},login(){}}');p.goto((base/'mobile/android/index.html').resolve().as_uri());assert not errors,errors
   rx('network',s='node abcdef11');rx('network',s='auth https://login.tailscale.com/a/test');hit('login');hit('about');assert '1.0.0' in p.locator('.sheet').inner_text();hit('close');load();check();shot('home'+str(width));hit('drawer');shot('drawer'+str(width));check();hit('create');p.locator('#pname').fill('手机助手');p.locator('#base').select_option(index=1);hit('createNow');m=last('create');assert m['name']=='手机助手' and m['root']==1
   rx('created',project=dict(id='p5',name='手机助手',paths=['D:/Work/手机助手']));p.locator('.compose textarea').fill('写个本地预览');hit('access');hit('permission:read');hit('apply');hit('model');check();hit('power:6');shot('model'+str(width));hit('useModel:1');assert p.locator('.efforts button').count()==6;hit('useModel:0');hit('power:6');hit('apply');hit('send');m=last('new');assert (m['effort'],m['access'],m['project'],m['model'])==('persistent','read','p5','astra');rx('opened',row=dict(id='n',title='写个本地预览',project='p5'));rx('turn',tid='n',turn='xyz');rx('sent',tid='n');rx('user',tid='n',text='写个本地预览');rx('delta',tid='n',id='a',text='已开始');rx('delta',tid='n',id='a',text='，请稍候。');assert '已开始，请稍候。' in p.locator('.chat').inner_text();rx('usage',tid='n',used=35000,limit=100000);hit('context');assert '35%' in p.locator('.sheet').inner_text();hit('close');p.locator('.compose textarea').fill('还有');hit('send');last('steer');rx('sent',tid='n');hit('stop');hit('interrupt');last('interrupt');rx('turn',tid='n',turn='');hit('drawer');hit('list');p.locator('#search').fill('优化');hit('open:1');assert last('open')['tid']=='t0'
   def snap():rx('snapshot',tid='t0',turn='tr',older='before',messages=[dict(me=True,text='帮我验证手机端项目切换。'),dict(text='我会先检查项目列表，然后验证对话是否归到对应项目。'),dict(group='g',count=1)])
   snap();assert p.locator('.chat').inner_text().index('正在思考')<p.locator('.chat').inner_text().index('命令记录')
   rx('compaction',tid='t0',cid='cc',cturn='tr',compact='busy');rx('compaction',tid='t0',cid='cc',cturn='tr',compact='auto');rx('compaction',tid='t0',cturn='tr',compact='done');assert p.locator('.compact-note').inner_text()=='上下文已自动压缩';hit('context');assert '任务结束后可用' in p.locator('.sheet button:disabled').inner_text();shot('context'+str(width));hit('close');assert p.locator('.rail .permission').inner_text()=='只读';check();shot('chat'+str(width));hit('older');last('older');rx('older',tid='t0',older='',messages=[dict(text='历史内容')]);assert '命令记录' in p.locator('.disclose').inner_text() and '已运行' not in p.locator('.chat').inner_text();hit('group:3');last('commands')
   for state,label in [('inProgress','处理中'),('declined','已拒绝'),('failed','失败'),('completed','已完成')]:
    rx('commands',tid='t0',group='g',rows=[dict(id='a',cmd='Get-Date',s=state)]);assert label in p.locator('.chat .cmdlist').inner_text() and not p.locator('.sheet').count()
   rx('commands',tid='t0',group='g',rows=[dict(id='a',cmd='Get-Date',s='completed')]);hit('command:3:0');last('commandDetail');rx('commandDetail',tid='t0',group='g',id='a',body='<script>not a tag</script>');assert '<script>' in p.locator('.chat pre').inner_text() and not p.locator('.sheet').count();rx('commandDetail',tid='t0',group='g',id='a',body='Get-Date');shot('inline'+str(width));hit('command:3:0');assert not p.locator('.chat pre').count();hit('group:3');assert not p.locator('.cmdlist').count();rx('question',tid='t0',id='q',rows=[dict(title='选择配色',options=['浅色','深色'],descriptions=[],free=True)]);hit('choice:0:1');hit('reply');assert last('respond')['answers']==['深色'];rx('dismiss',tid='t0',id='q');rx('ask',tid='t0',id='ask1',command='Get-Date');hit('reject');assert not last('answer')['allow'];rx('resolved',tid='t0',id='ask1');rx('turn',tid='t0',turn='');rx('usage',tid='t0',used=35000,limit=100000);hit('context');shot('manual'+str(width));hit('compact');hit('doCompact');last('compact');rx('info',text='已请求');rx('network',s='lost');load();last('open');snap();hit('drawer');hit('dash');rx('route',direct=True,rx=10000);rx('route',direct=True,rx=11000);rx('speed',bps=15430);assert '15.1 KB/s' in p.locator('#speed').inner_text();shot('dash'+str(width));check();hit('settings');hit('about');check();assert 'GitHub Releases' in p.locator('.sheet').inner_text();hit('updates');assert '启动时检查更新' in p.locator('.sheet').inner_text();hit('close');hit('reading');hit('appearance:dark');hit('close');hit('home');p.locator('.compose textarea').fill('草稿');p.set_viewport_size(dict(width=width,height=330));check();shot('short'+str(width));assert not errors,errors;logging.info('PASS %s',width);p.close()
  b.close()
except Exception:logging.exception('browser %s',errors);raise
