"""0.9.4 regression tests. No real phone, profile or approval."""
import asyncio,logging,tempfile,json,base64,zlib,queue
from pathlib import Path
from playwright.sync_api import sync_playwright
from workspaces import WorkspaceRemote,decisions,Notice
from shared import Session,Runtime
from activity_cards import compaction
logging.basicConfig(level=logging.INFO)
async def checks(root):
    events=[];r=WorkspaceRemote(roots=[root]);r.up=object();r.phone=object();r.catalogued=True
    r.emit=lambda op,**kw:events.append(dict(op=op,**kw))
    await r.handle(dict(op='browse'));assert events[-1]['items']
    token=r.browser.handle(root)
    await r.handle(dict(op='mkdir',folder=token,name='中文测试'));d=events[-1];assert Path(d['path'])==root/'中文测试'
    for op in ['browse','mkdir']:
        await r.handle(dict(op=op,folder=str(root),name='invalid'));assert events[-1]['error']
    await r.handle(dict(op='mkdir',folder=token,name='中文测试'));assert '同名' in events[-1]['error']
    async def rpc(method,**p):
        if method=='project/create':return dict(project=dict(id='p',name=p['name'],roots=p['roots']))
        assert method=='project/read';return dict(project=dict(id='p'))
    r.rpc=rpc
    await r.handle(dict(op='create',folder=d['folder'],existing=True,name='现有项目'));assert events[-1]['project']['paths']==[str(root/'中文测试')]
    await r.handle(dict(op='create',folder=d['folder'],existing=False,name='子目录'));assert (root/'中文测试'/'子目录').is_dir()
    sess=Session(queue.Queue(),r);out=[]
    class Client:
        async def send(self,msg):out.append(json.loads(msg))
        def is_closing(self):return False
    c=Client();sess.verified.add(c);sess.project_reads[c]=set();await sess.check_project('p',r.up,[c]);assert out[-1]['method']=='project/changed'
    sess.project_reads[c].add('p');await sess.check_project('p',r.up,[c]);assert len(out)==1
    logging.info('PASS local disk listing, mkdir, invalid handle, existing/new directory, desktop notification and dedupe')
    body=b'hello';r.inbox_root=root/'files';k='1'*20;begin=dict(op='uploadBegin',key=k,name='test.txt',size=len(body))
    await r.handle(begin);await r.handle(dict(op='uploadPart',key=k,offset=0,data=base64.b64encode(body).decode()));await r.handle(dict(op='uploadEnd',key=k,crc=zlib.crc32(body)));receipt=events[-1]
    r.clear();r.catalogued=True;await r.handle(begin);assert events[-1]==receipt and len(list(r.inbox_root.iterdir()))==1
    assert 'test.txt' in r.inbox.inputs([receipt['token']],'test')[0]['text']
    opts=['accept','acceptForSession',{'acceptWithExecpolicyAmendment':{'execpolicy_amendment':['git','status']}},'decline']
    assert set(decisions({'kind':'humanCommand','availableDecisions':opts})[0])=={'accept','decline'}
    r.up=c;r.current='t';r.live='turn';r.allowed={'t'}
    r.observe(c,False,dict(id=75,method='item/commandExecution/requestApproval',params=dict(command='git status',threadId='t',turnId='turn',availableDecisions=opts)))
    ask=next(x for x in events if x['op']=='ask');assert ask['prefix']==['git','status']
    reply=dict(op='answer',tid='t',turn='turn',id=ask['id']);await r.handle(dict(reply,choice='fake'));assert events[-1]['op']=='error' and len(out)==1
    await r.handle(dict(reply,choice='prefix',prefix=['fake']));assert out[-1]['result']['decision']==opts[2]
    runtime=Runtime(queue.Queue());runtime.remote.phone=c;runtime.access_prompt=lambda *_:None
    try:await runtime.confirm_access('fixture','fixture')
    except Notice as e:assert '超时' in str(e)
    else:raise AssertionError('expired approval')
    assert compaction(dict(id='t',status='inProgress'),dict(id='c'))['compact']=='busy'
    logging.info('PASS retry idempotence, original decision allowlist, timeout fail-closed, busy snapshot')

