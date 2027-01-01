"""RC checks exercise real APK assets with synthetic account and project data."""
import asyncio, tempfile, unittest, logging, zipfile, json, zlib, base64
from pathlib import Path
from playwright.sync_api import sync_playwright
from account_usage import limits
from workspaces import WorkspaceRemote
from transfers import Inbox, TransferJournal
logging.basicConfig(level=logging.INFO)

sample=dict(accountId='not-for-phone',rateLimits=dict(planType='plus',limitId='codex',credits=dict(hasCredits=True,balance='12.50'),
    primary=dict(usedPercent=28,windowDurationMins=300,resetsAt=1800000000),secondary=dict(usedPercent=91,windowDurationMins=10080,resetsAt=1800100000)),
    rateLimitsByLimitId={'codex':{},'extra':dict(limitName='其他模型',primary=dict(usedPercent=100))})

class RC(unittest.TestCase):
 def test_minimized_panel_keeps_connection_time(self):
  import queue, runpy, sys
  from unittest.mock import Mock, patch, AsyncMock
  import shared
  with patch.dict(sys.modules,webview=Mock()):
   Panel=runpy.run_path(str(Path(__file__).with_name('CodexLink.pyw')))['Panel']
  p=object.__new__(Panel);p.events=queue.Queue();p.updates=Mock(prefs={})
  with tempfile.TemporaryDirectory() as folder,patch.object(shared,'DATA',Path(folder)):
   rt=shared.Runtime(p.events);rt.pin.write_text(json.dumps({'id':'test'}),'utf8')
   rt.remote.serve=AsyncMock();rt.remote.phone=object()
   phone='cxl-phone-12345678';line=json.dumps([rt.proof,'test',phone]).encode()
   with patch.object(shared,'time',Mock(strftime=Mock(return_value='01-01 13:44'),monotonic=Mock(return_value=100.25))):
    asyncio.run(rt.pairing(Mock(readline=AsyncMock(return_value=line)),Mock()))
   p.tick();self.assertEqual((p.phone,p.since,p.last_seen),(phone,100.25,'01-01 13:44'))
   p.events.put(('phone',''));p.tick();self.assertFalse(p.phone)
   self.assertEqual(p.updates.prefs['lastSeen'],'01-01 13:44')

 def test_image_does_not_block_steer(self):
  async def run():
   r=WorkspaceRemote();r.up=object();r.pid=1;stream=asyncio.StreamReader();wire=object()
   started=asyncio.Event();confirmed=asyncio.Event();cancelled=asyncio.Event();events=[]
   def emit(op,**kw):
    events.append(op)
    if op=='sent':confirmed.set()
   async def rpc(method,**kw):
    if method=='thread/images/read':
     started.set()
     try:await asyncio.Event().wait()
     finally:cancelled.set()
    assert method=='turn/steer';return {}
   def feed(**msg):stream.feed_data(json.dumps(msg).encode()+b'\n')
   r.rpc=rpc;r.emit=emit;active=asyncio.create_task(r.serve(stream,wire))
   try:
    await asyncio.sleep(0);r.catalogued=True;r.row(dict(id='t',name='QA'));r.current='t';r.live='v'
    r.images['key']=({'turnId':'v'},'',None)
    feed(op='image',tid='t',key='key');await asyncio.wait_for(started.wait(),2)
    feed(op='steer',tid='t',turn='v',text='QA');await asyncio.wait_for(confirmed.wait(),2)
    self.assertFalse(cancelled.is_set());self.assertNotIn('image',events)
   finally:
    stream.feed_eof();await asyncio.wait_for(active,2)
   self.assertTrue(cancelled.is_set());self.assertIsNone(r.phone);self.assertFalse(r.image_cache)
  asyncio.run(run())

 def test_limits(self):
  x=limits(sample);self.assertNotIn('not-for-phone',str(x));self.assertEqual(x['balance'],'12.50');self.assertEqual(len(x['groups']),2)
  self.assertEqual(x['groups'][0]['windows'][1]['minutes'],10080)
  self.assertEqual(limits({'rateLimits':{'primary':{'usedPercent':None}}})['groups'],[])
  self.assertEqual(limits({'rateLimits':{'primary':{'usedPercent':0}}})['groups'][0]['windows'][0]['used'],0)

 def test_read_and_switch(self):
  async def run():
   r=WorkspaceRemote();r.up=object();r.catalogued=True;calls=[];events=[]
   async def rpc(method,**args):
    calls.append((method,args))
    if method=='account/read':return dict(account=dict(type='chatgpt',email='not-for-phone'),requiresOpenaiAuth=True)
    if method=='account/rateLimits/read':return sample
    if method=='thread/search':return dict(data=[dict(thread=dict(id='other',name='以前的对话'),snippet='老消息')],nextCursor='second')
    if method=='thread/list':return dict(data=[])
    raise AssertionError(method)
   r.rpc=rpc;r.emit=lambda op,**payload:events.append((op,payload))
   await r.handle({'op':'quota'});await r.handle({'op':'quota'});await r.quota_job
   self.assertEqual(calls,[('account/read',{'refreshToken':False}),('account/rateLimits/read',{'excludeResetCreditDetails':True})])
   self.assertEqual(events[-1][0],'quota');self.assertNotIn('not-for-phone',str(events))
   r.observe(r.up,False,dict(method='account/updated',params={'authMode':'chatgpt'}));self.assertIsNone(r.quota_cache);self.assertIn('accountChanged',[e[0] for e in events]);
   await r.handle({'op':'searchBody','q':'老消息','req':1,'native':True});await r.lookup_task
   self.assertIn('other',r.allowed);self.assertTrue(events[-1][1]['more']);self.assertFalse(calls[-1][1]['currentAccountOnly'])
   await r.handle({'op':'searchBody','q':'老消息','req':2,'native':True,'offset':1});await r.lookup_task
   self.assertEqual(calls[-1][1]['cursor'],'second')
   await r.management({'op':'archives'});self.assertTrue(calls[-1][1]['archived']);self.assertFalse(calls[-1][1]['currentAccountOnly'])
   async def unavailable(*a,**kw):raise RuntimeError('sensitive-error')
   r.rpc=unavailable;await r.handle({'op':'quota'});await r.quota_job;self.assertEqual(events[-1],('quota',{'unavailable':True}))
   r.reset_quota();await r.handle({'op':'quota'});r.clear();before=len(events);await asyncio.sleep(0);self.assertEqual(len(events),before)
  asyncio.run(run())

 def test_provider_modes(self):
  async def run():
   r=WorkspaceRemote();r.up=object();r.catalogued=True;events=[];calls=[]
   r.emit=lambda op,**payload:events.append((op,payload))
   async def rpc(method,**args):
    calls.append((method,args))
    if method=='account/read':
     if mode=='legacy':raise RuntimeError('method unsupported')
     return dict(account=account,requiresOpenaiAuth=auth,userId='not-for-phone')
    return sample
   r.rpc=rpc
   for mode,account,auth in [('external',None,False),('external',{'type':'chatgpt'},False),('apiKey',{'type':'apiKey'},True),('signedOut',None,True),('legacy',None,None)]:
    r.observe(r.up,False,dict(method='account/updated'));calls.clear()
    await r.handle({'op':'quota'});await r.quota_job
    if mode=='legacy':self.assertEqual(events[-1][1]['plan'],'plus');continue
    self.assertEqual(events[-1],('quota',dict(unavailable=True,reason=mode)))
    await r.handle({'op':'quota'});self.assertEqual(calls,[('account/read',dict(refreshToken=False))])
   self.assertNotIn('not-for-phone',str(events))
  asyncio.run(run())

 def test_subscription_windows(self):
  self.assertEqual([w['minutes'] for w in limits(sample)['groups'][0]['windows']],[300,10080])
  for plan in ('pro','prolite','promax'):
   raw=dict(sample,rateLimits=dict(sample['rateLimits'],planType=plan))
   raw['rateLimitsByLimitId']={'special':dict(limitName='模型专属',primary=dict(usedPercent=20,windowDurationMins=300))}
   result=limits(raw)
   self.assertEqual([w['minutes'] for w in result['groups'][0]['windows']],[10080])
   self.assertEqual(result['groups'][1]['windows'][0]['minutes'],300)
   raw['rateLimits'].pop('planType');self.assertEqual(limits(raw,plan)['groups'],result['groups'])
   self.assertEqual(limits({'rateLimits':{'planType':plan,'primary':sample['rateLimits']['primary']}})['groups'],[])

 def test_relay(self):
  from relay_balance import RelayBalance,Invalid,validate
  from unittest.mock import patch
  owner=['paired'];url='https://service.example/balance';key='test-only-not-a-real-credential'
  config=dict(mode='api',url=url,token=key,unit='USD',field='data.balance',divisor='100')
  for wrong in [dict(url='http://service.example/'),dict(url=url+'?k=1'),dict(url='https://abc@service.example/'),dict(token='X\nY'),dict(divisor='0'),dict(field='data..b')]:
   with self.assertRaises(Invalid):validate(dict(config,**wrong))
  with tempfile.TemporaryDirectory() as folder,patch('relay_balance.http.client.HTTPSConnection') as connection:
   path=Path(folder)/'balance.dpapi';source=RelayBalance(path,lambda:owner[0]);self.assertIsNone(source.read())
   self.assertEqual(source.save(dict(mode='manual',unit='CNY',value='0')), '0 CNY');self.assertTrue(source.read()['manual']);connection.assert_not_called()
   conn=connection.return_value;resp=conn.getresponse.return_value;resp.status=200;resp.read.return_value=b'{"data":{"balance":"1234.50"}}'
   self.assertEqual(source.save(config),'12.345 USD');self.assertNotIn('token',source.settings());self.assertTrue(source.settings()['hasToken'])
   self.assertNotIn(key.encode(),path.read_bytes());self.assertNotIn(url.encode(),path.read_bytes())
   self.assertEqual(conn.request.call_args.args,('GET','/balance'));self.assertEqual(conn.request.call_args.kwargs['headers']['Authorization'],'Bearer '+key)
   result=source.read();self.assertEqual(set(result),{'manual','relay','amount','unit','checked'});self.assertEqual(result['amount'],'12.345');self.assertEqual(connection.call_count,1)
   owner[0]='another';self.assertIsNone(source.read());self.assertEqual(source.settings(),{});owner[0]='paired'
   source=RelayBalance(path,lambda:owner[0]);self.assertEqual(source.read()['amount'],'12.345')
   for status,raw in [(302,b'{}'),(200,b'{"data":{"balance":true}}'),(200,b'{"data":{"balance":"NaN"}}'),(200,b'{}'),(200,b' '*65537),(200,b'{"success":false,"data":{"balance":3}}')]:
    resp.status=status;resp.read.return_value=raw
    with self.assertRaises(Invalid):source.save(dict(config,url='https://other.example/check',token=''))
    self.assertNotIn('Authorization',conn.request.call_args.kwargs['headers']);self.assertEqual(source.settings()['url'],url)
   source=RelayBalance(path,lambda:owner[0]);self.assertEqual(source.read(),dict(unavailable=True,reason='relayError'))
   source.clear();self.assertFalse(path.exists());self.assertIsNone(source.read())

 def test_switch_relay_to_subscription(self):
  from relay_balance import RelayBalance
  async def run(folder):
   r=WorkspaceRemote();r.up=object();r.catalogued=True;r.relay=RelayBalance(Path(folder)/'settings',lambda:'device')
   r.relay.save(dict(mode='manual',unit='积分',value='88.50'))
   events=[];r.emit=lambda op,**kw:events.append((op,kw));auth=False
   async def rpc(method,**kwargs):
    if method=='account/read':return dict(requiresOpenaiAuth=auth,account={'type':'chatgpt','planType':'pro'} if auth else None)
    self.assertTrue(auth);return dict(rateLimits=dict(sample['rateLimits'],planType='unknown'))
   r.rpc=rpc;await r.handle(dict(op='quota',url='ignored'));await r.quota_job
   self.assertEqual(events[-1][1]['amount'],'88.5');auth=True;r.observe(r.up,False,dict(method='account/updated'))
   await r.handle({'op':'quota'});await r.quota_job;payload=events[-1][1]
   self.assertNotIn('amount',payload);self.assertEqual(payload['plan'],'pro');self.assertEqual(len(payload['groups'][0]['windows']),1)
  with tempfile.TemporaryDirectory() as folder:asyncio.run(run(folder))

 def test_balance_dialog(self):
  with sync_playwright() as pw:
   b=pw.chromium.launch(channel='msedge',headless=True);p=b.new_page(viewport=dict(width=754,height=620));p.set_default_timeout(3500)
   errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.goto(Path('panel.html').resolve().as_uri())
   p.evaluate("""()=>{window.state={online:true,settings:[false,false,false,false],projects:[],phone:'TEST',duration:'00:04',pc:'测试电脑',state:'共享中',net:'已连接',action:'回到 Codex'};
   window.pywebview={api:{balance_settings:async()=>({}),balance_save:async obj=>{window.sent=obj;return {ok:true,text:'已保存'}}}};render(state)}""")
   self.assertEqual(p.locator('.wingrid .switch').count(),4)
   p.click('#receive summary');p.click('#updatePrefs summary')
   p.evaluate("render({...state,duration:'00:04:01'})")
   self.assertEqual(p.locator('details[open]').count(),2)
   p.locator('[data-a=balance]').click();p.select_option('#balanceMode','api');p.fill('#balanceUrl','https://service.example/balance');p.fill('#balanceToken','test-only')
   p.evaluate("render({...state,duration:'00:05'})");self.assertEqual(p.input_value('#balanceField'),'data.balance');self.assertEqual(p.input_value('#balanceToken'),'test-only')
   self.assertTrue(p.eval_on_selector('#balanceBox','e=>e.scrollWidth<=e.clientWidth+1'))
   p.click('#balanceSave');self.assertEqual(p.input_value('#balanceToken'),'');self.assertEqual(p.evaluate('sent.mode'),'api')
   p.select_option('#balanceMode','manual');p.fill('#balanceValue','60');p.click('#balanceSave');self.assertEqual(p.evaluate('sent'),dict(mode='manual',unit='USD',value='60'))
   p.select_option('#balanceMode','off');p.click('#balanceSave');p.click('#balanceClose');self.assertFalse(errors,errors);b.close()

 def test_restart(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d).resolve();box=Inbox(root);key='a'*20;scope=('t','p');journal=TransferJournal(root/'index',lambda:'a');m=dict(op='uploadBegin',name='测试.txt',size=6,key=key,resume=True)
   box.step(m);journal.begin(box,scope);box.step(dict(op='uploadPart',key=key,offset=0,data='YWJj'));box.resume_info()
   self.assertIsNone(journal.recover(m,('other','p'),root));self.assertIsNone(TransferJournal(root/'index',lambda:'b').recover(m,scope,root))
   clone=Inbox(root);res=clone.resume(journal.recover(m,scope,root));self.assertEqual(res['offset'],3)
   clone.step(dict(op='uploadPart',key=key,offset=3,data='ZGVm'));out=clone.step(dict(op='uploadEnd',key=key,crc=zlib.crc32(b'abcdef')))
   self.assertEqual(clone.files[out['token']].read_bytes(),b'abcdef');journal.forget(key)

 def test_stream_events(self):
  from remote import Remote
  async def check():
   r=Remote();r.up=object();r.phone=object();r.current='here';r.live='now';events=[]
   r.emit=lambda op,**data:events.append(dict(op=op,**data))
   def event(method,**p):
    params=dict(threadId='here',turnId='now');params.update(p)
    self.assertFalse(r.observe(r.up,False,dict(method=method,params=params)))
   err=dict(message='Reconnecting... 3/12: confidential',additionalDetails='private URL',codexErrorInfo=dict(responseStreamDisconnected={}))
   event('error',threadId='elsewhere',willRetry=True,error=err)
   event('error',turnId='old',willRetry=True,error=err)
   event('error',willRetry=True,error=dict(message='access denied',codexErrorInfo='unauthorized'))
   self.assertFalse(events);r.stream('here','id','before');event('error',willRetry=True,error=err)
   self.assertEqual(events[0]['op'],'delta');self.assertEqual(events[1],dict(op='streamStatus',state='retrying',tid='here',turn='now',attempt=3,total=12))
   last=dict(id='now',status='inProgress');self.assertEqual(r.stream_state('here',last)['retry']['attempt'],3)
   event('error',willRetry=True,error=dict(err,message='Reconnecting...'))
   self.assertEqual(events[-1],dict(op='streamStatus',state='retrying',tid='here',turn='now'))
   event('item/reasoning/textDelta',turnId='old',delta='unrelated');self.assertTrue(r.retry)
   event('item/reasoning/textDelta',delta='resumed');self.assertEqual(events[-1]['state'],'recovered');self.assertFalse(r.stream_state('here',last))
   self.assertFalse(r.stream_state('here',dict(id='now',status='failed',error=dict(message='quota'))))
   self.assertNotIn('confidential',str(events));self.assertNotIn('private URL',str(events))
  asyncio.run(check())

 def test_compaction_across_open(self):
  from remote import Remote
  async def run():
   r=Remote();r.up=object();events=[];r.emit=lambda op,**m:events.append(dict(op=op,**m))
   def event(method,tid='t',turn='a'):
    r.observe(r.up,False,dict(method=method,params=dict(threadId=tid,turnId=turn,item=dict(type='contextCompaction',id='cc'))))
   event('item/started');r.clear();r.phone=object();r.inline=True;r.allowed={'t','other'}
   items=[]
   async def rpc(method,**params):return dict(data=[dict(id='a',status='inProgress',items=items)])
   r.rpc=rpc
   async def opened(tid):
    await r.handle(dict(op='open',tid=tid,known=[]))
    return [x['compact'] for x in events[-1]['messages'] if 'compact' in x]
   self.assertEqual(await opened('other'),[]);self.assertEqual(await opened('t'),['busy'])
   items.append(dict(type='contextCompaction',id='cc'));self.assertEqual(await opened('t'),['busy'])
   items.clear();event('item/completed',turn='old');self.assertEqual(await opened('t'),['busy'])
   event('item/completed');self.assertEqual(await opened('t'),[])
   event('item/started');r.disconnect_desktop(r.up);self.assertFalse(r.live_compactions)
  asyncio.run(run())

 def test_steer_and_restore(self):
  with tempfile.TemporaryDirectory() as d,sync_playwright() as pw:
   with zipfile.ZipFile('mobile/CodexLink.apk') as z:
    for name in ('index.html','markdown-it.min.js'):(Path(d)/name).write_bytes(z.read('assets/'+name))
   b=pw.chromium.launch(channel='msedge',headless=True)
   p=b.new_page(viewport=dict(width=390,height=460),is_mobile=True,has_touch=True);p.set_default_timeout(4000)
   p.add_init_script("""window.out=[];window.peer='a';window.Phone={target:()=>peer,write:s=>out.push(JSON.parse(s)),loadLocal:k=>localStorage.getItem(k),saveLocal:(k,v)=>localStorage.setItem(k,v),incomingCount:()=>-1,appLocked:()=>false}""")
   p.goto((Path(d)/'index.html').as_uri());ev=p.evaluate
   def rx(op,**kw):ev('m=>handle(m)',dict(op=op,**kw))
   def load():
    rx('status',version=9,ready=True,label='测试',computer='QA',instantAccess=True,cacheScope='scope')
    rx('catalog',projects=[dict(id='p',name='QA')],models=[],roots=[])
    rx('threads',scope='',more=False,rows=[dict(id='t',title='QA',project='p',active=True)])
   history=[dict(me=i%2==0,text='阅读位置 '+str(i)) for i in range(90)]
   load();ev('screenOptions.reopen=true;configure();openThread(rows[0])')
   rx('snapshot',tid='t',turn='v',messages=history)
   p.locator('.compose textarea').fill('重要草稿');pos=ev("$('.chat').scrollTop=200;saveState();reading.get('t')")
   p.reload();load();self.assertEqual(ev('out.at(-1).tid'),'t')
   rx('snapshot',tid='t',turn='v',messages=history[60:],older='older')
   p.wait_for_timeout(480);self.assertEqual(ev("JSON.parse(localStorage['pc-a']).reading[0][1]"),pos)
   self.assertEqual(ev('out.at(-1).op'),'older');rx('older',tid='t',messages=history[:60],older='')
   self.assertAlmostEqual(ev("$('.chat').scrollHeight-$('.chat').scrollTop"),pos,delta=2)
   ev("peer='b'");load();self.assertTrue(ev('!reading.size&&!drafts.size&&!tid'))
   ev("peer='a'");load();rx('snapshot',tid='t',turn='v',messages=history)
   self.assertEqual(p.input_value('.compose textarea'),'重要草稿')
   self.assertAlmostEqual(ev("$('.chat').scrollHeight-$('.chat').scrollTop"),pos,delta=2)
   rx('command',tid='t',row=dict(id='cmd',cmd='echo qa'),group='g')
   ev("window.firstRow=$('.chat').firstElementChild;window.ed=$('.compose textarea');$('.action').click();$('.action').click()")
   self.assertTrue(ev("ed.readOnly && $('.action').disabled && firstRow.isConnected && out.filter(x=>x.op==='steer').length===1"))
   rx('sent',tid='t');rx('user',tid='t',text='重要草稿')
   rx('changes',tid='t',rows=[dict(path='dir/qa.txt')]);rx('command',tid='t',row=dict(id='cmd',cmd='echo qa',s='completed'),group='g')
   rx('viewed',tid='t',vt='v',viewed=['img1']);rx('viewed',tid='t',vt='v',viewed=['img2'])
   rx('image',tid='t',key='img1',src='',reason='missing');rx('image',tid='t',key='img2',src='',reason='restricted')
   self.assertEqual(p.locator('.viewed .photo').all_text_contents(),['原图已失效','不在共享范围'])
   rx('delta',tid='t',text='继续',id='next')
   self.assertTrue(ev("!$('.toast') && firstRow.isConnected && ed.isConnected && !ed.readOnly && !ed.value && $('.chat').lastElementChild.matches('.working')"))
   self.assertEqual(p.locator('.bubble').last.inner_text(),'重要草稿')
   rx('turn',tid='t',turn='');p.locator('.compose textarea').fill('申请只读');ev("window.firstRow=$('.chat').firstElementChild;window.ed=$('.compose textarea');$('.action').click();$('.action').click()")
   self.assertTrue(ev("firstRow.isConnected && ed.readOnly && out.filter(x=>x.op==='start').length===1"))
   rx('sent',tid='t',requested='read',reported='default',turnId='v2');rx('turn',tid='t',turn='v2')
   self.assertTrue(ev("firstRow.isConnected && ed.isConnected && !ed.readOnly && !ed.value"));ev('draw(true)')
   self.assertIn('权限不一致：申请只读，电脑回报默认权限',p.inner_text('.toast'))
   ev("show('access')");self.assertFalse(p.locator('.toast').count());b.close()

 def test_chat_resize(self):
  with tempfile.TemporaryDirectory() as d,sync_playwright() as pw:
   with zipfile.ZipFile('mobile/CodexLink.apk') as z:
    for f in ('index.html','markdown-it.min.js'):(Path(d)/f).write_bytes(z.read('assets/'+f))
   b=pw.chromium.launch(channel='msedge',headless=True)
   for size in [320,390,430]:
    p=b.new_page(viewport=dict(width=size,height=880),is_mobile=True,has_touch=True);errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.set_default_timeout(4000)
    p.add_init_script("""window.sent=[];window.Phone={target:()=>"qa",write:s=>sent.push(JSON.parse(s)),loadLocal:k=>localStorage.getItem(k),saveLocal:(k,v)=>localStorage.setItem(k,v),appLocked:()=>false,toggleLock:()=>{},incomingCount:()=>-1}""")
    p.goto((Path(d)/'index.html').as_uri())
    def hit(a):p.locator('[data-a="'+a+'"]:visible').last.click()
    def rx(op,**kw):p.evaluate('m=>handle(m)',dict(op=op,**kw))
    rx('status',ready=True,version=9,computer='演示电脑',label='共享中',accountUsage=True,nativeSearch=True,extras=True,manageThreads=True,cacheScope='a')
    rx('catalog',projects=[dict(id='p',name='示例项目',paths=[])],models=[],roots=[]);rx('threads',scope='',rows=[dict(id='t',title='示例对话',project='p',active=True)],more=False)
    p.evaluate("tid='t';view='chat';loading=true")
    history=[dict(me=True,text='消息 '+str(i)) for i in range(40)]
    rx('snapshot',tid='t',turn='a',messages=history,older='',rev=2)
    busy=dict(compact='busy',cid='c',cturn='a')
    rx('snapshot',tid='t',turn='a',messages=history+[busy,dict(group='g',count=1)],older='',rev=2)
    rx('compaction',tid='t',**busy);rx('compaction',tid='t',cturn='old',compact='done',cid='c')
    self.assertIn('正在压缩上下文',p.locator('.chat>.compact-note.busy:last-child').inner_text())
    self.assertEqual(p.locator('.working').count(),0);self.assertEqual(p.locator('.compact-note.busy').count(),1)
    rx('compaction',tid='t',cturn='a',compact='auto',cid='c');self.assertEqual(p.locator('.compact-note.busy').count(),0)
    self.assertIn('上下文已自动压缩',p.inner_text('.chat'))
    edit=p.locator('.compose textarea');edit.focus()
    def geometry(height):
     p.set_viewport_size(dict(width=size,height=height))
     p.evaluate('()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done())))')
     return p.evaluate("""()=>{const c=$('.chat'),e=$('.editor'),s=c.lastElementChild;
      return [c.scrollHeight-c.clientHeight-c.scrollTop,c.scrollTop,document.activeElement===$('.compose textarea'),s.getBoundingClientRect().bottom<=e.getBoundingClientRect().top+1]}""")
    def tail(height):
     gap,_,focus,visible=geometry(height);logging.info('width=%s height=%s gap=%s focus=%s visible=%s',size,height,gap,focus,visible)
     self.assertLessEqual(abs(gap),1);self.assertTrue(focus and visible)
    tail(880);tail(540);tail(454);edit.fill('中文草稿\n第二行\n第三行\n第四行');tail(470)
    for key,val in [('tid','other'),('turn','old')]:
     rx('streamStatus',**{**dict(tid='t',turn='a',state='retrying'),key:val});self.assertEqual(p.locator('.stream-note').count(),0)
    for n in [1,2]:
     rx('streamStatus',tid='t',turn='a',state='retrying',attempt=n,total=7)
     self.assertIn(str(n)+'/7',p.locator('.chat>.stream-note:last-child').inner_text());tail(460)
    self.assertEqual(p.locator('.stream-note').count(),1);self.assertEqual(p.locator('.working').count(),0)
    rx('streamStatus',tid='t',turn='a',state='recovered');rx('delta',tid='t',id='r',text='恢复输出')
    self.assertIn('已恢复',p.locator('.stream-note').inner_text());tail(480)
    p.evaluate("$('.chat').scrollTop=120");self.assertEqual(geometry(400)[1],120)
    edit.fill('保留草稿');rx('delta',tid='t',id='r',text='继续输出');self.assertEqual(geometry(880)[1],120)
    self.assertEqual(geometry(460)[1],120);self.assertEqual(edit.input_value(),'保留草稿')
    p.evaluate("$('.downJump').click()");tail(460)
    rx('streamStatus',tid='t',turn='a',state='retrying');rx('turn',tid='t',turn='',failed=True,streamFailed=True)
    rx('snapshot',tid='t',turn='',tail='a',messages=history,rev=2,streamFailed=True)
    self.assertIn('连接失败',p.locator('.stream-note').inner_text());tail(460)
    rx('turn',tid='t',turn='b');self.assertEqual(p.locator('.stream-note').count(),0);tail(880)
    import io
    from PIL import Image
    ev=p.evaluate;images={}
    for id,color in [('qa1','red'),('qa2','blue'),('qa3','green')]:
     buf=io.BytesIO();Image.new('RGB',(620,310),color).save(buf,format='JPEG');images[id]='data:image/jpeg;base64,'+base64.b64encode(buf.getvalue()).decode()
    ev('m=>{for(const [k,v] of Object.entries(m))photos.set(k,v)}',images);rx('snapshot',tid='t',turn='',messages=[dict(me=True,text='图片手势',images=list(images))]);hit('photo:qa1')
    ev("""window.g=(name,xs)=>{let img=document.querySelector('.bigphoto'),pts=xs.map((x,i)=>new Touch({identifier:i,target:img,clientX:x,clientY:100}));img.dispatchEvent(new TouchEvent(name,{bubbles:true,cancelable:true,touches:name==='touchend'?[]:pts,changedTouches:pts}))};window.swipeImg=(x,y)=>{g('touchstart',[x]);g('touchend',[y])}""")
    for x,y,key in [(240,80,'qa2'),(240,80,'qa3'),(240,80,'qa3'),(80,240,'qa2')]:
     ev(f'swipeImg({x},{y})');assert ev('photoKey')==key,(key,ev('photoKey'))
    ev("()=>$('.bigphoto').decode()");fit=ev("$('.bigphoto').getBoundingClientRect().width");ev("g('touchstart',[120,170]);g('touchmove',[80,180]);g('touchend',[80])");assert abs(ev("$('.bigphoto').getBoundingClientRect().width")-2*fit)<1;ev('swipeImg(240,80)');assert ev('photoKey')=='qa2'
    ev("g('touchstart',[60,260]);g('touchmove',[100,200]);g('touchend',[100]);swipeImg(240,80)");logging.info('width=%d after pinch back to 100%% then swipe expected qa3, observed %s',size,ev('photoKey'))
    assert ev("photoKey==='qa3'");ev("()=>$('.bigphoto').decode()")
    ev("execute('zoom');swipeImg(80,240)");assert ev("photoKey==='qa3'");ev("execute('zoom');swipeImg(80,240)");assert ev("photoKey==='qa2'")
    ev("()=>$('.bigphoto').decode()");ev("g('touchstart',[100,150]);g('touchmove',[30,280]);g('touchend',[30]);execute('zoom');swipeImg(80,240)");assert ev("photoKey==='qa1'")
    self.assertFalse(errors,errors);p.close()
   b.close()

 def test_apk(self):
  with tempfile.TemporaryDirectory() as d,sync_playwright() as pw:
   with zipfile.ZipFile('mobile/CodexLink.apk') as z:
    for f in ('index.html','markdown-it.min.js'):(Path(d)/f).write_bytes(z.read('assets/'+f))
   b=pw.chromium.launch(channel='msedge',headless=True)
   for size in [320,390,430]:
    p=b.new_page(viewport=dict(width=size,height=880),is_mobile=True,has_touch=True);errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.set_default_timeout(4000)
    p.add_init_script("""window.sent=[];window.Phone={target:()=>"qa",write:s=>sent.push(JSON.parse(s)),loadLocal:k=>localStorage.getItem(k),saveLocal:(k,v)=>localStorage.setItem(k,v),appLocked:()=>false,toggleLock:()=>{},incomingCount:()=>-1}""")
    p.goto((Path(d)/'index.html').as_uri())
    def hit(a):p.locator('[data-a="'+a+'"]:visible').last.click()
    def rx(op,**kw):p.evaluate('m=>handle(m)',dict(op=op,**kw))
    rx('status',ready=True,version=9,computer='演示电脑',label='共享中',accountUsage=True,nativeSearch=True,extras=True,manageThreads=True,cacheScope='a')
    rx('catalog',projects=[dict(id='p',name='示例项目',paths=[])],models=[],roots=[]);rx('threads',scope='',rows=[dict(id='t',title='示例对话',project='p',active=True)],more=False)
    hit('dash');self.assertTrue(p.evaluate("sent.some(m=>m.op==='quota')"));self.assertEqual(p.locator('.dashscroll>.dc').nth(1).get_attribute('id'),'quota')
    rx('quota',**limits(sample));text=p.locator('#quota').inner_text();self.assertIn('剩余 72%',text);self.assertIn('剩余 9%',text);self.assertIn('每周',text);self.assertIn('剩余 0%',text)
    self.assertTrue(p.evaluate("document.querySelector('#quota').scrollWidth<=document.querySelector('#quota').clientWidth+1"))
    if size==390:p.screenshot(path='acceptance/rc-quota-demo.png')
    card=p.locator('#quota');self.assertIn('5 小时',text);self.assertIn('Plus',text)
    rx('accountChanged');p.evaluate('clearTimeout(accountTimer)');rx('quota',**dict(limits(sample),plan='pro'))
    self.assertNotIn('5 小时',card.inner_text());self.assertIn('每周',card.inner_text());self.assertIn('Pro',card.inner_text())
    if size==390:card.screenshot(path='acceptance/pro-card.png')
    for manual in [True,False]:
     rx('quota',relay=True,amount='18.32',unit='USD',manual=manual,checked=1800000000)
     self.assertIn('18.32 USD',card.inner_text());self.assertIn('非实时' if manual else '自定义接口',card.inner_text());self.assertNotIn('每周',card.inner_text())
     if not manual and size==390:card.screenshot(path='acceptance/relay-card.png')
    rx('quotaReset');self.assertNotIn('18.32',card.inner_text());rx('quota',unavailable=True,reason='relayError');self.assertIn('查询失败',card.inner_text())
    for mode,tip in [('external','中转站余额'),('apiKey','API 密钥'),('signedOut','未登录'),('','稍后刷新')]:
     hit('refreshQuota');rx('quota',unavailable=True,reason=mode);card=p.locator('#quota')
     self.assertIn(tip,card.inner_text());self.assertNotIn('剩余',card.inner_text());self.assertEqual(card.locator('[role=meter]').count(),0)
     self.assertTrue(card.evaluate('el=>el.scrollWidth<=el.clientWidth+1'))
    rx('accountChanged');self.assertNotIn('72%',p.locator('#quota').inner_text());p.evaluate('clearTimeout(accountTimer)')
    hit('list');hit('bodySearch');p.locator('#bodyText').fill('旧消息');hit('lookup');req=p.evaluate("sent.filter(x=>x.op==='searchBody').at(-1)");self.assertTrue(req['native'])
    rx('searchRows',native=True,req=req['req'],hits=[dict(id='y',row=dict(id='y',title='别的账号',project='p'),snippet='旧消息')],checked=1,done=True,more=False)
    hit('hitBody:0');rx('snapshot',tid='y',messages=[dict(me=True,text='旧消息记录')],older='',turn='');p.wait_for_selector('.foundMsg')
    p.evaluate("show('moremenu')");hit('threadTools');hit('pinThread');self.assertTrue(p.evaluate("pinned.has('y')"));p.evaluate("screenOptions.offline=true;configure();saveState()")
    rx('network',s='lost');hit('offlineRead');hit('readCopy:0');self.assertIn('旧消息记录',p.locator('.readCopy').inner_text());p.reload();hit('offlineRead');hit('readCopy:0');self.assertIn('旧消息记录',p.locator('.readCopy').inner_text())
    self.assertFalse(errors,errors);p.close()
   b.close()

if __name__=='__main__':unittest.main(verbosity=2)
