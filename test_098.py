"""Offline fixtures. No real pairing, persistent preferences or project data."""
import asyncio,base64,json,logging,os,queue,subprocess,sys,tempfile
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
import shared
from shared import Runtime
logging.basicConfig(level=logging.INFO)

class Phone:
 def is_closing(self):return False
 def close(self):pass

def reboot(path,expected):
 env=dict(os.environ,LOCALAPPDATA=str(path.parent))
 subprocess.run([sys.executable,'-X','utf8','-B','-c',f"import queue,shared;rt=shared.Runtime(queue.Queue());assert rt.pin.parent==shared.Path({str(path)!r});rt.phone_id='device-A';assert rt.trusted_now()=={expected!r};rt.phone_id='device-B';assert not rt.trusted_now()"],env=env,check=True,timeout=12)

async def check(root):
 state=root/'CodexLinkTest';state.mkdir();shared.DATA=state
 a=Runtime(queue.Queue());pair=dict(id='device-A',name='cxl-phone-11111111');a.save_pair(pair)
 a.phone_id='device-A';a.remote.phone=Phone();assert not a.trusted_now();reboot(state,False)
 a.authorize('device-A');assert a.trusted_now();a.phone_id=None;assert not a.trusted_now() and a.mobile_trust=='device-A';reboot(state,True)
 b=Runtime(queue.Queue());connected=[]
 async def serve(reader,writer):connected.append((b.phone_id,b.remote.mobile_enabled()))
 b.remote.serve=serve
 for device in ('device-A','device-B','device-A'):
  rd=asyncio.StreamReader();rd.feed_data(json.dumps([b.proof,device,pair['name']]).encode()+b'\n');rd.feed_eof()
  await b.pairing(rd,Phone());assert b.phone_id is None
 assert connected==[('device-A',True)]*2
 logging.info('PASS verified reconnect from same identity twice; mismatched network id rejected')
 b.phone_id='device-A';assert b.trusted_now();b.remote.phone=Phone()
 try:b.authorize('device-B');raise AssertionError()
 except ValueError:pass
 assert b.trusted_now();b.phone_id=None;b.authorize();reboot(state,False)
 b.phone_id='device-A';b.authorize('device-A')
 with patch.object(Path,'replace',side_effect=OSError('disk')):
  try:b.authorize();raise AssertionError()
  except OSError:pass
 assert not b.trusted_now() and not list(state.glob('*.tmp'));b.authorize();b.authorize('device-A');b.unpair();assert not b.pin.exists();reboot(state,False)
 b=Runtime(queue.Queue());b.save_pair(pair);b.phone_id='device-A';assert not b.trusted_now();b.remote.phone=Phone();b.authorize('device-A')
 logging.info('PASS pairing != trust, fresh processes, offline revoke, failed-write handling, different device, forget and re-pair')
 r=b.remote;r.up=object();r.catalogued=True;r.inline=True;r.current='t';work=root/'project';work.mkdir();r.projects['p']=dict(id='p',name='Project',paths=[str(work)])
 r.row(dict(id='t',projectId='p',name='qa',cwd=str(work)));events=[];starts=[];r.emit=lambda op,**fields:events.append(dict(op=op,**fields))
 full=dict(type='dangerFullAccess');read=dict(type='readOnly');race='';reported=full
 async def rpc(method,**kw):
  nonlocal reported
  if method=='thread/resume':
   if race=='revoke':b.authorize()
   if race=='downgrade':r.report_policy('t',read)
   return dict(thread=dict(id='t',status=dict(type='idle')),sandbox=reported)
  if method=='thread/settings/update':reported=kw['sandboxPolicy'];r.report_policy('t',reported);return {}
  assert method=='turn/start' and 'sandboxPolicy' not in kw and 'approvalPolicy' not in kw;starts.append(kw);return dict(turn=dict(id='n'))
 r.rpc=rpc;task=dict(op='start',tid='t',project='p',access='full',inherit=True,text='test')
 await r.handle(task);assert events[-1]['notSent'] and not starts
 r.report_policy('t',read);reported=read
 req=dict(op='requestAccess',tid='t',project='p',mobile=True,applyNow=True,persistent=True)
 await r.handle(req);assert events[-1]['op']=='verifyMobile';await r.handle(dict(req,op='mobileConfirm',nonce=events[-1]['nonce']));assert events[-1]['persistent'] and r.permit is None
 creation=dict(op='requestAccess',project='p',mobile=True,persistent=True)
 await r.handle(creation);await r.handle(dict(creation,op='mobileConfirm',nonce=events[-1]['nonce']))
 assert events[-1]['creation'] and r.consume_ticket(dict(creation,ticket=events[-1]['ticket']),r.permit)
 assert not r.consume_ticket(dict(task,ticket=events[-1]['ticket']),r.permit);r.clear_permit()
 for i in range(2):await r.handle(task);assert events[-1]['reported']=='full'
 for mod in [dict(project='other'),dict(tid='else'),dict(op='new',tid='')]:await r.handle(dict(task,**mod));assert events[-1]['op']=='error'
 for race in ['downgrade','revoke']:
  r.report_policy('t',full);await r.handle(task);assert events[-1]['notSent'] and len(starts)==2
  if race=='downgrade':assert r.observed_policy['t']=='read'
 race='';await r.handle(task);assert events[-1]['notSent'] and len(starts)==2
 logging.info('PASS one mobile elevation; no ticket; unknown, new, wrong scope, revoke and downgrade during resume do not start')
 path=work/'优化清单.md';content='# 标题\n- [x] test\n<script>evil()</script>'.encode();path.write_bytes(content)
 link='\u200b/'+path.as_posix();query=dict(op='document',req=1,tid='t',project='p',link=link)
 await r.handle(query);assert events[-1]['error']
 r.history([dict(id='a',items=[dict(id='m',type='agentMessage',text=f'[文档]({link})')])]);await r.handle(query)
 assert base64.b64decode(events[-1]['data'])==content,events[-1]
 outside=root/'private.md';outside.write_bytes(b'outside');hard=work/'hard.md';os.link(outside,hard);big=work/'big.txt';big.write_bytes(b'0'*262145)
 for item in [outside,hard,work/'secret.md',work/'gone.txt',work/'.config'/'a.txt',work/'file.html',work/'dir'/'..'/'优化清单.md']:
  target='/'+item.as_posix();r.index_documents('t',f'[file]({target})');await r.handle(dict(query,link=target));assert events[-1].get('error'),item
 await r.handle(dict(query,tid='other'));assert events[-1].get('error')
 logging.info('PASS on-demand UTF8, byte preservation, local scope, reference, hard-link, size, format checks')

