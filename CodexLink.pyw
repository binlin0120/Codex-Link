import ctypes as ct,json,logging,os,queue,socket,sys,threading,time,winreg
from pathlib import Path
from logging.handlers import RotatingFileHandler
from bridge import DATA,K,U,wt,front,lookup,activate,companion_window
from shared import Runtime
import webview
from updater import Updates,CONFIG
TITLE='Codex Link'
BASE=Path(__file__).parent
CHECK='--check-build' in sys.argv
SETTINGS=DATA/'panel093.json'
RUN=r'Software\Microsoft\Windows\CurrentVersion\Run'

def ask(title,question):
    return U.MessageBoxW(None,question,title,0x10000|0x100|0x24)==6

def confirm_full(label,text):
    question='项目或对话：'+label[:80]+'\n\n'+text[:450]+'\n\n允许访问工作区外的文件和网络，权限可能延续到后续轮次。确认批准？\n25 秒内未确认将拒绝。'
    result=U.MessageBoxTimeoutW(None,question,'手机请求完全访问',0x40000|0x10000|0x100|0x24,0,25000)
    return None if result==32000 else result==6

INBOX=DATA/'inbox.json'

def autostart(enabled=None):
    command='"'+sys.executable+'"'
    if not getattr(sys,'frozen',False):command+=' "'+str(Path(__file__).resolve())+'"'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN,0,winreg.KEY_READ|(winreg.KEY_SET_VALUE if enabled is not None else 0)) as key:
        try:old=winreg.QueryValueEx(key,'CodexLinkCompanion')[0]
        except FileNotFoundError:old=None
        if enabled is None:return old==command
        if enabled:winreg.SetValueEx(key,'CodexLinkCompanion',0,winreg.REG_SZ,command)
        elif old==command:winreg.DeleteValue(key,'CodexLinkCompanion')

