"""Discover the official package and its normal desktop windows."""
from ctypes import wintypes as wt
import ctypes as ct
import json, logging, os, subprocess
from pathlib import Path
import psutil
K=ct.WinDLL('kernel32',use_last_error=True)
U=ct.WinDLL('user32',use_last_error=True)
FAMILY='OpenAI.Codex_2p2nqsd0c76g0'
# Keep existing data in place, including device identity, when upgrading from 0.9.
BASE_DATA=Path(os.environ['LOCALAPPDATA'])
DATA=BASE_DATA/'CodexLink'
if (BASE_DATA/'CodexLinkTest').exists() and not DATA.exists():DATA=BASE_DATA/'CodexLinkTest'
BIND=DATA/'window-target.json'

def original():
    count, size = ct.c_uint32(), ct.c_uint32()
    query = K.GetPackagesByPackageFamily
    if query(FAMILY,ct.byref(count),None,ct.byref(size),None)!=122 or not count.value:
        raise RuntimeError('未找到微软商店版 Codex，请先安装并启动一次。')
    names=(ct.c_wchar_p * count.value)()
    buf=ct.create_unicode_buffer(size.value)
    if query(FAMILY,ct.byref(count),names,ct.byref(size),buf):
        raise RuntimeError('读取安装位置失败，请重试。')
    for name in sorted(names,reverse=True):
        buf=ct.create_unicode_buffer(4096)
        length=ct.c_uint32(len(buf))
        if K.GetPackagePathByFullName(name,ct.byref(length),buf): continue
        root=Path(buf.value)/'app'
        ui,cli=root/'ChatGPT.exe',root/'resources'/'codex.exe'
        if ui.is_file() and cli.is_file():
            return ui,cli,name.split('_')[1]
    raise RuntimeError('安装包内缺少桌面程序或会话服务。')


U.GetForegroundWindow.restype=wt.HWND
U.FindWindowW.restype=wt.HWND
U.FindWindowW.argtypes=[wt.LPCWSTR,wt.LPCWSTR]
U.ShowWindow.argtypes=[wt.HWND,ct.c_int]
U.SetForegroundWindow.argtypes=[wt.HWND]
U.GetWindowThreadProcessId.argtypes=[wt.HWND,ct.POINTER(wt.DWORD)]
U.IsWindowVisible.argtypes=[wt.HWND]
U.IsIconic.argtypes=[wt.HWND]
U.GetWindowTextLengthW.argtypes=[wt.HWND]
U.GetClassNameW.argtypes=[wt.HWND,wt.LPWSTR,ct.c_int]
U.GetWindow.argtypes=[wt.HWND,wt.UINT]
U.GetWindow.restype=wt.HWND
U.GetWindowRect.argtypes=[wt.HWND,ct.POINTER(wt.RECT)]
ENUM=ct.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
U.EnumWindows.argtypes=[ENUM,wt.LPARAM]

def owner(hwnd):
    p=wt.DWORD()
    U.GetWindowThreadProcessId(hwnd,ct.byref(p))
    return p.value

def companion_window(title):
    # A Windows tab proxy may have the same caption as the hidden tray window.
    matches=[]
    @ENUM
    def visit(hwnd,_):
        cls=ct.create_unicode_buffer(128)
        U.GetClassNameW(hwnd,cls,len(cls))
        if not cls.value.startswith('WindowsForms10.Window.'):return True
        text=ct.create_unicode_buffer(260)
        U.GetWindowTextW(wt.HWND(hwnd),text,len(text))
        if text.value==title:
            try:
                if psutil.Process(owner(hwnd)).name().casefold()=='codexlink.exe':matches.append(hwnd)
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
        return True
    U.EnumWindows(visit,0)
    return matches[0] if len(matches)==1 else None

def front(hwnd):
    if not hwnd:return False
    if U.IsIconic(hwnd):U.ShowWindow(hwnd,9)
    elif not U.IsWindowVisible(hwnd):U.ShowWindow(hwnd,5)
    if U.GetForegroundWindow()!=hwnd:U.SetForegroundWindow(hwnd)
    return hwnd==U.GetForegroundWindow()

def standard_processes(app):
    found={}
    for p in psutil.process_iter(['name']):
        if (p.info['name'] or '').casefold()!=app.name.casefold():continue
        try:
            if Path(p.exe())!=app:continue
            args=p.cmdline()[1:]
            if any(a.startswith(('--type=','--user-data-dir')) for a in args):continue
            found[p.pid]=int(p.create_time())
        except psutil.NoSuchProcess:continue
        except psutil.AccessDenied:raise RuntimeError('无法确认窗口身份，已取消启动。')
    return found

def lookup():
    app,_,version=original()
    processes=standard_processes(app)
    if not processes:return 'closed',None,version
    choices=[]
    @ENUM
    def visit(hwnd,_):
        pid=owner(hwnd)
        if pid not in processes or U.GetWindow(hwnd,4):return True
        cl=ct.create_unicode_buffer(128)
        U.GetClassNameW(hwnd,cl,128)
        if cl.value!='Chrome_WidgetWin_1' or not U.GetWindowTextLengthW(hwnd):return True
        rect=wt.RECT()
        if not U.GetWindowRect(hwnd,ct.byref(rect)):return True
        if rect.right-rect.left<300 and not U.IsIconic(hwnd):return True
        choices.append(dict(hwnd=hwnd,pid=pid,started=processes[pid]))
        return True
    U.EnumWindows(visit,0)
    try:prev=json.loads(BIND.read_text(encoding='utf8'))
    except (OSError,ValueError):prev={}
    if prev in choices:return 'existing',prev,version
    visible=[w for w in choices if U.IsWindowVisible(w['hwnd'])]
    if len(visible)==1:return 'existing',visible[0],version
    if len(choices)==1:return 'existing',choices[0],version
    if len(choices)>1:return 'ambiguous',None,version
    return 'waiting',None,version

def activate(target):
    h=target['hwnd']
    if owner(h)!=target['pid']:return False
    ok=front(h)
    if ok:
        try:BIND.write_text(json.dumps(target),encoding='utf8')
        except OSError:logging.warning('Could not remember window')
    logging.info('existing window pid=%d hwnd=%d foreground=%d matched=%s',target['pid'],h,U.GetForegroundWindow() or 0,ok)
    return ok

