"""Disposable regression checks. No real service, prompt, device or system permission changes."""
import asyncio,logging,json,queue,tempfile,base64,zlib,time
from pathlib import Path
from playwright.sync_api import sync_playwright
from workspaces import WorkspaceRemote
from approvals import COMMAND,FILE,PERMISSION,MCP,OLD_COMMAND,OLD_FILE
logging.basicConfig(level=logging.INFO)

async def check(root):
    events=[];wire=[];rpc=[];prompts=[]
    class TestWire:
        async def send(self,raw):wire.append(json.loads(raw))
    async def approve(label,msg):prompts.append((label,msg));return True
    r=WorkspaceRemote(approve,[root]);r.up=TestWire();r.catalogued=True;r.phone=object();r.inline=r.paged=True
    r.emit=lambda op,**kw:events.append(dict(op=op,**kw))
    def server(method,params,rid=None):r.observe(r.up,False,dict(method=method,params=params,id=rid))
    async def call(m,**kw):
        rpc.append((m,kw))
        if m=='project/list':return dict(data=[dict(id='p',name='测试工程',roots=[dict(path=str(root/'测试工程'))])])
        if m=='thread/turns/list':return dict(data=[dict(id='prior',status='interrupted',items=[])])
        if m=='thread/resume':return dict(thread=dict(status=dict(type='idle')))
        if m=='turn/start':return dict(turn=dict(id='n',status='inProgress'))
        raise AssertionError(m)
    r.rpc=call
    async def native(path):assert Path(path)==root/'测试工程';return True
    r.desktop_open=native;await r.handle(dict(op='create',root=0,name='测试工程',openDesktop=True));assert events[-1]['op']=='created' and [x[0] for x in rpc]==['project/list']
    logging.info('PASS simulated native desktop registration: no duplicate create')
    r.row(dict(id='t',projectId='p',name='test',cwd=str(root/'测试工程')));r.rows=list(r.rows_by_id.values())
    r.phone=None
    r.observe(r.up,True,dict(id=42,method='thread/resume',params=dict(threadId='t')));r.observe(r.up,False,dict(id=42,result=dict(thread=dict(id='t'),sandbox=dict(type='dangerFullAccess'))))
    r.phone=object();await r.handle(dict(op='open',tid='t'));assert events[-2]['interrupted'] and events[-1]['reported']=='full'
    server('thread/settings/updated',dict(threadId='t',threadSettings={'sandboxPolicy':{'type':'workspaceWrite'}}));assert events[-1]['reported']=='default'
    logging.info('PASS before-phone resume settings, interrupted history, live workspace change')
    for seq in [43,44]:
        r.observe(r.up,True,dict(id=seq,method='turn/start',params=dict(threadId='t',sandboxPolicy=dict(type='dangerFullAccess'))))
        if seq==44:server('thread/settings/updated',dict(threadId='t',threadSettings={'sandboxPolicy':{'type':'readOnly'}}))
        r.observe(r.up,False,dict(id=seq,result=dict(turn=dict(status='inProgress'))))
        assert r.observed_policy['t']==(None if seq==43 else 'read')
    logging.info('PASS requested permission cannot impersonate confirmed effective state, including early settings events')
    r.live='newer';await r.handle(dict(op='interrupt',tid='t',turn='prior'));assert not any(m=='turn/interrupt' for m,_ in rpc) and not r.live
    logging.info('PASS stale interrupt does not stop another turn and receives snapshot')
    key='aa'*12;data=b'fixture';begin=dict(op='uploadBegin',tid='t',project='p',name='test.txt',size=len(data),key=key)
    prior=root/'测试工程'/'test.txt';prior.write_bytes(b'unchanged');await r.handle(dict(begin,project='other'));assert events[-1]['error']
    await r.handle(begin);await r.handle(dict(op='uploadPart',key=key,offset=0,data=base64.b64encode(data).decode()));await r.handle(dict(op='uploadEnd',key=key,crc=zlib.crc32(data)));receipt=events[-1];assert receipt['projectFile']
    assert r.inbox.files[receipt['token']].parent==prior.parent and prior.read_bytes()==b'unchanged'
    await r.handle(begin);assert events[-1]==receipt and len(list(prior.parent.iterdir()))==2
    await r.handle(dict(op='new',project='p',text='test',files=[receipt['token']]));assert events[-1]['op']=='error'
    logging.info('PASS folder binding, retry dedupe, no overwrite, cross-thread rejection')
    req=dict(op='requestAccess',tid='t',project='p',mobile=True);await r.handle(req);assert len(prompts)==1 and events[-1]['approved'];ticket=events[-1]['ticket']
    task=dict(op='start',tid='t',project='p',text='fixture',access='full',ticket=ticket)
    await r.handle(task);assert events[-1]['op']=='sent' and len(prompts)==1
    await r.handle(task);assert events[-1]['notSent'] and sum(m=='turn/start' for m,_ in rpc)==1
    r.mobile_enabled=lambda:True;await r.handle(req);assert events[-1]['op']=='verifyMobile';nonce=events[-1]['nonce']
    await r.handle(dict(req,op='mobileConfirm',nonce=nonce));ticket=events[-1]['ticket'];assert len(prompts)==1
    r.mobile_enabled=lambda:False;await r.handle(dict(task,ticket=ticket));assert events[-1]['notSent']
    await r.handle(dict(req,op='mobileConfirm',nonce=nonce));assert not events[-1]['approved']
    await r.handle(req);ticket=events[-1]['ticket'];r.permit=(*r.permit[:2],time.monotonic()-1,False);await r.handle(dict(task,ticket=ticket));assert events[-1]['notSent']
    logging.info('PASS immediate desktop request, mobile opt-in, revoke, expiry and replay blocked; simulated only')
    r.live='n';common=dict(threadId='t',turnId='n',itemId='q')
    r.phone=None
    server('item/started',dict(threadId='t',turnId='n',item=dict(type='fileChange',id='q',changes=[dict(kind=dict(type='update'),path='sample.txt',diff='hidden body')])))
    server(FILE,common,99);r.phone=object();card=next(iter(r.requests.values()))[4]
    assert 'sample.txt' in card['command'] and 'hidden body' not in card['command']
    r.observe(r.up,True,dict(id=99,result=dict(decision='decline')));assert not r.requests
    server(FILE,dict(common,itemId='unknown'),98);assert not r.requests
    logging.info('PASS pending file approval retained across phone absence; unrelated and opaque items excluded')
    examples=[(FILE,dict(grantRoot='D:/fixture'),'acceptForSession',dict(decision='acceptForSession')),
        (PERMISSION,dict(permissions=dict(network=dict(enabled=True))),'allowTurn',dict(permissions=dict(network=dict(enabled=True)),scope='turn')),
        (COMMAND,dict(command='fixture',networkApprovalContext=dict(host='example.test')),'decline',dict(decision='decline')),
        (OLD_FILE,dict(conversationId='t',fileChanges={}), 'decline',dict(decision=dict(denied=dict(rejection='用户拒绝')))),
        (OLD_COMMAND,dict(command=['fixture'],conversationId='t'),'cancel',dict(decision='abort')),
        (MCP,dict(mode='form',message='颜色',requestedSchema=dict(properties=dict(color=dict(type='string',enum=['蓝'])),required=['color'])),'accept',dict(action='accept',content=dict(color='蓝')))]
    for i,(method,params,choice,expect) in enumerate(examples):
        server(method,{**common,**params},100+i);ask=next(x for x in reversed(events) if x['op']=='ask');reply=dict(op='answer',id=ask['id'],tid='t',turn='n',choice=choice)
        if method==MCP:
            await r.handle(dict(reply,values={'color':'红'}));assert events[-1]['op']=='error';reply['values']={'color':'蓝'}
        await r.handle(reply);assert wire[-1]==dict(id=100+i,result=expect),wire[-1]
    server(COMMAND,dict(**common,command='echo password=private'),177);assert not r.requests
    logging.info('PASS six approval families, restricted inputs and confidential prompt handling')


