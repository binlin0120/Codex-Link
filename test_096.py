import asyncio,json,logging,time
from pathlib import Path
from playwright.sync_api import sync_playwright
from workspaces import WorkspaceRemote
from approvals import COMMAND
logging.basicConfig(level=logging.INFO)
async def backend():
 r=WorkspaceRemote();r.catalogued=True;r.up=r.phone=object();r.current='other';events=[]
 r.emit=lambda op,**kw:events.append(dict(op=op,**kw))
 r.row(dict(id='t',name='单元测试'))
 def run(method,**kw):r.observe(r.up,False,dict(id=333,method=method,params=dict(threadId='t',turnId='a',itemId='b',**kw)))
 run(COMMAND,command='echo test');assert not [m for m in events if m['op']=='approvalPreview']
 await r.handle(dict(op='approvalAlerts',enabled=True));r.pending_alerts()
 alerts=[m for m in events if m['op']=='approvalPreview'];assert len(alerts)==1 and 'echo' not in str(alerts) and alerts[0]['kind']=='命令执行' and alerts[0]['title']=='单元测试' and 0<alerts[0]['ttl']<=90000
 r.observe(r.up,True,dict(id=333,result=dict(decision='decline')));assert not r.requests and not r.rows_by_id['t']['pending'] and any(x['op']=='resolved' and x['id']==alerts[0]['id'] for x in events)
 run(COMMAND,command='echo test');tag=next(iter(r.requests));r.finish_request(tag);assert not r.requests and not r.alerted
 run('item/agentMessage/delta',delta='disabled');assert not any(x['op']=='replyPreview' for x in events)
 await r.handle(dict(op='replyAlerts',enabled=True));run('item/agentMessage/delta',delta='第一');run('item/agentMessage/delta',delta='段');run('item/completed',item=dict(type='commandExecution',id='b',text='should not show'));run('item/completed',item=dict(type='agentMessage',id='b',text='第一段'))
 assert [x['text'] for x in events if x['op']=='replyPreview']==['第一','第一段']
 logging.info('PASS independent opt-in, cross-thread approval metadata, dedupe, PC resolve, expiry handler, reply throttling and command exclusion')

def ui():
 with sync_playwright() as pw:
  browser=pw.chromium.launch(channel='msedge',headless=True);p=browser.new_page(viewport=dict(width=390,height=844),is_mobile=True,has_touch=True);errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.set_default_timeout(2600);p.set_default_navigation_timeout(30000)
  p.add_init_script("window.out=[];window.opts={};window.Phone={write:s=>out.push(JSON.parse(s)),option:k=>opts[k],toggle:(k,v)=>{opts[k]=v;linkSetting(k,v)}}")
  p.goto(Path('mobile/android/index.html').resolve().as_uri());cdp=p.context.new_cdp_session(p)
  def load():
   p.evaluate("handle({op:'status',computer:'QA',version:9,ready:true,label:'online',manageThreads:true,livePolicy:true});handle({op:'catalog',projects:['a','b','c','d'].map(id=>({id,name:id})),models:[],roots:[]});handle({op:'threads',scope:'',rows:[{id:'t',project:'a',title:'对话甲'},{id:'z',project:'c',title:'对话乙'}],more:false});go('list')")
  def ids():return p.locator('.project-group').evaluate_all('els=>els.map(x=>x.dataset.pid)')
  def finger(selector,dy=0):
   box=p.locator(selector).first.bounding_box();point=dict(x=box['x']+box['width']/2,y=box['y']+box['height']/2)
   def move(kind,points):cdp.send('Input.dispatchTouchEvent',dict(type='touch'+kind,touchPoints=points))
   move('Start',[point]);p.wait_for_timeout(590)
   if dy:
    for i in range(1,8):move('Move',[dict(point,y=point['y']+dy*i/7)]);p.wait_for_timeout(36)
   move('End',[]);p.wait_for_timeout(200)
  load();assert ids()==list('abcd');finger('[data-pid=b] .project-plus',123);assert ids()==list('acdb'),(ids(),errors)
  p.reload();load();assert ids()==list('acdb'),ids();finger('.past');assert p.evaluate('modal')=='manage',errors
  p.locator('[data-a=rename]').click();p.fill('#renameText','改名');p.locator('[data-a=saveName]').click();assert p.evaluate('out.at(-1).target')=='t'
  p.evaluate("handle({op:'managed',action:'rename',target:'t',row:{id:'t',project:'a',title:'改名'}});go('settings');execute('toggle','approvalAlerts');notificationOpen('z')")
  assert p.evaluate('out.at(-2).op')=='approvalAlerts' and p.evaluate('out.at(-1).tid')=='z' and p.evaluate('out.at(-1).op')=='open'
  p.reload();load();assert ids()==list('cadb'),ids();assert not errors,errors;browser.close();logging.info('PASS physical touch emulation: drag from plus, persisted order, long hold rename, notification route, recent promotion')
if __name__=='__main__':
 try:asyncio.run(backend());ui()
 except Exception:logging.exception('096 verification');raise
