import contextlib
LIMIT=64*1024*1024
from bridge import DATA, original, standard_processes
from workspaces import WorkspaceRemote
import re
import asyncio as aio
import ctypes as ct
import hashlib
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

def child_env():
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('_PYI_', 'TCL_', 'TK_')) and k.upper() not in ('PYTHONHOME','PYTHONPATH','CODEX_APP_SERVER_WS_URL','CODEX_ELECTRON_USER_DATA_PATH','CODEX_THREAD_ID','CODEX_INTERNAL_ORIGINATOR_OVERRIDE')}
    if 'CODEX_THREAD_ID' in os.environ or 'CODEX_MCP_PARENT_PID' in os.environ:
        for k in list(env):
            if k.startswith(('CODEX_MCP_','CODEX_APP_','CODEX_WINDOWS_','CODEX_TASK_')) or k in ('CODEX_CI','CODEX_TOOL_CALL_ID','CODEX_VERSION','CODEX_SESSION_ID','CODEX_PERMISSION_PROFILE','CODEX_SHELL'):
                env.pop(k,None)
    env['PYINSTALLER_RESET_ENVIRONMENT']='1'
    return env

def spawn(args,env,gui=False):
    return subprocess.Popen(args,cwd=DATA,env=env,stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        creationflags=0 if gui else subprocess.CREATE_NO_WINDOW)

def end_child(p):
    if p and p.poll() is None:
        try:
            p.terminate()
            p.wait(4)
        except (OSError,subprocess.TimeoutExpired):
            logging.warning('Unable to close test child pid %d',p.pid)