def ui():
 with sync_playwright() as pw:
    b=pw.chromium.launch(channel='msedge',headless=True)
    p=b.new_page(viewport=dict(width=360,height=780),is_mobile=True,has_touch=True,reduced_motion='reduce');p.set_default_timeout(2200);p.set_default_navigation_timeout(30000);errors=[]
    p.on('pageerror',lambda exc:errors.append(str(exc)));p.add_init_script('window.out=[];window.Phone={write:s=>out.push(JSON.parse(s)),verifyAccess:n=>window.nonce=n}')
    p.goto((Path(__file__).parent/'mobile/android/index.html').resolve().as_uri())
    def click(a):p.locator('[data-a="'+a+'"]:visible').last.click()
    def rx(op,**kw):p.evaluate('m=>handle(m)',dict(op=op,**kw));assert not errors,errors
    def last():return p.evaluate('out.at(-1)')
    rx('status',ready=True,version=9,instantAccess=True,projectFiles=True,desktopOpen=True,browse=True,label='ready');rx('catalog',projects=[dict(id='p',name='项目',paths=['D:/A'])],roots=['D:/code'],models=[]);rx('threads',scope='',more=False,rows=[dict(id='t',project='p',title='测试')]);click('open:0')
    rx('snapshot',tid='t',turn='',rev=2,messages=[],interrupted=True);assert p.inner_text('.action')=='继续' and p.is_enabled('.action');assert p.inner_text('.permission')=='权限待同步'
    rx('policy',tid='t',reported='default');click('continue');assert last()['text']=='继续' and last()['access']=='default'
    rx('sent',tid='t',requested='default',reported='default',turnId='n');rx('turn',tid='t',turn='n');click('stop');click('interrupt');rx('turn',tid='t',turn='',interrupted=True);assert p.inner_text('.action')=='继续' and p.locator('textarea').is_editable()
    p.fill('.compose textarea','自定义续写');assert p.locator('.action').get_attribute('data-a')=='send'
    rx('policy',tid='t',reported='full');assert p.inner_text('.permission')=='完全访问';click('send');assert last()['op']=='interrupt'
    assert '电脑确认' in p.inner_text('.sheet');rx('accessMode',mobileAccess=True);assert '锁屏验证' in p.inner_text('.sheet')
    click('apply');assert last()['op']=='requestAccess' and last()['mobile']
    rx('verifyMobile',nonce='aa'*16);p.evaluate('verifiedMobile(window.nonce,true)');assert last()['op']=='mobileConfirm'
    rx('accessResult',approved=True,ticket='revoked',ttl=90,mobile=True);rx('accessMode',mobileAccess=False);assert not p.evaluate('!!authScope')
    click('send');click('apply');assert last()['op']=='requestAccess' and not last()['mobile']
    rx('accessResult',approved=True,ticket='mock',ttl=90);click('send');assert last()['ticket']=='mock' and last()['text']=='自定义续写';rx('sent',tid='t',requested='full',approved=True,reported='full',turnId='n2');rx('turn',tid='t',turn='n2')
    rx('ask',tid='t',id='ask',title='额外权限',choices=['allowTurn','decline'],command='网络');click('decision:allowTurn');assert last()['choice']=='allowTurn';rx('resolved',tid='t',id='ask')
    rx('ask',tid='t',id='q',title='工具确认',choices=['accept','decline'],form=dict(properties={'name':{'type':'string'}},required=['name']),command='工具');p.fill('#field0','蓝');click('allow');assert last()['values']=={'name':'蓝'};rx('resolved',tid='t',id='q')
    click('stop');click('interrupt');rx('error',text='late');assert last()['op']=='open'
    rx('snapshot',tid='t',turn='',rev=3,messages=[],interrupted=True);assert p.inner_text('.action')=='继续' and p.is_enabled('.action')
    rx('policy',tid='t',reported=None);assert p.inner_text('.permission')=='权限待同步'
    click('continue');assert last()['access']=='read' and last()['text']=='继续'
    rx('sent',tid='t',requested='read',reported='default',turnId='n3');assert p.inner_text('.permission')=='默认权限' or p.inner_text('.permission')==p.evaluate('names.default')
    assert not errors,errors;b.close();logging.info('PASS interrupted snapshot and live stop, editable continuation, instant approval, phone decisions')
if __name__=='__main__':
 try:
    with tempfile.TemporaryDirectory() as tmp:asyncio.run(check(Path(tmp).resolve()))
    ui()
 except Exception:logging.exception('095 regression');raise