def ui():
 with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='msedge',headless=True)
    p=browser.new_page(viewport=dict(width=320,height=695),has_touch=True,is_mobile=True,reduced_motion="reduce");p.set_default_timeout(2300);p.set_default_navigation_timeout(30000)
    errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
    p.add_init_script('window.out=[];window.Phone={write(s){out.push(JSON.parse(s))},trace(){throw Error("phone")}}')
    p.goto((Path(__file__).parent/'mobile/android/index.html').resolve().as_uri())
    def click(a):p.locator('[data-a="'+a+'"]:visible').last.click()
    def rx(op,**params):p.evaluate('data=>handle(data)',dict(op=op,**params))
    def init():
        rx('status',ready=True,version=9,browse=True,rename=True,inbox=True,cacheScope='pc',label='ready');rx('catalog',projects=[dict(id='p',name='test',paths=['D:/p'])],models=[],roots=['D:/Projects']);rx('threads',scope='',more=False,rows=[dict(id='t',project='p',title='old')])
    def snap():rx('snapshot',tid='t',turn='',rev=1,messages=[dict(text='### 第%d条 **正文**'%i) for i in range(46)])
    init();click('drawer');click('create');click('browse');rx('directories',path='',items=[dict(name='D:',folder='d')]);click('dir:0');rx('directories',path='D:/',folder='d',items=[],parent='');click('newFolder');p.fill('#dirName','新建');click('makeDir');assert p.evaluate('out.at(-1).name')=='新建';rx('directories',path='D:/新建',folder='child',items=[],parent='d');click('existing');click('createNow');assert p.evaluate('out.at(-1).existing');rx('created',project=dict(id='p',name='test',paths=['D:/p']));click('open:0');snap()
    assert p.locator('.answer strong').count()==46
    click('access');click('permission:full');click('apply');assert '待确认' in p.inner_text('.permission');assert p.evaluate("$('.rail').scrollWidth<=$('.rail').clientWidth+1")
    p.fill('.compose textarea','test');click('send');rx('error',notSent=True,text='超时');assert p.inner_text('.permission')=='只读' and p.input_value('.compose textarea')=='test'
    click('access');click('permission:full');click('apply');click('send');rx('sent',tid='t',approved=True,requested='full',turnId='n');rx('turn',tid='t',turn='n');assert '完全访问' not in p.inner_text('.permission');rx('settings',tid='t',reported='full');assert '完全访问' in p.inner_text('.permission')
    rx('user',tid='t',text='test');rx('delta',tid='t',id='i',text='ok');p.evaluate("$('.chat').scrollTop=350")
    rx('turn',tid='t',turn='');rx('snapshot',tid='t',rev=1,tail='n',turn='',messages=[dict(text='test',me=True),dict(text='ok')]);assert p.evaluate("$('.chat').scrollTop===350 && messages.length===48") and p.inner_text('.permission')=='只读'
    logging.info('PASS mobile folder controls, full pending/rejected/reported/reset, preserving 46 messages and scrollTop=350')
    p.evaluate("$('.chat').scrollTop=$('.chat').scrollHeight");rx('turn',tid='t',turn='n2');rx('command',tid='t',group='g',row=dict(id='x',cmd='Get-Date',s='completed'));click('group:48');rx('commands',tid='t',group='g',rows=[dict(id='x',cmd='Get-Date',s='completed')]);click('command:48:0');rx('commandDetail',tid='t',group='g',id='x',body='short\nresult');assert p.evaluate("$('.cmdlist pre').getBoundingClientRect().bottom<=$('.chat').getBoundingClientRect().bottom")
    rx('turn',tid='t',turn='');click('context');click('compact');click('doCompact');assert '可能需要几分钟' in p.inner_text('.chat .compact-note.busy');rx('info',text='已请求压缩');rx('turn',tid='t',turn='c');rx('compaction',tid='t',cturn='c',cid='cc',compact='busy');assert p.inner_text('body').count('正在压缩上下文')==1;rx('compaction',tid='t',cturn='c',cid='cc',compact='done');rx('turn',tid='t',turn='');assert '上下文已压缩' in p.inner_text('.chat') and not p.locator('.chat .compact-note.busy').count()
    for kind,accept in [('image','image/*'),('video','video/*'),('','*/*')]:
        click('plus')
        with p.expect_file_chooser() as picker:click('upload'+(':'+kind if kind else ''))
        assert picker.value.element.get_attribute('accept')==accept
        if not kind:
            rx('network',s='lost');picker.value.set_files(dict(name='example.txt',mimeType='text/plain',buffer=b'ok'));init();snap();click('retryFile:0');assert p.evaluate('out.at(-1).name')=='example.txt'
    assert not errors,errors
    logging.info('PASS command bounds, immediate progress, three picker types and reconnect/retry');browser.close()
if __name__=='__main__':
 try:
    with tempfile.TemporaryDirectory() as d:asyncio.run(checks(Path(d).resolve()))
    ui()
 except Exception:logging.exception('0.9.4 regression');raise
