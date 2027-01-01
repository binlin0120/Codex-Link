"""0.9.9 isolated desktop, file and APK viewer fixtures."""
import asyncio,logging,base64,os,tempfile,shutil,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image
from docx import Document
from openpyxl import Workbook
from workspaces import WorkspaceRemote
from transfers import local_preview,wechat_image
from documents098 import PART,read_document,Notice
logging.basicConfig(level=logging.INFO)

def files(root):
 def read(name,*args):return read_document(root,'/'+(root/name).as_posix(),*args)
 d=Document();d.add_heading('验收报告',0);d.add_paragraph('本次任务已完成。');d.add_table(rows=1,cols=1).cell(0,0).text='表格内容';d.save(root/'验收报告.docx')
 w=Workbook();w.active.title='验收数据';w.active.append(['合计',215]);w.save(root/'表格.xlsx')
 with zipfile.ZipFile(root/'演示.pptx','w') as z:
  for n in (2,1):z.writestr('ppt/slides/slide%d.xml'%n,'<a:sld xmlns:a="urn:test"><a:p><a:r><a:t>内容%d</a:t></a:r></a:p></a:sld>'%n)
  z.writestr('ppt/presentation.xml','<p xmlns:r="urn:id"><sldId r:id="A"/><sldId r:id="B"/></p>')
  z.writestr('ppt/_rels/presentation.xml.rels','<r><node Id="A" Target="slides/slide2.xml"/><node Id="B" Target="slides/slide1.xml"/></r>')
 assert any(item.get('table')==[['表格内容']] for item in read('验收报告.docx')['layout']);assert '表格内容' in read('验收报告.docx')['text'];assert 'B1 215' in read('表格.xlsx')['text'] and '验收数据' in read('表格.xlsx')['text']
 t=read('演示.pptx')['text'];assert t.index('内容2')<t.index('内容1') and '第 2 页' in t
 with zipfile.ZipFile(root/'bad.docx','w') as z:z.writestr('word/document.xml','<!DOCTYPE xml><xml/>')
 assert 'text' not in read('bad.docx')
 for name in ['large.txt','b.doc','b.ppt','b.xls','b.pdf','b.zip','a.mp4','a.html']:
  (root/name).write_bytes(b'x'*(PART+5));meta=read(name);assert meta['size']==PART+5
  assert base64.b64decode(read(name,PART,meta['revision'])['chunk'])==b'xxxxx'
  (root/name).write_bytes(b'x')
  try:read(name,0,meta['revision']);raise AssertionError('stale version')
  except Notice:pass
 for name in ('user.pem','user.key','.env','passwords.txt','test.keystore'):
  (root/name).write_bytes(b'-')
  try:read(name);raise AssertionError(name)
  except Notice:pass
 name='CodexLink.apk';shutil.copyfile('mobile/'+name,root/name);m=read(name);result=bytearray()
 for i in range(0,m['size'],PART):result.extend(base64.b64decode(read(name,i,m['revision'])['chunk']))
 assert result==Path('mobile/'+name).read_bytes()
 logging.info('PASS docx, xlsx, ordered pptx, DTD rejection, scope, file changes, binary APK reassembled %d bytes',len(result))
 return {name:read(name) for name in ['验收报告.docx','演示.pptx','表格.xlsx','CodexLink.apk','b.doc','b.ppt','b.xls','b.pdf','a.mp4']}

