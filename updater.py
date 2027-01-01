"""Read-only discovery, explicit signed install, fixed release asset names."""
import base64, hashlib, json, logging, os, re, subprocess, sys, threading, urllib.request
from pathlib import Path
from urllib.parse import urlparse
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding

CONFIG=json.loads(Path(__file__).with_name('release-config.json').read_text('utf8'))
def rank(v):
    m=re.fullmatch(r'(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?:-(beta|rc)\.(\d{1,3}))?',v)
    if not m:raise ValueError('version')
    return (*map(int,m.groups()[:3]),{'beta':0,'rc':1,None:2}[m[4]],int(m[5] or 0))
def verify(raw,config,version):
    envelope=json.loads(raw)
    decode=lambda s:base64.b64decode(s,validate=True)
    key=serialization.load_der_public_key(decode(config['key']))
    payload=decode(envelope['data'])
    key.verify(decode(envelope['signature']),payload,padding.PKCS1v15(),hashes.SHA256())
    data=json.loads(payload)
    if data['repo']!=config['repo'] or data['version']!=version or rank(version)<=rank(config['version']):raise ValueError('channel')
    if len(data['notes'])>4000 or type(data['minProtocol'])!=int:raise ValueError('manifest')
    return data
def read(url,max_bytes):
    req=urllib.request.Request(url,headers={'User-Agent':'CodexLink-Windows'})
    with urllib.request.urlopen(req,timeout=18) as resp:
        if urlparse(resp.url).scheme!='https':raise ValueError('https')
        data=resp.read(max_bytes+1)
        if len(data)>max_bytes:raise ValueError('length')
        return data
def check(beta=False,config=CONFIG):
    repo=config['repo']
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+',repo) or not config['key']:
        return '发布仓库或签名公钥尚未配置。',None
    choices=[]
    try:
        tags=json.loads(read('https://api.github.com/repos/'+repo+'/releases?per_page=30',4194304))
    except (OSError, json.JSONDecodeError):
        # Discovery only. Never retry failed signature or package checks via another source.
        tags=json.loads(read('https://raw.githubusercontent.com/'+repo+'/main/updates/channels.json',65536))
    for t in tags:
        if t['draft'] or (not beta and t['prerelease']) or not t['tag_name'].startswith('v'):continue
        v=t['tag_name'][1:]
        try:n=rank(v)
        except ValueError:continue
        if beta or '-' not in v:choices.append((n,v))
    if not choices:return '这个渠道还没有可用版本。',None
    n,v=max(choices)
    if n<=rank(config['version']):return '当前渠道暂无更新。',None
    base='https://github.com/'+repo+'/releases/download/v'+v+'/'
    data=verify(read(base+'release.json',131072),config,v)
    if data['minProtocol']>config['protocol']:return '请先升级双端协议，暂不支持单端更新。',None
    return '发现新版本 '+v+' · '+data['notes'],data
def download(data,dest,config=CONFIG):
    asset=data['windows'];size=asset['size']
    if type(size)!=int or not 0<size<160<<20:raise ValueError('size')
    raw=read('https://github.com/'+config['repo']+'/releases/download/v'+data['version']+'/CodexLink-Setup.exe',size)
    if len(raw)!=size or hashlib.sha256(raw).digest()!=base64.b64decode(asset['sha256'],validate=True):raise ValueError('digest')
    dest.mkdir(parents=True,exist_ok=True)
    path=dest/'CodexLink-Setup.exe'
    tmp=path.with_suffix('.download')
    tmp.write_bytes(raw);tmp.replace(path)
    return path
class Updates:
    def __init__(self,root):
        self.root=root;self.file=root/'preferences.json';self.busy=False;self.release=None;self.message='可手动检查 GitHub Releases'
        try:self.prefs=json.loads(self.file.read_text('utf8'))
        except (OSError,ValueError):self.prefs={}
    def save(self):
        tmp=self.file.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.prefs),'utf8');tmp.replace(self.file)
    def run(self,panel,auto=False,install=False):
        if self.busy:return
        self.busy=True;previous=self.release;self.message='正在校验安装包…' if install else '正在检查更新…'
        def work():
            try:
                msg,data=check(bool(self.prefs.get('beta')))
                if data and auto and data['version']==self.prefs.get('skip'):msg,data='已忽略这个版本。',None
                self.message,self.release=msg,data
                if install and data and data==previous:
                    path=download(data,self.root/'updates')
                    if panel.rt.session or panel.mode!='normal' or panel.armed:
                        self.message='安装包已校验，请结束共享并稍后重试。';return
                    subprocess.Popen([str(path),'--update',str(os.getpid())],cwd=str(path.parent),creationflags=subprocess.CREATE_NO_WINDOW)
                    panel.events.put(('installReady',))
            except Exception as exc:
                logging.warning('Update check: %s',type(exc).__name__)
                self.message='网络、版本或签名校验失败，未安装。可稍后重试。';self.release=None
            finally:self.busy=False
        threading.Thread(target=work,daemon=True).start()
