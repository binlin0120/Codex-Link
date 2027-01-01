"""Trusted per-thread state for the paired mobile client. No phone-supplied paths or policy rules."""
import asyncio as aio
import logging, os, secrets, time
from pathlib import Path
from directories import local

class Notice(Exception):pass


def clean_path(path):
    return str(path).removeprefix(chr(92)*2+'?'+chr(92))

def key(path):
    return os.path.normcase(os.path.normpath(clean_path(path)))


class Controls:
    def report_policy(self,tid,sandbox):
        if not tid or not isinstance(sandbox,dict):return
        self.policy_versions[tid]=self.policy_versions.get(tid,0)+1
        mode={'dangerFullAccess':'full','workspaceWrite':'default','readOnly':'read'}.get(sandbox.get('type'))
        if len(self.observed_policy)>1024:self.observed_policy.clear();self.policy_versions.clear()
        if mode!='full' and self.observed_policy.get(tid)=='full' and self.permit and self.permit[0][0]==tid:self.clear_permit()
        self.observed_policy[tid]=mode
        if self.phone and tid==self.current:self.emit('policy',tid=tid,reported=mode)

    def track_policy(self,desktop,msg):
        method=msg.get('method');p=msg.get('params') or {};rid=msg.get('id')
        if desktop and method in ('thread/start','thread/resume','thread/settings/update','turn/start') and rid is not None:
            if len(self.policy_calls)>256:self.policy_calls.clear()
            tid=p.get('threadId')
            # A successful start is not evidence of the effective permission. A settings
            # event may also arrive before its RPC response; never overwrite that event.
            requested=(p.get('sandboxPolicy') or {}).get('type')
            known={'read':'readOnly','default':'workspaceWrite','full':'dangerFullAccess'}.get(self.observed_policy.get(tid))
            changed=bool(p.get('sandbox') or p.get('permissions') or (p.get('sandboxPolicy') and requested!=known))
            self.policy_calls[rid]=(tid,changed)
            if changed and tid and self.observed_policy.get(tid)=='full':self.report_policy(tid,{})
        elif not desktop and not method and rid in self.policy_calls:
            tid,requested=self.policy_calls.pop(rid);result=msg.get('result') or {}
            if 'error' not in msg and (result.get('turn') or {}).get('status')!='failed':
                target=(result.get('thread') or {}).get('id') or tid
                if isinstance(result.get('sandbox'),dict):self.report_policy(target,result['sandbox'])
                elif requested:self.report_policy(target,{})
        elif not desktop and method=='thread/settings/updated':
            tid=p.get('threadId')
            for seq,(target,_) in self.policy_calls.items():
                if target==tid:self.policy_calls[seq]=(tid,False)
            self.report_policy(tid,(p.get('threadSettings') or {}).get('sandboxPolicy'))

    def scope_of(self,msg):
        tid=msg.get('tid')
        if tid:
            if tid!=self.current or tid not in self.allowed or tid not in self.rows_by_id:raise Notice('请重新打开当前对话。')
            pid=self.rows_by_id[tid]['project']
            if msg.get('project',pid)!=pid:raise Notice('对话项目已变更，请重新同步。')
        else:
            pid=msg.get('project')
            if not pid or pid not in self.projects:raise Notice('请先选择项目。')
        return (tid or '',pid)

    def destination(self,scope):
        tid,pid=scope
        if not pid:return self.inbox_root
        project=self.projects.get(pid)
        if not project or not project['paths']:raise Notice('项目没有本地目录。')
        cwd=key(self.thread_paths.get(tid,''));paths=project['paths']
        target=next((v for v in paths if key(v)==cwd),None)
        if target is None:
            candidates=[v for v in paths if cwd.startswith(key(v)+os.sep)]
            if candidates:target=max(candidates,key=len)
            elif len(paths)==1 or not tid:target=paths[0]
            else:raise Notice('无法确认当前项目根目录。')
        root=local(Path(clean_path(target)))
        if root.parent==root:raise Notice('不能直接上传至磁盘根目录。')
        return root

    def clear_permit(self):
        self.permit=None;self.challenge=None

    async def request_access(self,msg):
        session=self.session;trust=self.trust_epoch()
        try:
            scope=self.scope_of(msg);tid,pid=scope
            mobile=msg['op']=='mobileConfirm'
            apply=bool(tid and msg.get('applyNow') is True)
            persistent=msg.get('persistent') is True and self.mobile_enabled()
            if persistent and tid and not apply:raise Notice('请在任务结束后更改当前对话权限。')
            if mobile:
                challenge=self.challenge;self.challenge=None
                if not self.mobile_enabled() or not challenge or challenge[4]!=self.trust_epoch() or apply!=challenge[3] or scope!=challenge[0] or msg.get('nonce')!=challenge[1] or time.monotonic()>=challenge[2]:raise Notice('手机验证已失效，请重新申请。')
            else:
                self.clear_permit()
                label=self.rows_by_id[tid]['title'] if tid else self.projects[pid]['name']
                logging.info('full access: request received')
                if self.mobile_enabled() and msg.get('mobile') is True:
                    nonce=secrets.token_hex(16);self.challenge=(scope,nonce,time.monotonic()+45,apply,self.trust_epoch())
                    self.emit('verifyMobile',nonce=nonce);return
                self.emit('info',text='电脑已收到申请，请在 25 秒内确认。')
                prompt=('当前对话' if tid else '此项目的新对话')+'：手机请求以完全访问启动下一次新任务，任务内容尚未提交。仅限可信手机，90 秒内有效一次，追加指令不适用。'
                if persistent and not tid:prompt='手机请求在此项目新建完全访问对话。仅适用于这次创建，断开连接或切换对话后失效。'
                if apply:prompt='手机请求立即将本对话设为完全访问。可能影响后续电脑任务。长期授权的手机可在本对话保持完全访问期间继续发送。'
                ok=self.confirm and await self.confirm(label,prompt)
                if session is not self.session:return
                if not ok:raise Notice('电脑未批准完全访问。')
                if scope!=self.scope_of(msg):raise Notice('对话已切换，请重新申请。')
            if persistent and (trust!=self.trust_epoch() or not self.mobile_enabled()):raise Notice('手机授权已变更。')
            if apply:
                reported=await self.set_policy(tid,'full',mobile)
                if session is not self.session:return
                if scope!=self.scope_of(msg) or (mobile and not self.mobile_enabled()):raise Notice('授权状态已变化，请核对电脑权限。')
                if reported!='full':raise Notice('电脑未确认完全访问，请核对当前权限。')
            if persistent and not tid:
                # No thread exists yet. Bind creation to the selected project and this connection.
                ticket=secrets.token_hex(16);self.permit=(scope,ticket,float('inf'),True,False,trust)
                self.emit('accessResult',approved=True,ticket=ticket,creation=True,mobile=True);return
            if apply and persistent and self.mobile_enabled() and trust==self.trust_epoch():
                self.emit('accessResult',approved=True,persistent=True,applied=True,tid=tid);return
            if persistent:raise Notice('手机授权已变更。')
            ticket=secrets.token_hex(16);self.permit=(scope,ticket,time.monotonic()+90,mobile,apply,trust)
            self.emit('accessResult',approved=True,ticket=ticket,ttl=90,mobile=mobile,applied=apply)
        except Notice as exc:
            if session is self.session:self.emit('accessResult',approved=False,text=str(exc))

    def consume_ticket(self,msg,permit):
        return bool(permit and permit[0]==self.scope_of(msg) and time.monotonic()<permit[2] and
                    (not permit[3] or (self.mobile_enabled() and len(permit)>5 and permit[5]==self.trust_epoch())) and isinstance(msg.get('ticket'),str) and
                    secrets.compare_digest(msg['ticket'],permit[1]))

    async def desktop_create(self,path,session):
        if not self.desktop_open or not await self.desktop_open(path):return None
        for delay in (.35,.6,1,1.5,2):
            await aio.sleep(delay)
            if session is not self.session:raise Notice('连接已改变，请刷新项目。')
            async for page in self.pages_of('project/list'):
                for project in page:
                    if any(key(v.get('path',''))==key(path) for v in project.get('roots',[])):
                        logging.info('Desktop project registered by path')
                        return dict(project=project)
        logging.info('Desktop project registration not observed')
        return None