async def server(root):
 r=WorkspaceRemote();r.up=object();r.current='a';r.catalogued=True;r.live='now';r.projects['p']=dict(id='p',paths=[str(root)]);r.row(dict(id='a',projectId='p',cwd=str(root)))
 events=[];r.emit=lambda op,**kw:events.append(dict(op=op,**kw))
 async def rpc(method,**kw):
  if method=='thread/loaded/list':return dict(data=['x','hidden','y','stopped'])
  assert method=='thread/list' and not kw['currentAccountOnly'] and not kw['archived']
  return dict(data=[dict(id=k,projectId='p',status=dict(type='idle' if k=='stopped' else 'active')) for k in ['x','y','stopped']])
 r.rpc=rpc;await r.sync_tasks();assert set(r.rows_by_id)=={'x','y','a'}
 original=r.inbox.inputs
 def change(*args):r.live='next';return original(*args)
 r.inbox.inputs=change
 await r.handle(dict(op='steer',turn='now',tid='a',text='test',project='p'));assert events[-1]['op']=='error' and '原任务' in events[-1]['text']
 await r.handle(dict(op='steer',turn='next',tid='a',text='test',project='p',files=['wrong']));assert '附件' in events[-1]['text']
 sample=Path('D:/xwechat_files/wxid_demo_0109/temp/RWTemp/2027-01')/('a'*32)/('b'*32+'.jpg')
 assert wechat_image(sample) and not wechat_image(sample.parent/'other.jpg')
 image=root/'upload.jpg';Image.new('RGB',(540,640),'blue').save(image)
 msg=dict(type='userMessage',id='local',content=[dict(type='localImage',path=str(image))]);tag=r.user_event(msg,'next')['images'][0]
 await r.handle(dict(op='image',tid='a',key=tag));thumb=events[-1]['src'];assert thumb
 image.unlink();r.images.clear();assert r.user_event(msg,'next')['images']==[tag]
 await r.handle(dict(op='image',tid='a',key=tag,big=True));assert len(events[-1]['src'])>len(thumb)
 logging.info('PASS desktop localImage retained through removal and reload; WeChat path matching')
 temp=Path(tempfile.gettempdir()).resolve();file=temp/('cxl-home-fixture-'+os.urandom(5).hex()+'.png')
 try:
  Image.new('RGB',(45,50),'yellow').save(file)
  try:local_preview(file,[root],False);raise AssertionError('structured views only')
  except ValueError:pass
  item=dict(type='imageView',id='p',path='\\\\?\\'+str(file));key=r.user_event(item,'now')['viewed'][0]
  for big in (True,False):
   await r.handle(dict(op='image',tid='a',key=key,big=big));assert events[-1]['src'].startswith('data:image/jpeg')
 finally:file.unlink(missing_ok=True)
 logging.info('PASS server active discovery, stale turn and foreign token rejected, structured imageView path both sizes')

