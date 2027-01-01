"""Offline phone contract tests, no desktop actions or device control."""
import asyncio,logging,json,tempfile,time
from pathlib import Path
from workspaces import WorkspaceRemote
logging.basicConfig(level=logging.INFO)
async def run(root):
    events=[];calls=[];decisions=[];sent=[]
    class Wire:
        async def send(self,msg):sent.append(json.loads(msg))
    async def confirm(label,prompt):decisions.append(label);return False
    r=WorkspaceRemote(confirm,[root]);r.up=Wire();r.phone=object();r.catalogued=r.paged=r.inline=True
    r.emit=lambda op,**kw:events.append(dict(op=op,**kw))
    r.register(dict(id='p',name='Project',roots=[dict(path=str(root))]))
    r.models=dict(test=dict(levels=['low','high']))
    r.row(dict(id='one',name='one',projectId='p'));r.row(dict(id='two',name='two',projectId='p'))
    r.current='one';r.live='';r.rows=list(r.rows_by_id.values())
    async def call(method,**params):
        calls.append((method,params))
        if method=='thread/turns/list':return dict(data=[dict(id='turn2',status='inProgress',items=[])])
        if method=='thread/resume':return dict(thread=dict(status=dict(type='idle')))
        if method=='thread/compact/start':return {}
        raise AssertionError(method)
    r.rpc=call
    for name in ['CON','../escape','nul.txt','a:b','a.','test\\folder','']:
        await r.handle(dict(op='create',name=name,root=0));assert events[-1]['op']=='error'
    await r.handle(dict(op='create',root=-1,name='无效'));assert events[-1]['op']=='error'
    await r.handle(dict(op='new',text='hi',project='fake'));assert events[-1]['op']=='error'
    await r.handle(dict(op='start',text='hi',tid='two'));assert events[-1]['op']=='error'
    await r.handle(dict(op='start',text='hi',tid='one',model='test',effort='ultra'));assert events[-1]['op']=='error'
    await r.handle(dict(op='start',text='hi',tid='one',access='full'));assert events[-1]['op']=='error' and len(decisions)==1
    assert not calls and not sent and not list(root.iterdir());logging.info('PASS project names and scope, thread scope, model/effort and desktop denial')
    await r.handle(dict(op='compact',tid='one'));assert calls[-1][0]=='thread/compact/start';calls.clear()
    def approval(n,**kw):r.observe(r.up,False,dict(id=n,method='item/commandExecution/requestApproval',params=dict(threadId='two',turnId='turn2',command='Get-Date',**kw)))
    approval(30,additionalPermissions={'network':{'enabled':True}});assert len(r.requests)==1 and '附加权限' in next(iter(r.requests.values()))[4]['command']
    r.observe(r.up,True,dict(id=30,result=dict(decision='decline')));assert not r.requests
    approval(31);assert len(r.requests)==1 and not r.approvals
    await r.handle(dict(op='open',tid='two'));assert events[-1]['op']=='ask';tag=events[-1]['id']
    await r.handle(dict(op='compact',tid='two'));assert events[-1]['op']=='error'
    await r.handle(dict(op='answer',id=tag,tid='two',turn='turn2',allow=False));assert sent==[dict(id=31,result={'decision':'decline'})]
    assert not r.requests and not r.approvals
    try:await r.handle(dict(op='answer',id=tag,tid='two',turn='turn2',allow=True))
    except KeyError:pass
    else:raise AssertionError('duplicate answer')
    approval(32);r.observe(r.up,True,dict(id=32,result=dict(decision='decline')));assert not r.approvals and not r.requests
    approval(33);tag=next(iter(r.approvals));r.approvals[tag]=(33,'turn2',time.monotonic()-91)
    try:await r.handle(dict(op='answer',id=tag,tid='two',turn='turn2',allow=True))
    except RuntimeError:pass
    else:raise AssertionError('expired answer')
    assert len(sent)==1;logging.info('PASS compact idle only, pending switch, one response, desktop retire, expires')
    r.cards.add('two','turn2','item',[dict(id='question',question='颜色？',options=[dict(label='蓝')])],rid=44)
    m=dict(op='respond',tid='two',turn='turn2',id=events[-1]['id'],answers=['蓝']);await r.handle(m)
    assert sent[-1]==dict(id=44,result=dict(answers={'question':{'answers':['蓝']}}))
    try:await r.handle(m)
    except ValueError:pass
    else:raise AssertionError('duplicate reply')
    assert len(sent)==2;logging.info('PASS question answered once')
    approval(34);tag=next(iter(r.approvals));await r.handle(dict(op='answer',id=tag,tid='two',turn='turn2',allow=True))
    assert sent[-1]==dict(id=34,result=dict(decision='accept'))
    # In-memory wire only: no command or elevated process is started.
    r.live='';calls.clear()
    async def simulate(label,prompt):return True
    async def sandbox(method,**p):
        calls.append((method,p));return dict(thread=dict(status=dict(type='idle'))) if method=='thread/resume' else dict(turn=dict(status='ok'))
    r.rpc=sandbox;r.confirm=simulate
    await r.handle(dict(op='start',tid='two',text='fixture',access='full'));assert calls[-1][1]['sandboxPolicy']['type']=='dangerFullAccess' and events[-1]['op']=='sent'
    logging.info('PASS simulated command accept and full-access consent only (no real permissions changed)')
    r.clear();r.catalogued=True;r.register(dict(id='p',name='P',roots=[dict(path=str(root))]))
    async def index(method,**params):
        assert method=='thread/list' and not params['currentAccountOnly'] and not params['archived'] and params['modelProviders']==[]
        start=int(params.get('cursor',0));end=min(155,start+params['limit']);return dict(data=[dict(id=f't{i}',name=f'thread{i}',projectId='p') for i in range(start,end)],nextCursor=str(end) if end<155 else None)
    r.rpc=index;r.send_page(await index('thread/list',**r.thread_query(limit=24)),'')
    while r.next_pages['']:await r.load('')
    assert len(r.rows_by_id)==155 and all(x['project']=='p' for x in r.rows)
    logging.info('PASS 155 threads across pages')
if __name__=='__main__':
    try:
        with tempfile.TemporaryDirectory() as folder:asyncio.run(run(Path(folder)))
    except Exception:logging.exception('control checks');raise
