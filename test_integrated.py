from playwright.async_api import async_playwright
from zipfile import ZipFile
from test_flow import backend, checked
import base64
import os,sys,json,time,asyncio,logging,secrets,uuid,subprocess,collections,contextlib
from aiohttp import web
from shared import serve,connect,Session,original,spawn,end_child,child_env
import socket,hashlib,queue,tempfile
from pathlib import Path
from workspaces import WorkspaceRemote
async def check(home,page):
 os.environ['CODEX_RELAY_TEST_KEY']='local-only-'+secrets.token_hex(10)
 fixture=await backend(home,slow_at=(4,8))
 env=child_env();env['CODEX_HOME']=env['CODEX_SQLITE_HOME']=str(home)
 for k in list(env):
  if any(x in k.upper() for x in ['OPENAI','TOKEN','SECRET','PROXY','API_KEY']):env.pop(k)
 proc=await asyncio.create_subprocess_exec(str(original()[1]),'app-server','--listen','stdio://',env=env,stdin=-1,stdout=-1,stderr=-3,limit=32<<20,cwd=home,creationflags=subprocess.CREATE_NO_WINDOW)
 events=[];failures=[];queue09=asyncio.Queue()
 class Pipe:
  async def send(self,msg):proc.stdin.write((msg+'\n').encode());await proc.stdin.drain()
 class Sink:
  class transport:
   def get_write_buffer_size():return 0
  def is_closing(self):return False
  def write(self,b):
   m=json.loads(b);events.append(m);queue09.put_nowait(m)
   if m['op']!='delta':logging.info('phone: %s %s',m['op'],m.get('text','')[:40])
 r=WorkspaceRemote(roots=[home/'projects']);r.inbox_root=home/'inbox';r.phone=Sink();w=Pipe();r.connect_desktop(w,proc.pid)
 async def reader():
  while raw:=await proc.stdout.readline():
   m=json.loads(raw)
   if 'error' in m:logging.warning('test error %s',str(m['error'])[:300]);failures.append(m['error'])
   for t in (m.get('result') or {}).get('data',[]):
    if not isinstance(t,dict):continue
    for item in t.get('items',[]):
     if item.get('type')=='userMessage':logging.info('history input %s',[(x['type'],list(x)) for x in item['content']])
   r.observe(w,False,m)
 async def finish():
  for _ in range(260):
   if task.done():await task
   if any(x['op']=='snapshot' and not x['turn'] for x in events):break
   await asyncio.sleep(.05)
  assert checked and all(checked) and any(m['op']=='delta' for m in events)
  assert any(m['op']=='snapshot' and any('第一步' in x.get('text','') or 'ref' in x for x in m['messages']) for m in events),[m['op'] for m in events]
 task=asyncio.create_task(reader())
 try:
  await r.rpc('initialize',clientInfo=dict(name='link_fixture',version='0.9'),capabilities=dict(experimentalApi=True));await w.send('{"method":"initialized"}')
  assert (await r.rpc('config/read'))['config']['model_provider']=='localprobe'
  assert await r.quota_snapshot()=={'unavailable':True,'reason':'external'}
  logging.info('PASS custom Responses provider classified without subscription lookup')
  async def pump():
   while True:
    item=await queue09.get();frame=base64.b64encode(json.dumps([item]).encode()).decode();await page.evaluate('s=>receive(s)',frame)
  async def dispatch():
   while True:
    data=await page.evaluate('outbox.splice(0)')
    for msg in data:await r.handle(msg)
    await asyncio.sleep(.03)
  async def click(action):await page.locator('[data-a="'+action+'"]:visible').last.click()
  js_errors=[];page.on('pageerror',lambda e:js_errors.append(str(e)))
  apk=Path(__file__).parent/'mobile/CodexLink.apk'
  with ZipFile(apk) as z:html=z.read('assets/index.html');(home/'markdown-it.min.js').write_bytes(z.read('assets/markdown-it.min.js'))
  assert html==(Path(__file__).parent/'mobile/android/index.html').read_bytes()
  asset=home/'phone.html';asset.write_bytes(html);await page.add_init_script('window.outbox=[];window.Phone={write(s){outbox.push(JSON.parse(s))},trace(){throw Error("receive failed")},retry(){}}');await page.goto(asset.as_uri());page.set_default_timeout(6500)
  feeds=[asyncio.create_task(pump()),asyncio.create_task(dispatch())]
  try:
   await click('create');await page.locator('#pname').fill('项目联测');await click('createNow');await page.locator('.headerpc',has_text='项目联测').wait_for()
   await click('access');await click('permission:read');await click('apply');await click('model');idx=next((n for n,m in enumerate(r.models.values()) if 'terra' in m['id']),0);m=list(r.models.values())[idx];await click('useModel:'+str(idx));await click('power:'+str(m['levels'].index('high')));await click('apply')
   from PIL import Image
   picture=home/'sample.png';Image.new('RGB',(100,88),'red').save(picture)
   for file in (picture,home/'test.bin'):
    if not file.exists():file.write_bytes(os.urandom(234567))
    await click('plus')
    async with page.expect_file_chooser() as picker:await click('upload')
    await (await picker.value).set_files(file)
    await page.wait_for_function('n=>!upload && files.get(scope())?.length===n',arg=1 if file==picture else 2)
    assert next((home/'projects'/'项目联测').glob('*_'+file.name)).read_bytes()==file.read_bytes()
    assert not r.inbox_root.exists()
   await page.locator('.compose textarea').fill('仅测试界面');await click('send');await page.locator('.answer',has_text='第一步已完成').wait_for();await finish();assert r.usage[r.current]['used']==40
   await page.locator('.photo img').first.wait_for();assert any(x['op']=='image' and x['src'] for x in events)
   await click('context');await page.locator('.ctx',has_text='40 /').wait_for();await click('close');await click('moremenu');await click('sync');await page.locator('.answer',has_text='第二步正在执行').wait_for()
   for _ in range(120):
    if await page.evaluate('ready && !loading') and len([m for m in events if m['op']=='snapshot'])>=2:break
    await asyncio.sleep(.04)
   else:raise AssertionError('reload missing')
   await page.locator('.photo img').first.wait_for()
   await page.evaluate('openThread(thread())');await page.wait_for_function('()=>ready && !loading')
   snaps=[m for m in events if m['op']=='snapshot'];assert all('ref' in x for x in snaps[-1]['messages']),snaps[-1]
   logging.info('PASS two file transfers, image read, snapshot references')
   events.clear()
   await page.locator('.compose textarea').fill('同一个对话');await click('send');await finish();assert len(checked)==2 and not failures and not js_errors;assert len(r.projects)==1 and len(r.rows_by_id)==1
   assert any(x.get('tail') for x in events if x['op']=='snapshot')
   assert next(x for x in events if x['op']=='sent')['reported']=='read', 'unchanged sandbox not reported'
   logging.info('PASS confirmed read-only across consecutive turns without an extra settings event')
   await page.locator('.bubble').nth(1).wait_for();assert '仅测试界面' in await page.locator('.bubble').first.inner_text()
   await click('moremenu');await click('threadTools');await click('rename');await page.locator('#renameText').fill('已改名 095');await click('saveName')
   await page.wait_for_function("()=>!pending && thread().title==='已改名 095'")
   assert (await r.rpc('thread/read',threadId=r.current,includeTurns=False))['thread']['name']=='已改名 095'
   logging.info('PASS rename persisted by disposable app server')
   events.clear();await click('context');await click('compact');await click('doCompact')
   for _ in range(150):
    if any(x['op']=='snapshot' and not x['turn'] for x in events):break
    await asyncio.sleep(.05)
   assert any(x['op']=='compaction' and x['compact']=='done' for x in events),[x['op'] for x in events]
   assert any(x['op']=='snapshot' and any(y.get('compact')=='done' for y in x['messages']) for x in events)
   logging.info('PASS manual compaction on disposable server, independent of real profile')
   initial=r.current;events.clear();await page.locator('.compose textarea').fill('隔离中断测试');await click('send')
   for _ in range(100):
    if len(checked)>=4 and any(x['op']=='delta' for x in events):break
    await asyncio.sleep(.04)
   else:raise AssertionError('expected in-progress local stream')
   await click('stop');await click('interrupt')
   await page.wait_for_function("()=>canContinue() && !pending && !document.querySelector('.action').disabled")
   for _ in range(80):
    if any(x['op']=='snapshot' and x.get('interrupted') for x in events):break
    await asyncio.sleep(.05)
   else:raise AssertionError('interrupted history not received')
   assert await page.locator('.compose textarea').is_editable()
   events.clear();await click('continue');await finish();assert initial==r.current
   assert any(x['op']=='user' and x.get('text')=='继续' for x in events) and len(checked)==5
   assert not js_errors and not failures,(js_errors,failures)
   logging.info('PASS local app-server streaming interrupt, interrupted snapshot and one-tap continue on original thread')
   assert initial in r.rows_by_id and str(home) in str(r.thread_paths[initial])
   async def consent(*args):return True
   r.confirm=consent
   for mode in ('full','read','default','read'):
    await click('access');await click('permission:'+mode);await click('apply');await page.wait_for_function('()=>!pending')
    assert r.observed_policy.get(initial)==mode,(mode,events[-3:])
    assert await page.evaluate('currentMode()')==mode
    logging.info('PASS server confirmed %s',mode)
   for policy,mode in [('dangerFullAccess','full'),('readOnly','read')]:
    await r.rpc('thread/settings/update',threadId=initial,sandboxPolicy={'type':policy})
    await page.wait_for_function('mode=>currentMode()===mode',arg=mode)
   logging.info('PASS independent server changes reflected on phone')
   r.mobile_enabled=lambda:True;r.emit('accessMode',mobileAccess=True)
   await r.rpc('thread/settings/update',threadId=initial,sandboxPolicy={'type':'dangerFullAccess'})
   await page.wait_for_function('()=>inherited()')
   async def refuse(*args):raise AssertionError('Unexpected approval')
   r.confirm=refuse
   for n in range(2):
    if n:
     r.observed_policy.clear();await page.evaluate('openThread(rows[0])');await page.wait_for_function('()=>ready&&inherited()')
    events.clear();await page.locator('.compose textarea').fill('隔离消息'+str(n));await click('send')
    await page.wait_for_function('()=>!pending&&!turn&&inherited()');await finish()
    assert any(m['op']=='sent' and m['reported']=='full' for m in events),[m['op'] for m in events]
   assert len(checked)==7
   await r.rpc('thread/settings/update',threadId=initial,sandboxPolicy={'type':'readOnly'})
   await page.wait_for_function("()=>currentMode()==='read'&&!inherited()")
   logging.info('PASS trusted current thread, consecutive tasks, refresh with empty policy cache and downgrade')
   events.clear();await page.locator('.compose textarea').fill('附件追加测试');await click('send')
   await page.wait_for_function('()=>turn && !pending');await r.sync_tasks()
   assert any(e['op']=='taskRows' and any(v['id']==initial and v['active'] for v in e['rows']) for e in events),[e['op'] for e in events]
   logging.info('PASS running task discovery via loaded/list and filtered thread/list')
   video=home/'sample.mp4';video.write_bytes(b'fixture-video-only')
   for j,(f,kind) in enumerate(((picture,'image'),(video,'video')),1):
    await click('plus')
    async with page.expect_file_chooser() as picker:await click('upload:'+kind)
    await (await picker.value).set_files(f)
    await page.wait_for_function('n=>!upload && files.get(scope())?.length===n',arg=j)
   await page.locator('.compose textarea').fill('CHANGE_731');assert await page.evaluate('!!turn');await click('send')
   await page.wait_for_function('()=>!pending && !files.get(scope())')
   await page.wait_for_function('()=>!turn && ready && !pending',timeout=16000)
   await asyncio.sleep(.6)
   assert not failures and not js_errors and any(x['op']=='user' and 'CHANGE_731' in x.get('text','') and x.get('images') for x in events),[e['op'] for e in events]
   logging.info('PASS running turn accepts image and video attachment path via steer')
   await click('moremenu');await click('threadTools');await click('archive');await page.wait_for_function('()=>!pending&&!tid');await click('undo');await page.wait_for_function('()=>!pending&&rows.length===1')
   await page.evaluate('openThread(rows[0])');await page.wait_for_function('()=>ready&&!loading');await click('moremenu');await click('threadTools');await click('archive');await page.wait_for_function('()=>!pending&&!tid')
   await page.evaluate('go("settings")');await click('archives');await click('archived:0');await click('prepareDelete');await click('deleteNow');await page.wait_for_function('()=>!pending&&!archived.length')
   assert not (await r.rpc('thread/list',archived=True,includedThreadIds=[initial]))['data'] and not failures and not js_errors
   logging.info('PASS isolated archive, undo, archive list, confirmed delete')
   logging.info('PASS APK asset + isolated server; create, model, read-only, stream, usage, reload, follow-up')
  finally:
   for f in feeds:
    if f.done():f.result()
    f.cancel()
   await asyncio.gather(*feeds,return_exceptions=True)
 finally:
  proc.stdin.close()
  try:await asyncio.wait_for(proc.wait(),5)
  except TimeoutError:proc.terminate();await proc.wait()
  await fixture.cleanup();await task
async def main():
 async with async_playwright() as pw:
  browser=await pw.chromium.launch(channel='msedge',headless=True)
  try:
   page=await browser.new_page(viewport=dict(width=390,height=844),has_touch=True,is_mobile=True)
   with tempfile.TemporaryDirectory(prefix='link09-asset-') as d:await check(Path(d),page)
  finally:await browser.close()
if __name__=='__main__':
 logging.basicConfig(level=logging.INFO)
 try:asyncio.run(main())
 except Exception:logging.exception('end to end check');raise