def ui(root,examples):
 with sync_playwright() as pw:
  b=pw.chromium.launch(channel='msedge',headless=True);p=b.new_page(viewport=dict(width=360,height=800),has_touch=True,is_mobile=True);p.set_default_timeout(2800);p.set_default_navigation_timeout(30000)
  errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
  p.add_init_script("window.out=[];window.calls=[];window.Phone={write:s=>out.push(JSON.parse(s)),documentChunk:(...a)=>{calls.push(a);return true},useDocument:(...a)=>{calls.push(a);return true},cancelDocument:()=>{}}")
  with zipfile.ZipFile('mobile/CodexLink.apk') as z:(root/'index.html').write_bytes(z.read('assets/index.html'));(root/'markdown-it.min.js').write_bytes(z.read('assets/markdown-it.min.js'))
  p.goto((root/'index.html').as_uri())
  def rx(op,**kw):p.evaluate('m=>handle(m)',dict(op=op,**kw))
  def click(act):p.locator('[data-a="'+act+'"]:visible').last.click()
  def shot(name):p.screenshot(path='acceptance/'+name+'.png')
  rx('status',version=9,ready=True,label='qa',computer='我的电脑',livePolicy=True,instantAccess=True,persistentAccess=True,taskSync=True,steerFiles=True,mobileAccess=True,cacheScope='qa',documentLinks=True,documentParts=True)
  rx('catalog',projects=[dict(id='p',name='手机助手'),dict(id='q',name='毕业论文')],models=[],roots=[])
  names=['优化移动端项目列表','检查引用格式','预览生成的文件','适配深色模式','生成周报','整理历史记录','修复网络重连','打包测试','校对数据','已结束']
  rx('threads',scope='',more=False,rows=[dict(id=str(i),title=v,project='q' if i%2 else 'p',active=i<8,pending=i==2) for i,v in enumerate(names)])
  assert p.locator('.nextCard').count()==2 and '全部历史' not in p.inner_text('body');shot('home');click('dash');assert p.locator('.task').count()==8
  click('queue');assert p.locator('.task').count()==8 and p.inner_text('.panel').count('正在思考')==7
  rx('activityStatus',tid='0',active=False,pending=False);rx('taskRows',rows=[dict(id='later',project='q',title='后续任务',active=True)])
  assert p.locator('.task').count()==8 and '后续任务' in p.inner_text('.panel');shot('tasks');click('home')
  assert p.locator('.resume').get_attribute('data-thread')=='0'
  p.locator('.nextCard[data-thread=\"1\"]').tap();assert p.evaluate('tid')=='1'
  rx('snapshot',tid='1',turn='turn',messages=[dict(text='已生成下列文件：\n'+'\n'.join('[文件](/D:/qa/'+n+')' for n in examples))]);rx('policy',tid='1',reported='full')
  p.evaluate('draw(true)');assert p.locator('.permission.full').count()==1 and p.locator('.permission.full').evaluate('b=>getComputedStyle(b).color')=='rgb(217, 86, 5)'
  rx('compactRequested',tid='1');rx('compaction',tid='1',cturn='turn',compact='busy',cid='c');assert p.locator('.chat .compact-note.busy').count()==1 and p.inner_text('body').count('正在压缩上下文')==1;shot('compact')
  rx('compaction',tid='1',cturn='turn',compact='auto',cid='c');rx('turn',tid='1',turn='');rx('policy',tid='1',reported='read');assert p.locator('.permission.full').count()==0
  for j,(name,meta) in enumerate(examples.items()):
   p.locator('.docLink').nth(j).click();req=p.evaluate('out.at(-1).req');rx('document',tid='1',req=req,**meta)
   if name.endswith('.apk'):
    assert not p.locator('[data-a=viewDoc]').count();click('docMore');click('saveDoc');assert p.evaluate('out.at(-1).offset')==0;click('cancelDoc');assert not p.locator('.fileProgress').count()
   else:
    if j==0:shot('word')
    click('viewDoc');q=p.evaluate('out.at(-1)');assert q['offset']==0
    rx('document',tid='1',req=q['req'],**read_document(root,'/'+(root/name).as_posix(),0,meta['revision']))
    assert p.evaluate('calls.at(-1)[1]')=='view',errors
    click('docMore');click('shareDoc');assert p.evaluate('calls.at(-1)[1]')=='share'
   click('close')
  rx('snapshot',tid='1',turn='',messages=[dict(me=True,text='附件',images=['aabc'])]);p.wait_for_timeout(220)
  assert p.evaluate('out.at(-1).key')=='aabc';rx('image',tid='1',key='aabc',src='');p.wait_for_timeout(1800)
  assert p.evaluate("out.filter(v=>v.key==='aabc').length")==2
  rx('image',tid='1',key='aabc',src='');assert '点按重试' in p.inner_text('.photo');click('photo:aabc')
  image=root/'ui.jpg';Image.new('RGB',(12,14),'green').save(image);data=base64.b64encode(image.read_bytes()).decode();rx('image',tid='1',key='aabc',big=True,src='data:image/jpeg;base64,'+data);assert p.locator('.photo img').count()==1
  assert not errors,errors;b.close();logging.info('PASS APK UI: deck, 8 active conversations, pending and live updates, compact message, full access color, file actions and cancel')
if __name__=='__main__':
 try:
  with tempfile.TemporaryDirectory(prefix='link099-') as tmp:
   root=Path(tmp).resolve();samples=files(root);asyncio.run(server(root));ui(root,samples)
 except Exception:logging.exception('099');raise