class Panel:
    def __init__(self):
        self.events=queue.Queue();self.rt=Runtime(self.events);self.mode='normal';self.net='未启动';self.phone='';self.since=0
        self.projects=[];self.note='只允许已配对的手机查看和控制对话。';self.armed=0;self.tray=None;self.tray_timer=None;self.tray_pending=False
        self.settings=[False,False,False,False];self.started=False
        try:
            values=json.loads(SETTINGS.read_text('utf8'))
            if len(values)==4 and all(type(v)==bool for v in values):self.settings=values
        except (ValueError,OSError,TypeError):pass
        self.settings[1]=autostart();self.rt.access_prompt=confirm_full
        self.default_inbox=self.rt.remote.inbox_root
        self.updates=Updates(DATA);self.updates.prefs.setdefault("beta","-" in CONFIG["version"])
        self.last_seen=self.updates.prefs.get('lastSeen','');self.phoneModel=self.updates.prefs.get('model','')
        if INBOX.exists():
            try:
                from directories import local
                self.rt.remote.inbox_root=local(json.loads(INBOX.read_text('utf8'))['path'])
            except Exception:self.note='接收目录不可用，已恢复默认目录。'
    def update_action(self,a):
        u=self.updates
        if a in ('autoCheck','beta','autoShare','skip','later'):
            if a=='skip' and u.release:u.prefs['skip']=u.release['version']
            if a in ('skip','later','beta'):u.release=None;u.message='可随时重新检查更新'
            if a not in ('skip','later'):u.prefs[a]=not u.prefs.get(a)
            u.save()
        if a=='check':u.run(self)
        if a=='install' and u.release:
            if self.mode!='normal' or self.armed or self.rt.session:self.note='请先结束任务并退出共享 Codex，再更新伴侣。'
            elif ask('更新 Codex Link','下载并校验 '+u.release['version']+'，确认后退出伴侣并安装？'):u.run(self,install=True)
        if a=='diag':
            report={'app':CONFIG['version'],'protocol':9,'mode':self.mode,'paired':self.rt.pin.is_file(),'phoneOnline':bool(self.phone),'network':self.net,'autoStart':autostart(),'time':time.strftime('%Y-%m-%d %H:%M:%S')}
            path=DATA/'diagnostics.json';path.write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
            self.note='已生成脱敏诊断报告。';os.startfile(str(path))
        if a=='reconnect':
            self.rt.pause.set();self.rt.resume.set();self.net='重新连接中'
        if a=='rePair':
            if self.rt.pin.exists():self.note='请先取消当前配对。';return
            self.rt.rejected.clear();self.connect();self.note='请在手机上重新选择本机并核对编号。'
        if a=='logout':
            if ask('退出网络账号','断开手机并退出本机 Tailscale 账号？这不会撤销已有的配对。'):
                root=DATA/'net';root.mkdir(exist_ok=True);(root/'signout.request').touch()
                self.rt.pause.set();self.rt.resume.set();self.net='正在退出'
        if a=='exit':
            if self.rt.session or self.mode!='normal':
                self.note='请先保存任务并从托盘退出共享的 Codex，再退出伴侣。';window.show()
            else:window.destroy()
    def connect(self):
        if self.rt.auth:os.startfile(self.rt.auth);return
        self.net='连接中';self.rt.resume.set()
    def launch(self):
        if self.mode=='normal' and lookup()[0]=='closed':
            self.tray_pending=self.settings[0]
            self.armed=0;self.mode='connecting';self.connect();self.rt.start.set()
    def minimize_on_share(self,*_):
        # Native UI timer: a hidden/background WebView can suspend its JS polls.
        if not self.tray_pending or not self.settings[0]:return
        session=self.rt.session
        if not session or not session.verified:return
        try:
            if self.tray and self.tray.Visible:
                window.native.Hide()
                if window.native.Visible:return
                target='tray'
            else:
                window.minimize();target='taskbar'
            self.tray_pending=False
            logging.info('panel: auto minimized to %s after verified share',target)
        except Exception as e:
            self.tray_pending=False
            logging.warning('panel: auto minimize failed %s',type(e).__name__)
    def tick(self):
        while not self.events.empty():
            ev=self.events.get_nowait();kind=ev[0]
            if kind=='confirm':
                decision=ev[2];decision.agreed=ask('确认手机编号','核对手机编号 '+ev[1][-8:]+'。配对后可查看对话及图像、传入文件、发起任务、压缩上下文和处理普通审批。仅允许自己的设备。');decision.set()
            elif kind=='auth':self.net='请登录';os.startfile(ev[1])
            elif kind=='online':self.net='已就绪'
            elif kind=='signedOut':self.note='已退出网络账号。点击连接手机重新登录。'
            elif kind=='logoutError':self.note='网络退出失败，请检查网络后重试。'
            elif kind=='installReady':self.update_action('exit')
            elif kind=='model':
                self.phoneModel=ev[1];self.updates.prefs['model']=ev[1];self.updates.save()
            elif kind=='offlineNet':self.net='重新连接中'
            elif kind=='paused':self.net='已暂停'
            elif kind=='project':self.projects.append(ev[1])
            elif kind=='phone':
                self.phone=ev[1];self.since=ev[3] if self.phone else 0
                if self.phone:
                    self.last_seen=ev[2];self.updates.prefs['lastSeen']=self.last_seen;self.updates.save()
            elif kind in ('shared','connecting','offline'):
                self.mode=kind
                if kind=='shared' and not self.tray_timer:self.minimize_on_share()
            elif kind=='ended':
                self.tray_pending=False;self.mode='normal';window.show()
                if ev[1]:self.note='未确认共享握手，请先从托盘退出原版 Codex。'
            elif kind=='failure':self.note='共享线程已停止，请重新打开面板。'
    def state(self,a):
        try:current,target,ver=lookup()
        except Exception:current,target,ver='unknown',None,'未识别'
        if not CHECK:
            self.tick()
            if not self.started:
                self.started=True
                if self.updates.prefs.get('autoCheck'):self.updates.run(self,auto=True)
                if ('--share-if-closed' in sys.argv or self.updates.prefs.get('autoShare')) and current=='closed':self.launch()
                elif '--connect' in sys.argv or self.settings[2]:self.connect()
            if self.armed and time.monotonic()>self.armed:self.armed=0
            if self.armed and current=='closed':self.launch()
            if a in ('autoShare','autoCheck','check','skip','beta','later','install','logout','rePair','exit','reconnect','diag'):self.update_action(a)
            if a=='launch':
                if self.mode in ('shared','offline'):
                    if target:activate(target)
                elif self.mode=='normal':
                    if current=='closed':self.launch()
                    elif current=='unknown':self.note='未找到兼容的原版 Codex。请安装并登录微软商店版后重试。'
                    elif current!='unknown':self.armed=0 if self.armed else time.monotonic()+240
            elif a in ('network','pair'):
                if a=='network' and self.net in ('已就绪','连接中','重新连接中'):self.rt.pause.set()
                else:self.connect()
            elif a in ('mobileTrust','forget'):
                try:
                    if a=='forget':
                        if ask('取消配对','断开手机并移除长期授权？重新配对请点击「重新配对」。'):
                            self.rt.unpair();self.phoneModel='';self.updates.prefs.pop('model',None);self.updates.save();self.note='已取消配对及手机授权。'
                    elif self.rt.mobile_trust:
                        self.rt.authorize();self.note='已撤销手机长期授权。'
                    elif self.rt.phone_id:
                        phone=self.rt.phone_id
                        if ask('长期授权已配对手机','信任手机 '+self.rt.phoneName[-8:]+'？该手机可在完全访问对话中直接发送任务，也可通过锁屏验证开启完全访问，包括工作区外文件和网络。重启和重连后仍有效，直到撤销或取消配对。仅限本人控制的设备。'):
                            self.rt.authorize(phone);self.note='已长期授权当前手机。'
                    else:self.note='请先连接手机。'
                except (OSError,ValueError,TypeError,KeyError):self.note='未能保存变更，请检查配对和磁盘权限后重试，重启前请确认授权状态。'
            elif a in ('toggle:0','toggle:1','toggle:2','theme'):
                i=3 if a=='theme' else int(a[-1]);new=not self.settings[i]
                if i==1:autostart(new)
                self.settings[i]=new;SETTINGS.write_text(json.dumps(self.settings),'utf8')
                if i==0:
                    self.tray_pending=new and self.mode in ('connecting','shared')
                    if not self.tray_timer:self.minimize_on_share()
            elif a in ('chooseInbox','resetInbox'):
                from directories import local
                dest=self.default_inbox
                if a=='chooseInbox':
                    chosen=window.create_file_dialog(webview.FileDialog.FOLDER)
                    dest=Path(chosen[0]) if chosen else None
                if dest:
                    try:
                        dest.mkdir(parents=True,exist_ok=True);dest=local(dest)
                        if dest.parent==dest:raise ValueError()
                        tmp=INBOX.with_suffix('.tmp');tmp.write_text(json.dumps({'path':str(dest)}),'utf8');tmp.replace(INBOX)
                        self.rt.remote.inbox_root=dest;self.note='无项目的附件将保存到所选文件夹。'
                    except (OSError,ValueError):self.note='接收路径不可用，请选择本地文件夹。'
            elif a=='inbox':
                folder=self.rt.remote.inbox_root;folder.mkdir(parents=True,exist_ok=True)
                if folder.resolve()==folder:os.startfile(folder)
            elif a.startswith('project:') and a[8:].isdigit():
                folder=Path(self.projects[int(a[8:])]['paths'][0]);
                from directories import local
                os.startfile(local(folder))
        state,action={'shared':('Windows · Codex 正在共享','回到 Codex'),'connecting':('正在连接原版 Codex…','启动中…'),'offline':('共享服务已断开','回到 Codex')}.get(self.mode,('请从托盘退出 Codex，随后将自动共享启动。','取消等待') if self.armed else ('保留电脑上原有的项目和账号','共享启动 Codex') if current=='closed' else ('当前 Codex 窗口尚未接入此面板','退出原版后共享启动'))
        name=''
        try:name=json.loads(self.rt.pin.read_text('utf8'))['name'][-8:]
        except (OSError,ValueError,KeyError):pass
        seconds=int(time.monotonic()-self.since) if self.phone else 0
        if self.tray:self.tray.Text='Codex Link · '+('已连接' if self.phone else self.net)
        u=self.updates
        health=' · '.join(['未找到原版 Codex' if current=='unknown' else 'Codex 已检测',
             '共享已连接' if self.mode=='shared' else '共享待启动',
             '网络已就绪' if self.rt.net_id else '网络待连接', '已配对' if name else '待配对'])
        return dict(health=health,deviceName=getattr(getattr(self.rt,'remote',None),'device_name','') if self.phone else '',peerName=self.phoneModel,peerSeen=self.last_seen,node=self.rt.net_id,unknown=current=='unknown',appVersion=CONFIG['version'],update=u.message,available=bool(u.release),checking=u.busy,prefs=u.prefs,mobileTrust=bool(self.rt.mobile_trust),inbox=str(self.rt.remote.inbox_root),settings=self.settings,pc=socket.gethostname(),version='Codex '+ver,online=bool(self.phone),net=self.net,running=self.net in ('已就绪','连接中','重新连接中'),state=state,action=action,duration=('%02d:%02d:%02d'%(seconds//3600,seconds//60%60,seconds%60)) if self.phone else '—',phone=name,projects=[p['name'] for p in self.projects],note=self.note)

class API:
    def balance_settings(self):
        try:return panel.rt.remote.relay.settings()
        except Exception:return {'invalid':True}

    def balance_save(self,form):
        from relay_balance import Invalid
        try:
            if form.get('mode')=='off':
                panel.rt.remote.relay.clear()
                return dict(ok=True,text='已关闭并清除这台电脑上的余额设置。')
            value=panel.rt.remote.relay.save(form)
            return dict(ok=True,text='已保存，余额 '+value)
        except Invalid as e:return dict(ok=False,text=str(e))
        except Exception:return dict(ok=False,text='查询或保存失败，请检查网络、接口和返回格式。原设置未更改。')

    def update(self,action=''):
        try:return panel.state(action)
        except Exception as e:logging.warning('panel: %s',type(e).__name__);return panel.state('')

def loaded():
    try:
        import System.Windows.Forms as Forms
        from System.Drawing import Icon
        from System import Action
        def setup():
            icon=Icon(str(BASE/'link09.ico'));window.native.Icon=icon
            if not CHECK:
                tray=Forms.NotifyIcon();tray.Icon=icon;tray.Text=TITLE
                def show(*_):
                    panel.tray_pending=False
                    window.native.Show()
                    if window.native.WindowState==Forms.FormWindowState.Minimized:
                        window.native.WindowState=Forms.FormWindowState.Normal
                    window.native.Activate()
                menu=Forms.ContextMenuStrip()
                for title,action in [('显示伴侣','show'),('暂停手机连接','pause'),('恢复手机连接','resume'),('重新连接','reconnect'),('检查更新','check'),('退出伴侣','exit')]:
                    def clicked(sender,event,action=action):
                        if action=='show':show()
                        elif action=='pause':panel.rt.pause.set()
                        elif action=='resume':panel.rt.resume.set()
                        elif action=='check':show();panel.updates.run(panel)
                        elif action=='exit':panel.update_action('exit')
                        else:panel.update_action(action)
                    item=menu.Items.Add(title);item.Click+=clicked
                tray.ContextMenuStrip=menu;panel.menu=menu
                tray.DoubleClick+=show;tray.Visible=True;panel.tray=tray
                timer=Forms.Timer();timer.Interval=250;timer.Tick+=panel.minimize_on_share
                timer.Start();panel.tray_timer=timer
        window.native.Invoke(Action(setup))
        if CHECK:
            for _ in range(50):
                if window.evaluate_js('document.querySelectorAll(".wcard").length')==2:
                    panel.passed=True;break
                time.sleep(.1)
    except Exception:logging.exception('panel check')
    finally:
        if CHECK:window.destroy()

def closing():
    if not CHECK and (panel.rt.session or panel.mode=='connecting'):
        threading.Thread(target=window.hide if panel.tray else window.minimize,daemon=True).start();return False
    panel.rt.stop.set()
    if panel.tray_timer:panel.tray_timer.Stop();panel.tray_timer.Dispose()
    if panel.tray:panel.tray.Visible=False;panel.tray.Dispose()

def main():
    global panel,window
    if getattr(sys,'frozen',False):K.SetDllDirectoryW(None)
    if not CHECK:
        K.CreateMutexW.restype=wt.HANDLE
        mutex=K.CreateMutexW(None,False,r'Local\CodexLinkOriginalWindowV3')
        if not mutex:raise ct.WinError(ct.get_last_error())
        if ct.get_last_error()==183:front(companion_window(TITLE));return
        DATA.mkdir(exist_ok=True,parents=True)
        logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s',handlers=[RotatingFileHandler(DATA/'launch.log',maxBytes=150000,backupCount=1,encoding='utf8')]);logging.getLogger('websockets').setLevel(logging.CRITICAL)
    assert (BASE/'mobile'/'linknet.exe').is_file()
    panel=Panel();panel.passed=False
    window=webview.create_window(TITLE,html=(BASE/'panel.html').read_text('utf8'),js_api=API(),width=895,height=804,min_size=(754,620),hidden=CHECK)
    window.events.loaded+=loaded;window.events.closing+=closing
    if not CHECK:threading.Thread(target=panel.rt.worker,daemon=False).start()
    try:webview.start(gui='edgechromium',private_mode=True)
    finally:panel.rt.stop.set()
    if CHECK and not panel.passed:raise RuntimeError('WebView2 self test failed')
if __name__=='__main__':
    try:main()
    except Exception:
        logging.exception('startup failed')
        if not CHECK:U.MessageBoxW(None,'启动失败，请查看本地日志。',TITLE,16)
        sys.exit(2)