def ui():
 with sync_playwright() as pw:
  browser=pw.chromium.launch(channel='msedge',headless=True);p=browser.new_page(viewport=dict(width=360,height=780),is_mobile=True,has_touch=True);p.set_default_timeout(3000);p.set_default_navigation_timeout(30000);errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
  p.add_init_script("""window.out=[];window.native=[];window.settings={};window.states={};window.Phone={write:s=>out.push(JSON.parse(s)),notificationState:k=>states[k]||'ok',notificationSettings:k=>native.push(k),guideSeen:()=>settings.seen=true,notificationGuided:()=>!!settings.seen,toggle:(k,v)=>{settings[k]=v;linkSetting(k,v)},option:k=>!!settings[k]&&!['blocked','channel'].includes(states[k]),exportFile:(...args)=>native.push(args)}""")
  p.goto(Path('mobile/android/index.html').resolve().as_uri())
  def rx(op,**kw):p.evaluate('data=>handle(data)',dict(op=op,**kw))
  def click(action):p.locator('[data-a="'+action+'"]:visible').last.click()
  rx('status',version=9,ready=True,label='qa',computer='pc',projectFiles=True,inbox=True,instantAccess=True,livePolicy=True,persistentAccess=True,mobileAccess=True,documentLinks=True,cacheScope='pc');rx('catalog',projects=[dict(id='p',name='Project'),dict(id='q',name='Other')],models=[],roots=[]);rx('threads',rows=[dict(id=t,project='p' if t!='other' else 'q',title=t) for t in ['A','other','B']],scope='',more=False)
  cdp=p.context.new_cdp_session(p);box=p.locator('.resume').bounding_box();x=box['x']+box['width']*.76;y=box['y']+35
  for kind,dx in [('Start',0),('Move',-40),('Move',-125),('End',0)]:cdp.send('Input.dispatchTouchEvent',dict(type='touch'+kind,touchPoints=[] if kind=='End' else [dict(x=x+dx,y=y)]))
  p.wait_for_function("()=>!swipe && Date.now()>=ignoreClick");assert p.inner_text('.resume b')=='other' and p.evaluate('!tid'),errors
  p.evaluate("document.addEventListener('click',e=>{if(e.target.closest('.stack'))e.stopImmediatePropagation()},{capture:true})")
  p.evaluate("upsert({id:'head',project:'p',title:'head'},true);draw(true)");p.locator('.resume').tap();p.locator('.chat').wait_for();assert p.evaluate('out.at(-1).op')=='open' ;assert p.evaluate('out.at(-1).tid')=='other',errors
  assert p.evaluate("out.filter(x=>x.op==='open').length") == 1
  link='\u200b/D:/qa/优化清单.md';msgs=[dict(text='第一行 **示例**') for _ in range(36)]+[dict(text=f'[优化清单]({link})\n`[code]({link})`')]
  def snap():rx('snapshot',tid='other',turn='',messages=msgs)
  snap();rx('policy',tid='other',reported='full');assert p.evaluate('inherited()&&!grantStatus()');assert not p.locator('.dock,.tabs2').count() and p.locator('.editor .rail').is_visible()
  p.fill('textarea','草稿内容');assert p.locator('.docLink').count()==1 and p.inner_text('.docLink')=='优化清单.md';p.locator('.docLink').click();msg=p.evaluate('out.at(-1)');assert msg['link']==link
  data=base64.b64encode('# 标题\n- [x] 完成\n<script>bad()</script>'.encode()).decode();rx('document',tid='other',req=msg['req'],name='优化清单.md',data=data)
  assert '☑' in p.inner_text('article') and p.locator('article script').count()==0
  for action in ['saveDoc','shareDoc']:click('docMore');click(action);assert p.evaluate('native.at(-1)')==['优化清单.md',data,action=='shareDoc']
  click('close');assert p.input_value('textarea')=='草稿内容';p.evaluate("$('.chat').scrollTop=280");click('drawer');click('settings');assert p.locator('.dock button').count()==4;p.evaluate("states.replyAlerts='blocked'");click('notices');click('toggle:replyAlerts');assert '悬浮通知' in p.inner_text('.sheet');click('notifySettings');assert p.evaluate('native.at(-1)')==''
  p.evaluate("states.replyAlerts='ok';states.approvalAlerts='channel';linkSetting('',false)");assert '分类已关闭' in p.inner_text('.sheet');click('close');click('list');snap();assert p.input_value('textarea')=='草稿内容' and abs(p.evaluate("$('.chat').scrollTop")-280)<3
  logging.info('PASS touch swipe, stable selection, preview, two native export calls, navigation, reading position and notification guide')
  def choose(kind,count):
   click('plus')
   with p.expect_file_chooser() as chooser:click('upload'+(':'+kind if kind else ''))
   assert chooser.value.is_multiple();mime,ext={'image':('image/png','.png'),'video':('video/mp4','.mp4'),'':('text/plain','.txt')}[kind];chooser.value.set_files([dict(name=f'f{i}'+ext,mimeType=mime,buffer=b'hello') for i in range(count)])
  def complete():
   k=p.evaluate('upload.key');rx('upload',key=k,offset=0);p.wait_for_timeout(90);assert p.evaluate('out.at(-1).op')=='uploadPart' ;rx('upload',key=k,offset=5);assert p.evaluate('out.at(-1).op')=='uploadEnd';rx('upload',key=k,token=k,projectFile=True)
  choose('image',2);choose('video',3);assert '本次未添加' in p.inner_text('.toast') and p.locator('.attach').count()==2;choose('video',2);assert p.locator('.attach').count()==4
  rx('upload',key=p.evaluate('upload.key'),error=True);click('retryFile:0');complete();complete();complete();complete();assert p.evaluate('files.get(scope()).every(x=>x.token)');click('remove:0');click('remove:0');choose('',2);complete();complete();assert p.evaluate('files.get(scope()).length')==4
  rx('policy',tid='other',reported='full');click('send');assert p.evaluate('out.at(-1).inherit&&out.at(-1).files.length===4');assert not errors,errors
  logging.info('PASS multiple images, videos and documents, cap feedback, retry, removal, mixed send');browser.close()
if __name__=='__main__':
 try:
  with tempfile.TemporaryDirectory(prefix='link098-') as d:asyncio.run(check(Path(d).resolve()))
  ui()
 except Exception:logging.exception('098 validation');raise