class Session:
    def __init__(self,events,remote):
        self.events=events
        self.remote=remote
        self.stop=threading.Event()
        self.server=self.gui=None
        self.secret=secrets.token_urlsafe(32)
        self.route='/'+secrets.token_hex(32)
        self.verified=set()
        self.project_reads={};self.project_tasks=set()
        self.remote.desktop_refresh=self.refresh_project
        self.remote.desktop_open=self.open_project
        self.observed=False
        self.home=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').resolve()
    async def open_project(self,path):
        # Use the installed desktop's native open-project route, never UI keystrokes.
        from directories import local
        root=await aio.to_thread(local,Path(path))
        if root==root.parent or not self.verified or not self.gui or self.gui.poll() is not None:return False
        ui=original()[0]
        if set(await aio.to_thread(standard_processes,ui))!={self.gui.pid}:return False
        if not self.verified or self.gui.poll() is not None:return False
        try:
            child=spawn([ui,'--open-project',str(root)],child_env(),True)
            logging.info('Desktop open-project handed off pid=%d',child.pid)
            return True
        except OSError:
            logging.warning('Desktop open-project unavailable');return False

    def refresh_project(self,pid):
        # Creation notifications can precede the create response. Allow an ordinary
        # desktop read first; only send a second invalidation if it missed the change.
        task=aio.create_task(self.check_project(pid,self.remote.up,tuple(self.verified)))
        self.project_tasks.add(task);task.add_done_callback(self.project_tasks.discard)

    async def check_project(self,pid,up,clients):
        try:
            await aio.sleep(.75)
            if not up or up is not self.remote.up:return
            missing=[c for c in clients if c in self.verified and pid not in self.project_reads.get(c,set())]
            if not missing:return
            result=await self.remote.rpc('project/read',projectId=pid)
            if up is not self.remote.up or result['project']['id']!=pid:return
            for c in missing:
                if c in self.verified and pid not in self.project_reads.get(c,set()):
                    await c.send(json.dumps(dict(method='project/changed',params=dict(projectId=pid,changeType='updated'))))
                    logging.info('Desktop project refresh requested after verified read')
        except Exception as e:logging.info('Desktop project refresh unavailable %s',type(e).__name__)

    def notify(self,*event):
        self.events.put(event)

    def connect(self):
        return connect(self.uri,proxy=None,additional_headers={'Authorization':'Bearer '+self.secret},
            open_timeout=3,close_timeout=1,max_size=LIMIT)

    async def handshake(self):
        for _ in range(65):
            if self.server.poll() is not None: raise RuntimeError('本地服务已退出，请确认 Codex 可正常运行。')
            if self.stop.is_set():return
            try:
                w=await self.connect()
                break
            except (OSError,TimeoutError):
                await aio.sleep(.15)
        else:raise RuntimeError('等待本地服务超时，请重新尝试。')
        async def request(n,method,params):
            await w.send(json.dumps(dict(id=n,method=method,params=params)))
            async for raw in w:
                msg=json.loads(raw)
                if msg.get('id')==n:
                    if 'error' in msg:raise RuntimeError('当前 Codex 版本无法完成连接校验。')
                    return msg['result']
            raise RuntimeError('服务连接中断。')
        try:
            async with aio.timeout(15):
                info=await request(1,'initialize',dict(clientInfo=dict(name='codex_link',version='1.0.0'),capabilities=dict(experimentalApi=True)))
                if Path(info['codexHome']).resolve()!=self.home:raise RuntimeError('会话目录与预期不一致，已停止。')
                await w.send(json.dumps(dict(method='initialized')))
                diag=await request(2,'server/diagnostics',{})
                if diag['process']['id']!=self.server.pid:raise RuntimeError('服务编号不匹配。')
                logging.info('Local controller verified server=%s',self.server.pid)
                projects=await request(3,'project/list',{})
                logging.info('Original project count=%d',len(projects['data']))
                if not isinstance(projects.get('data'),list):raise RuntimeError('原版 Codex 项目协议不兼容。')
                for method,params in [('thread/list',dict(limit=1,currentAccountOnly=False,modelProviders=[],archived=False,sortKey='recency_at')),('model/list',dict(limit=1))]:
                    page=await request(4 if method=='thread/list' else 5,method,params)
                    if not isinstance(page.get('data'),list):raise RuntimeError('当前 Codex 不支持所需的会话或模型接口，请检查版本。')
        finally:await w.close()

    async def relay(self,client):
        if not secrets.compare_digest(client.request.path.encode(),self.route.encode()) or 'Origin' in client.request.headers:
            await client.close(1008)
            return
        try:
            async with self.connect() as up:
                check='link-'+secrets.token_hex(16)
                init=None
                projects=set();reads=self.project_reads[client]=set()
                async def flow(src,dst,desktop):
                    nonlocal init
                    try:
                        async for raw in src:
                            msg=json.loads(raw)
                            if desktop and msg.get('method') in ('project/list','project/read'):projects.add(msg.get('id'))
                            if not desktop and msg.get('id') in projects and 'method' not in msg:
                                projects.discard(msg.get('id'))
                                result=msg.get('result') or {}
                                records=[result['project']] if result.get('project') else result.get('data',[])
                                reads.update(x['id'] for x in records if x.get('id'))
                                logging.info('Desktop project read count=%d',len(records))
                            try:
                                if self.remote.observe(up,desktop,msg):continue
                            except Exception as exc:logging.warning('Event skipped %s',type(exc).__name__)
                            if desktop and msg.get('method')=='initialize':
                                if msg.get('params',{}).get('clientInfo',{}).get('name')!='Codex Desktop':
                                    await client.close(1008)
                                    return
                                init=msg['id']
                            if not desktop and msg.get('id')==check:
                                pid=msg.get('result',{}).get('process',{}).get('id')
                                if pid==self.server.pid:
                                    self.verified.add(client)
                                    self.observed=True
                                    self.remote.connect_desktop(up,pid)
                                    logging.info('Codex Desktop verified server=%s',pid)
                                else:logging.warning('Desktop PID verification failed')
                                continue
                            await dst.send(raw)
                            if not desktop and init is not None and msg.get('id')==init and 'method' not in msg:
                                result=msg.get('result') or {}
                                if result.get('codexHome') and Path(result['codexHome']).resolve()==self.home:
                                    await up.send(json.dumps(dict(id=check,method='server/diagnostics',params={})))
                                init=None
                    except ConnectionClosed:pass
                    finally:await dst.close()
                try:await aio.gather(flow(client,up,True),flow(up,client,False))
                finally:self.remote.disconnect_desktop(up)
        except Exception as exc:logging.warning('Connection failed: %s',type(exc).__name__)
        finally:self.verified.discard(client);self.project_reads.pop(client,None)

    async def run(self):
        ui,exe,version=original()
        if standard_processes(ui):
            raise RuntimeError('普通窗口还在运行。')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            self.uri='ws://127.0.0.1:'+str(sock.getsockname()[1])
        env=child_env()
        self.server=spawn([exe,'app-server','--listen',self.uri,'--ws-auth','capability-token',
            '--ws-token-sha256',hashlib.sha256(self.secret.encode()).hexdigest()],env)
        try:
            await self.handshake()
            if standard_processes(ui):raise RuntimeError('普通窗口已启动，请从托盘退出后再试。')
            async with serve(self.relay,'127.0.0.1',0,max_size=LIMIT,close_timeout=1,open_timeout=5) as gate:
                env['CODEX_APP_SERVER_WS_URL']='ws://127.0.0.1:'+str(gate.sockets[0].getsockname()[1])+self.route
                self.gui=spawn([ui],env,True)
                logging.info('Original profile launch version=%s gui=%d server=%d',version,self.gui.pid,self.server.pid)
                old=None
                while self.gui.poll() is None:
                    status='shared' if self.verified else 'connecting'
                    if self.server.poll()!=None:status='offline'
                    if old!=status:
                        self.notify(status,self.gui.pid,self.server.pid)
                        old=status
                    await aio.sleep(.45)
                if not self.observed:raise RuntimeError('原版窗口未连入，请检查托盘。')
        finally:
            for task in self.project_tasks:task.cancel()
            self.remote.desktop_refresh=None;self.remote.desktop_open=None
            self.remote.disconnect_desktop(self.remote.up)
            end_child(self.server)
            logging.info('Original desktop exited, shared service stopped')

