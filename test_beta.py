import asyncio, unittest, logging, tempfile, zipfile, json, base64, zlib, hashlib, sys
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import rsa,padding
from cryptography.hazmat.primitives import serialization,hashes
from cryptography.exceptions import InvalidSignature
from playwright.sync_api import sync_playwright
from extras import folder_page
from workspaces import WorkspaceRemote
from transfers import Inbox
import updater
logging.basicConfig(level=logging.INFO)

class Cases(unittest.TestCase):
 def test_signed(self):
  b=lambda s:base64.b64encode(s).decode()
  priv=rsa.generate_private_key(public_exponent=65537,key_size=2048)
  cfg=dict(repo='sample/local',protocol=9,version='1.0.0-rc.8',key=b(priv.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)))
  payload=b'local sample'
  m=dict(version='1.0.0',repo=cfg['repo'],notes='升级测试',minProtocol=9,windows=dict(size=len(payload),sha256=b(hashlib.sha256(payload).digest())))
  def envelope():
   data=json.dumps(m).encode()
   return json.dumps(dict(data=b(data),signature=b(priv.sign(data,padding.PKCS1v15(),hashes.SHA256())))).encode()
  raw=envelope()
  self.assertEqual(updater.verify(raw,cfg,'1.0.0'),m)
  bad=json.loads(raw);bad['data']=b(b'{}')
  with self.assertRaises(InvalidSignature):updater.verify(json.dumps(bad),cfg,'1.0.0')
  self.assertTrue(updater.rank('1.0.0')>updater.rank('1.0.0-rc.12')>updater.rank('1.0.0-beta.200'))
  with patch.object(updater,'read',side_effect=[b'[{"tag_name":"v1.0.0","draft":false,"prerelease":false}]',raw]):
   self.assertEqual(updater.check(False,cfg)[1],m)
  fallback=b'[{"tag_name":"v1.0.0","draft":false,"prerelease":false}]'
  with patch.object(updater,'read',side_effect=[OSError('rate limit'),fallback,raw]) as calls:
   self.assertEqual(updater.check(False,cfg)[1],m)
   self.assertEqual(calls.call_args_list[1].args[0],'https://raw.githubusercontent.com/sample/local/main/updates/channels.json')
  with patch.object(updater,'read',side_effect=[OSError('rate limit'),fallback,json.dumps(bad)]) as calls:
   with self.assertRaises(InvalidSignature):updater.check(True,cfg)
   self.assertEqual(calls.call_count,3)
  with patch.object(updater,'read',side_effect=[OSError('rate limit'),b'[{"tag_name":"v2.0.0-beta.1","draft":false,"prerelease":true}]']):
   self.assertIsNone(updater.check(False,cfg)[1])
  with tempfile.TemporaryDirectory() as temp:
   with patch.object(updater,'read',return_value=payload):self.assertEqual(updater.download(m,Path(temp),cfg).read_bytes(),payload)
   with patch.object(updater,'read',return_value=payload[::-1]):
    with self.assertRaises(ValueError):updater.download(m,Path(temp),cfg)
   self.assertEqual((Path(temp)/'CodexLink-Setup.exe').read_bytes(),payload)
  self.assertIsNone(updater.check(False,dict(repo='',key=''))[1])
 def test_files(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp).resolve();(p/'安全目录').mkdir();(p/'.env').touch();(p/'credentials.txt').touch();(p/'file.txt').touch()
   self.assertEqual([x['name'] for x in folder_page(p,'',0)['items']],['安全目录','file.txt'])
   for x in ['../','..','D:/','//foo','.env']:
    with self.assertRaises(ValueError):folder_page(p,x,0)
   key='c'*20
   data=b'hello world'
   def m(op,**extra):return dict(key=key,op='upload'+op,**extra)
   r=Inbox(p);r.step(m('Begin',size=len(data),name='hello.txt',resume=True));r.step(m('Part',offset=0,data='aGVsbG8='))
   saved=r.resume_info();r=Inbox(p);a=r.resume(saved);self.assertEqual(a['offset'],5)
   self.assertEqual(a['checksum'],zlib.crc32(data[:5]))
   r.step(m('Part',offset=5,data=base64.b64encode(data[5:]).decode()))
   result=r.step(m('End',crc=zlib.crc32(data)))
   self.assertEqual(r.files[result['token']].read_bytes(),data)
 def test_question_alerts(self):
  r=WorkspaceRemote();events=[];r.emit=lambda op,**data:events.append(dict(op=op,**data));r.up=r.phone=object()
  r.current='opened';r.notify_approvals=True;r.row(dict(id='other',name='另一对话'))
  r.observe(r.up,False,dict(method='item/completed',params=dict(threadId='other',turnId='running',item=dict(type='agentMessage',id='q',questions=[dict(question='私有问题文本',options=['abc'])]))))
  r.pending_alerts()
  notices=[e for e in events if e['op']=='questionPreview']
  self.assertEqual(len(notices),1);self.assertNotIn('私有问题文本',str(notices))
  self.assertTrue(not any(e['op']=='question' for e in events))
  r.heartbeat();self.assertTrue(any(e['op']=='approvalLease' and notices[0]['id'] in e['live'] for e in events))
  r.observe(r.up,False,dict(method='turn/completed',params=dict(threadId='other',turn=dict(id='running'))))
  self.assertTrue(any(e['op']=='resolved' and e['id']==notices[0]['id'] for e in events))
 def test_results(self):
  async def runner():
   r=WorkspaceRemote();events=[];r.emit=lambda op,**data:events.append(dict(op=op,**data))
   r.current='t';r.row(dict(id='t',name='测试'))
   r.changes_for('t',[dict(path='dir/a.py',diff='+OK\n'*2000)]*25)
   self.assertEqual(sum(len(x['rows']) for x in events),25)
   d=events[0]['rows'][0]
   await r.extra(dict(op='diffPage',ref=d['ref'],tid='t',offset=1200))
   self.assertEqual(d['diff']+events[-1]['text'],'+OK\n'*2000)
   async def rpc(*a,**kw):return dict(data=[dict(items=[dict(type='agentMessage',text='测试消息')])])
   r.rpc=rpc
   await r.extra(dict(op='searchBody',q='消息',req=1));await r.lookup_task
   self.assertEqual(events[-1]['hits'][0]['id'],'t')
  asyncio.run(runner())
 def test_mobile(self):
  with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw:
   root=Path(tmp)
   with zipfile.ZipFile('mobile/CodexLink.apk') as z:
    for asset in ('index.html','markdown-it.min.js'):(root/asset).write_bytes(z.read('assets/'+asset))
   b=pw.chromium.launch(channel='msedge',headless=True)
   for width in (320,390,430):
    p=b.new_page(viewport=dict(width=width,height=790),has_touch=True,is_mobile=True,reduced_motion='reduce')
    errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.set_default_timeout(2400);p.set_default_navigation_timeout(30000)
    p.add_init_script("""window.out=[];window.id='pc-one';window.Phone={write:s=>out.push(JSON.parse(s)),loadLocal:k=>localStorage.getItem(k),saveLocal:(k,v)=>localStorage.setItem(k,v),target:()=>window.id,peerList:()=>'["cxl-pc-11111111|pc-one"]',previewBytes:()=>123,copyCode:()=>true}""")
    p.goto((root/'index.html').as_uri())
    def hit(name):p.locator('[data-a="'+name+'"]:visible').last.click()
    def shot(name):
     assert not errors,errors
     assert p.evaluate("Array.from(document.querySelectorAll('.body,.sheet,.panel,.phone')).every(v=>v.scrollWidth<=v.clientWidth+2)"),name
     if width==390:p.screenshot(path='acceptance/beta-'+name+'.png')
    def rx(op,**data):p.evaluate('s=>handle(s)',dict(op=op,**data))
    def load():
     rx('status',ready=True,version=9,computer='本地测试电脑',label='共享中',extras=True,companion='1.0.0',cacheScope='a',documentLinks=True,documentParts=True)
     rx('catalog',projects=[dict(id='p',name='示例项目',paths=['D:/Demo'])],models=[],roots=[])
     rx('threads',scope='',rows=[dict(id='t',title='整理项目文档',project='p',active=False)],more=False)
    hit('guideStart');shot('first');hit('close');load();hit('dash');hit('settings')
    self.assertLessEqual(p.locator('.settingsHome button').count(),9)
    hit('defaults');hit('project');hit('start:0')
    self.assertTrue(p.evaluate("modal==='defaults'&&view==='settings'"))
    hit('close')
    for x in ['reading','notices','storage','peers','about']:
     hit(x)
     if x=='reading':
      hit('textSize:18');hit('pref:reopen');hit('appearance:dark')
      self.assertTrue(p.evaluate("night&&!screenOptions.autoTheme&&screenOptions.size===18"))
      hit('appearance:auto');self.assertTrue(p.evaluate("screenOptions.autoTheme"))
     if x=='notices':hit('pref:quiet')
     shot(x);hit('close')
    hit('home');hit('open:0') if p.locator('[data-a="open:0"]').count() else p.locator('.resume').first.tap()
    def snap():rx('snapshot',tid='t',messages=[dict(text="### 修改摘要\n修复网络恢复问题\n\n"+chr(96)*3+"python\ndef ok():\n    return True\n"+chr(96)*3)])
    snap();p.locator('.compose textarea').fill('草稿内容');p.evaluate("saveState()")
    hit('plus');self.assertEqual(p.locator('.sheet button[data-a^=upload]').count(),3);self.assertFalse(p.locator('.sheet [data-a=new]').count());shot('attach');hit('close')
    hit('moremenu');self.assertFalse(p.locator('.sheet [data-a=prepareDelete]').count());shot('more');hit('find');p.fill('#findText','网络');hit('goMatch:0')
    hit('moremenu');hit('openTree');rx('tree',tid='t',rel='',page=0,items=[dict(folder=True,name='文档'),dict(name='更新说明.md',link='D:/demo/a.md',folder=False)]);shot('files');hit('close')
    rx('changes',tid='t',rows=[dict(path='src/main.py',diff='-old\n+new\n',ref='id',length=40,available=40)])
    hit('file:0');hit('diffMore');rx('diffPage',tid='t',ref='id',offset=10,text='+result = 42');assert 'result' in p.inner_text('.sheet');shot('diff');hit('close')
    p.reload();load();assert p.evaluate("out.at(-1).op")=='open';snap()
    self.assertEqual(p.input_value('.compose textarea'),'草稿内容')
    p.evaluate("window.id='pc-two'");load();self.assertEqual(p.evaluate('drafts.size'),0)
    assert not errors,errors
    p.close()
   b.close()
if __name__=='__main__':
 try:unittest.main(verbosity=2)
 except Exception:logging.exception('beta test');raise
