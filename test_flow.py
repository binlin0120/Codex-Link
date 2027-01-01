import os,sys,json,time,asyncio,logging,secrets,uuid,subprocess,collections,contextlib
from aiohttp import web
from shared import serve,connect,Session,original,spawn,end_child,child_env
import socket,hashlib,queue,tempfile
from pathlib import Path
checked=[]
async def backend(home,slow_at=None):
 request_count=[0]
 async def respond(req):
  checked.append(req.headers.get('Authorization')=='Bearer '+os.environ['CODEX_RELAY_TEST_KEY'])
  body=await req.json();logging.info('fixture model %s effort %s',body.get('model'),body.get('reasoning',{}).get('effort'))
  request_count[0]+=1;rid='resp_probe731_'+str(request_count[0]);mid=rid+'_m'
  changed="CHANGE_731" in json.dumps(body)
  logging.info("isolated local fixture request %d steer included=%s",request_count[0],changed)
  resp=web.StreamResponse(headers={'Content-Type':'text/event-stream','Cache-Control':'no-cache'})
  await resp.prepare(req)
  seq=0
  async def send(kind,**kwargs):
   nonlocal seq
   seq+=1;obj=dict(type=kind,sequence_number=seq,**kwargs)
   await resp.write(('event: '+kind+'\ndata: '+json.dumps(obj)+'\n\n').encode())
  try:
   meta=dict(id=rid,object='response',created_at=int(time.time()),model=body.get('model','test'),status='in_progress',output=[])
   await send('response.created',response=meta)
   msg=dict(id=mid,type='message',role='assistant',content=[],status='in_progress')
   await send('response.output_item.added',output_index=0,item=msg)
   await send('response.content_part.added',output_index=0,item_id=mid,content_index=0,part=dict(type='output_text',text='',annotations=[]))
   text=''
   for part in (['已','收','到','追加','要求'] if changed else ['测试','开始','。','第一步','已完成','。','第二步','正在','执行','。']):
    await asyncio.sleep(.4 if request_count[0]in (slow_at if isinstance(slow_at,tuple) else (slow_at,)) else .045)
    await send('response.output_text.delta',output_index=0,item_id=mid,content_index=0,delta=part)
    text+=part
   msg.update(status='completed',content=[dict(type='output_text',text=text,annotations=[])])
   await send('response.output_text.done',output_index=0,item_id=mid,content_index=0,text=text)
   await send('response.output_item.done',output_index=0,item=msg)
   meta.update(status='completed',output=[msg],usage=dict(input_tokens=30,output_tokens=10,total_tokens=40))
   await send('response.completed',response=meta)
   await resp.write_eof()
  except (ConnectionResetError,asyncio.CancelledError):logging.info('fixture connection ended early')
  return resp
 app=web.Application(client_max_size=16*1024*1024);path='/'+secrets.token_hex(18)
 app.router.add_post(path+'/v1/responses',respond)
 srv=web.AppRunner(app,access_log=None);await srv.setup()
 site=web.TCPSite(srv,'127.0.0.1',0);await site.start()
 port=site._server.sockets[0].getsockname()[1]
 (home/'config.toml').write_text('model = "gpt-6.1-terra"\nmodel_provider = "localprobe"\n[model_providers.localprobe]\nname = "Local protocol test"\nbase_url = "http://127.0.0.1:'+str(port)+path+'/v1"\nwire_api = "responses"\nenv_key = "CODEX_RELAY_TEST_KEY"\nrequires_openai_auth = false\n',encoding='utf8')
 return srv

from workspaces import WorkspaceRemote
async def check(home):
 os.environ['CODEX_RELAY_TEST_KEY']='local-only-'+secrets.token_hex(10)
 fixture=await backend(home)
 env=child_env();env['CODEX_HOME']=env['CODEX_SQLITE_HOME']=str(home)
 for k in list(env):
  if any(x in k.upper() for x in ['OPENAI','TOKEN','SECRET','PROXY','API_KEY']):env.pop(k)
 proc=await asyncio.create_subprocess_exec(str(original()[1]),'app-server','--listen','stdio://',env=env,stdin=-1,stdout=-1,stderr=-3,limit=32<<20,cwd=home,creationflags=subprocess.CREATE_NO_WINDOW)
 events=[];failures=[]
 class Pipe:
  async def send(self,msg):proc.stdin.write((msg+'\n').encode());await proc.stdin.drain()
 class Sink:
  class transport:
   def get_write_buffer_size():return 0
  def is_closing(self):return False
  def write(self,b):
   m=json.loads(b);events.append(m)
   if m['op']!='delta':logging.info('phone: %s %s',m['op'],m.get('text','')[:40])
 r=WorkspaceRemote(roots=[home/'projects']);r.phone=Sink();w=Pipe();r.connect_desktop(w,proc.pid)
 async def reader():
  while raw:=await proc.stdout.readline():
   m=json.loads(raw)
   if 'error' in m:logging.warning('test error %s',str(m['error'])[:300]);failures.append(m['error'])
   r.observe(w,False,m)
 async def finish():
  for _ in range(260):
   if task.done():await task
   if any(x['op']=='snapshot' and not x['turn'] for x in events):break
   await asyncio.sleep(.05)
  assert checked and all(checked) and any(m['op']=='delta' for m in events)
  assert any(m['op']=='snapshot' and any('第一步' in x.get('text','') for x in m['messages']) for m in events),[m['op'] for m in events]
 task=asyncio.create_task(reader())
 try:
  await r.rpc('initialize',clientInfo=dict(name='link_fixture',version='0.9'),capabilities=dict(experimentalApi=True));await w.send('{"method":"initialized"}')
  assert (await r.rpc('config/read'))['config']['model_provider']=='localprobe'
  await r.handle(dict(op='catalog'));await r.handle(dict(op='create',name='新项目',root=0));pid=next(iter(r.projects));model=next((m for m in r.models.values() if 'terra' in m['id']),next(iter(r.models.values())))
  eff='high' if 'high' in model['levels'] else model['default'];settings=dict(model=model['id'],effort=eff,project=pid)
  await r.handle(dict(op='new',text='test',access='read',**settings));await finish();tid=r.current
  await r.handle(dict(op='catalog'));assert tid in r.allowed and r.rows_by_id[tid]['project']==pid
  await r.handle(dict(op='open',tid=tid));events.clear()
  await r.handle(dict(op='start',tid=tid,text='again',access='default',**settings));await finish();assert not failures
  logging.info('PASS project + two turns, grouped reload; streamed=%s usage=%s',len(checked),r.usage.get(tid))
 finally:
  proc.stdin.close()
  try:await asyncio.wait_for(proc.wait(),5)
  except TimeoutError:proc.terminate();await proc.wait()
  await fixture.cleanup();await task
if __name__=='__main__':
 logging.basicConfig(level=logging.INFO)
 try:
  with tempfile.TemporaryDirectory(prefix='link09-local-') as d:asyncio.run(check(Path(d).resolve()))
 except Exception:logging.exception('fixture');raise
