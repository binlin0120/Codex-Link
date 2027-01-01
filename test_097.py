import logging,asyncio,time
from pathlib import Path
from playwright.sync_api import sync_playwright
from workspaces import WorkspaceRemote
from approvals import COMMAND
logging.basicConfig(level=logging.INFO)
async def check():
 r=WorkspaceRemote();r.catalogued=True;r.up=r.phone=object();r.pid=11;r.current='t';r.live='a';r.notify_replies=r.notify_approvals=True
 frames=[];r.emit=lambda op,**kw:frames.append(dict(op=op,**kw));r.row(dict(id='t',name='测试'))
 def observe(method,**kw):r.observe(r.up,False,dict(id=42,method=method,params=dict(threadId='t',turnId='a',itemId='b',**kw)))
 observe(COMMAND,command='test');tag=next(iter(r.requests));frames.clear();r.heartbeat();assert frames==[{'op':'ping'},{'op':'approvalLease','live':{tag:15000}}],frames
 item=list(r.requests[tag]);item[3]=time.monotonic()-87;r.requests[tag]=tuple(item);r.heartbeat();assert 2800<frames[-1]['live'][tag]<=3000
 item[3]-=5;r.requests[tag]=tuple(item);frames.clear();r.heartbeat();assert not r.requests and any(x['op']=='resolved' for x in frames) and not any(x['op']=='approvalLease' for x in frames)
 observe('item/agentMessage/delta',delta='一');observe('item/completed',item=dict(type='agentMessage',id='b',text='一二'));assert r.reply_seq==2
 frames.clear();r.permit=('dummy',);r.approvals['previous']=True;await r.handle(dict(op='wakeSync',wake='bad',after=0));assert not frames
 wake=dict(op='wakeSync',wake='b'*32,after=1);await r.handle(wake);assert [x['op'] for x in frames]==['status','replyPreview'] and frames[0]['wake']==wake['wake'] and frames[1]['text']=='一二' and not r.permit and not r.approvals
 frames.clear();await r.handle(dict(wake,after=2));assert len(frames)==1
 ts,data=r.latest_reply['t'];r.latest_reply['t']=(ts-121,data);await r.handle(wake);assert not r.latest_reply and len(frames)==2
 observe('item/agentMessage/delta',delta='三');await r.handle(dict(op='replyAlerts',enabled=False));assert not r.latest_reply
 logging.info('PASS short leases, expiry, ordered recovery, revocation, deduplicated limited reply replay')
def ui():
 with sync_playwright() as pw:
  b=pw.chromium.launch(channel='msedge',headless=True);p=b.new_page(viewport=dict(width=320,height=640),has_touch=True,is_mobile=True);p.set_default_timeout(2800);p.set_default_navigation_timeout(30000);errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
  p.add_init_script("window.out=[];window.Phone={write:s=>out.push(JSON.parse(s)),option:k=>k==='keepLink',backgroundState:()=> 'delayed',batterySettings:()=>window.openedSettings=true}")
  p.goto(Path('mobile/android/index.html').resolve().as_uri());p.evaluate("execute('alerts');execute('energy')");assert '暂停' in p.inner_text('.sheet');p.locator('[data-a=batterySettings]').click();assert p.evaluate('openedSettings')
  load="handle({op:'status',version:9,computer:'QA',ready:true,label:'ready',instantAccess:true});handle({op:'catalog',projects:[],models:[],roots:[]});handle({op:'threads',rows:[{id:'t',project:'',title:'测试'}],scope:'',more:false});"
  p.evaluate(load+"openThread(rows[0]);handle({op:'snapshot',tid:'t',turn:'a',messages:[]});drafts.set(scope(),'草稿');approvals.set('x',{});pending={op:'answer'};out=[];recoverLink()")
  assert p.evaluate("!ready&&!online&&!approvals.size&&!pending&&!out.length&&drafts.get('t:t')==='草稿'")
  p.evaluate(load);assert p.evaluate("out.map(x=>x.op)")==['catalog','open'];assert not errors,errors;b.close();logging.info('PASS offline diagnostics, pending operation not replayed, retained draft and thread')
if __name__=='__main__':
 try:asyncio.run(check());ui()
 except Exception:logging.exception('097');raise