class Runtime:
    def __init__(self,events):
        self.events=events
        self.access_prompt=None
        self.remote=WorkspaceRemote(self.confirm_access)
        self.remote.unpair=self.unpair
        self.remote.on_model=lambda model:self.events.put(('model',model))
        self.net_id=''
        self.remote.project_listener=lambda p:self.events.put(('project',p))
        self.pause=threading.Event()
        self.resume=threading.Event()
        self.suspended=False
        self.proof=secrets.token_hex(32)
        self.pin=DATA/'trusted-phone.json'
        self.session=None
        self.auth=None
        self.stop=threading.Event()
        self.start=threading.Event()
        self.forget=threading.Event()
        self.enable=threading.Event()
        self.loop=None
        self.rejected=set()
        self.phoneName='';self.phone_id=None;self.trust_lock=threading.RLock()
        self.trust_epoch=0;self.revoke_failed=False
        self.remote.mobile_enabled=self.trusted_now
        self.remote.trust_epoch=lambda:self.trust_epoch
        from transfers import TransferJournal
        def scope_key():
            with self.trust_lock:
                if not self.phone_id or self.forget.is_set() or self.revoke_failed:return ''
                return hashlib.sha256((self.phone_id+':'+str(self.pin.stat().st_mtime_ns)).encode()).hexdigest()
        self.remote.journal=TransferJournal(DATA/'partial-uploads',scope_key)
        from relay_balance import RelayBalance
        def balance_owner():
            phone=self.phone_id
            if not phone or self.forget.is_set() or self.revoke_failed:return ''
            return hashlib.sha256(phone.encode()).hexdigest()
        self.remote.relay=RelayBalance(DATA/'relay-balance.dpapi',balance_owner)
        self.waiter=None

    @property
    def mobile_trust(self):
        # The verified network node id, not its display name, binds this opt-in.
        with self.trust_lock:
            try:
                record=json.loads(self.pin.read_text('utf8'));device=record['id']
                if isinstance(device,str) and device and record.get('fullAccessDevice')==device:return device
            except (OSError,ValueError,TypeError,KeyError):pass
            return None

    def trusted_now(self):
        with self.trust_lock:
            return bool(self.phone_id and not self.revoke_failed and not self.forget.is_set() and self.mobile_trust==self.phone_id)

    def save_pair(self,record):
        with self.trust_lock:
            tmp=self.pin.with_suffix('.'+secrets.token_hex(8)+'.tmp')
            try:
                with tmp.open('x',encoding='utf8') as f:
                    json.dump(record,f);f.flush();os.fsync(f.fileno())
                tmp.replace(self.pin)
            finally:tmp.unlink(missing_ok=True)

    def authorize(self,phone=None):
        with self.trust_lock:
            self.trust_epoch+=1
            if not phone:self.revoke_failed=True
            record=json.loads(self.pin.read_text('utf8'))
            if phone:
                if self.forget.is_set() or not self.remote.phone or self.remote.phone.is_closing() or phone!=self.phone_id or record['id']!=phone:
                    raise ValueError('device changed')
                record['fullAccessDevice']=phone
            else:record.pop('fullAccessDevice',None)
            self.save_pair(record);self.revoke_failed=False

    def unpair(self):
        with self.trust_lock:
            self.trust_epoch+=1;self.revoke_failed=True
            if self.pin.exists():
                self.rejected.add(json.loads(self.pin.read_text('utf8'))['id'])
                self.pin.unlink()
            self.phone_id=None;self.forget.set();self.revoke_failed=False
            try:self.remote.relay.clear()
            except OSError:logging.warning('Could not remove local balance settings')

    async def confirm_access(self,label,text):
        # Do not depend on a visible WebView or its JS polling timer.
        phone=self.remote.phone
        if not self.access_prompt or not phone or phone.is_closing():return False
        logging.info('full access: requesting local confirmation')
        try:
            accepted=await aio.wait_for(aio.to_thread(self.access_prompt,label,text),26)
            if accepted is None:raise TimeoutError
            valid=phone is self.remote.phone and not phone.is_closing() and not self.stop.is_set()
            logging.info('full access: %s','approved' if valid and accepted else 'denied or timed out')
            return valid and accepted
        except TimeoutError:
            logging.info('full access: confirmation expired')
            if self.remote.phone is phone:
                from workspaces import Notice
                raise Notice('电脑确认已超时，本次未发送。请核对后重新发送。')
            return False
        except Exception as exc:
            logging.warning('full access: unavailable %s',type(exc).__name__);return False

    async def pairing(self,r,w):
        try:
            line=await aio.wait_for(r.readline(),6)
            key,device,name=json.loads(line)
            if not secrets.compare_digest(key,self.proof):return
            if not device or device in self.rejected or not re.fullmatch('cxl-phone-[a-f0-9]{8}',name):return
            if self.waiter or self.suspended or self.forget.is_set():return
            if self.pin.exists():
                if json.loads(self.pin.read_text('utf8')).get('id')!=device:return
            else:
                decision=threading.Event()
                self.waiter=decision
                try:
                    self.events.put(('confirm',name,decision))
                    for _ in range(320):
                        if decision.is_set():break
                        await aio.sleep(.12)
                    if not getattr(decision,'agreed',False):
                        self.rejected.add(device);return
                    if self.forget.is_set():return
                    self.save_pair(dict(id=device,name=name))
                finally:self.waiter=None
            with self.trust_lock:
                if self.forget.is_set() or device in self.rejected:return
                self.phoneName=name;self.phone_id=device
            # The minimized WebView may not drain its queue until much later.
            self.events.put(('phone',name,time.strftime('%m-%d %H:%M'),time.monotonic()))
            logging.info('Trusted phone connected %s',name)
            await self.remote.serve(r,w)
        except Exception as e:logging.info('Phone disconnected: %s',type(e).__name__)
        finally:
            if self.remote.phone is None and self.phoneName:
                self.phoneName='';self.phone_id=None
                self.events.put(('phone',''))
            w.close()

    async def network(self):
        root=DATA/'net'
        root.mkdir(parents=True,exist_ok=True)
        exe=Path(__file__).parent/'mobile'/'linknet.exe'
        async with await aio.start_server(self.pairing,'127.0.0.1',0,limit=65536) as gateway:
            p=await aio.create_subprocess_exec(str(exe),str(root),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=child_env(),creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                p.stdin.write((str(gateway.sockets[0].getsockname()[1])+' '+self.proof+'\n').encode())
                await p.stdin.drain()
                while True:
                    raw=await p.stdout.readline()
                    if not raw:break
                    event,_,arg=raw.decode().strip().partition(' ')
                    if event=='auth' and arg.startswith('https://login.tailscale.com/a/'):
                        if self.auth!=arg:
                            self.auth=arg
                            self.events.put(('auth',arg))
                    if event=='signedOut':
                        self.auth=None;self.pause.set();self.events.put(('signedOut',))
                    if event=='logoutError':self.pause.set();self.events.put(('logoutError',))
                    if event=='online':
                        self.auth=None;self.net_id=arg[-8:];delay=2
                        self.events.put(('online',arg));logging.info('Private network ready')
            finally:
                p.stdin.close()
                try:await aio.wait_for(p.wait(),5)
                except TimeoutError:p.terminate()
    async def main(self):
        net=None
        work=None
        retry=0;delay=2;previous_trust=False
        try:
            while not self.stop.is_set():
                if self.remote.relay.changed.is_set():
                    self.remote.relay.changed.clear();self.remote.reset_quota()
                    if self.remote.catalogued:self.remote.emit('quotaReset')
                if self.pause.is_set():
                    self.pause.clear();self.suspended=True
                    if self.remote.phone:self.remote.phone.close()
                    if net and not net.done():
                        net.cancel()
                        with contextlib.suppress(aio.CancelledError):await net
                    net=None;retry=0;self.events.put(('paused',))
                if self.resume.is_set():
                    self.resume.clear();self.suspended=False;self.enable.set()
                if retry and time.monotonic()>=retry and not self.suspended:
                    retry=0;self.enable.set()
                if self.enable.is_set() and not self.suspended:
                    self.enable.clear()
                    if not net or net.done():net=aio.create_task(self.network())
                if self.forget.is_set():
                    self.forget.clear();self.remote.receipts.clear();self.remote.clear_permit()
                    self.remote.inbox.cancel()
                    for k,v in list(self.remote.partials.items()):self.remote.expire_upload(k,v[0])
                    if self.remote.phone:self.remote.phone.close()
                    self.events.put(('phone',''))
                trusted=self.remote.mobile_enabled()
                if trusted!=previous_trust:
                    previous_trust=trusted
                    if not trusted:
                        self.remote.challenge=None
                        if self.remote.permit and self.remote.permit[3]:self.remote.clear_permit()
                    if self.remote.phone:self.remote.emit('accessMode',mobileAccess=trusted)
                if net and net.done():
                    logging.warning('Network unavailable %s',type(net.exception()).__name__)
                    self.events.put(('offlineNet',));net=None
                    retry=time.monotonic()+delay;delay=min(30,delay*2)
                if self.start.is_set() and not work:
                    self.start.clear()
                    self.session=Session(self.events,self.remote)
                    work=aio.create_task(self.session.run())
                if work and work.done():
                    error=work.exception()
                    if error:logging.warning('Desktop launch failure %s',type(error).__name__)
                    work=None;self.session=None;self.events.put(('ended',bool(error)))
                await aio.sleep(.2)
        finally:
            if net and not net.done():
                net.cancel()
                with contextlib.suppress(aio.CancelledError):await net
    def worker(self):
        try:aio.run(self.main())
        except Exception as e:logging.error('Runtime error %s',type(e).__name__);self.events.put(('failure',))
