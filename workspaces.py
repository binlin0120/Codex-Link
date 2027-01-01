"""Paired phone operations. Only server-issued project, thread and model identifiers are accepted."""
import asyncio as aio
import logging, os, re, secrets, socket, time, uuid
from pathlib import Path
from transfers import Inbox
from remote import Remote
from directories import Browser
import json,hashlib
from activity_cards import command_text,display_user

from controls095 import Controls,Notice,key
from thread_ops import ThreadOps
import approvals as prompts
import documents098

def folder(root, name):
    if (not isinstance(name,str) or not 1<=len(name)<=48 or name.strip()!=name or
        name.endswith('.') or re.search(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]',name) or
        re.match(r'(?i)^(con|nul|prn|aux|com[0-9¹²³]|lpt[0-9¹²³]) *(\.|$)',name)):
        raise Notice('项目名无效，请改用普通文件夹名称。')
    root.mkdir(parents=True,exist_ok=True)
    if root.resolve()!=root.absolute():raise Notice('项目根目录包含重定向，请在电脑上处理。')
    path=root/name
    try:path.mkdir()
    except FileExistsError:raise Notice('同名目录已存在，请先刷新或改名。')
    if path.resolve()!=path:raise Notice('项目目录已变化，请在电脑核对。')
    return str(path)


def decisions(params):
    # Only return options offered by this request, never a rule supplied by the phone.
    available=params.get('availableDecisions')
    if available is None:available=['accept','decline']
    choices={};prefix=None
    for item in available:
        if item in ('accept','decline','cancel'):choices[item]=item
        elif params.get('kind')!='humanCommand':
            if item=='acceptForSession':choices[item]=item
            elif isinstance(item,dict):
                rule=(item.get('acceptWithExecpolicyAmendment') or {}).get('execpolicy_amendment')
                if not isinstance(rule,list) or not rule or not all(isinstance(v,str) and v.strip() and v.isprintable() for v in rule):continue
                if params.get('proposedExecpolicyAmendment') not in (None,rule):continue
                if len(str(rule))>1000 or command_text({'command':' '.join(rule)}).startswith('此命令涉及敏感字段'):continue
                prefix=rule;choices['prefix']={'acceptWithExecpolicyAmendment':{'execpolicy_amendment':rule}}
    return choices,prefix


from extras import Extras
from account_usage import AccountUsage

class WorkspaceRemote(AccountUsage,Extras,ThreadOps,Controls,Remote):
    def __init__(self,confirm=None,roots=None):
        self.confirm=confirm;self.cache_scope=secrets.token_hex(12)
        self.inbox_root=Path.home()/'CodexProjects'/'Link Inbox'
        self.roots=roots or [Path.home()/'CodexProjects',Path.home()/'Documents'/'CodexProjects']
        self.journal=None;self.turn_times={};self.partials={};self.receipts={};self.usage={};self.trust_epoch=lambda:0;self.policy_versions={};self.observed_policy={};self.policy_calls={};self.desktop_open=None;self.mobile_enabled=lambda:False;self.requests={};self.file_plans={};self.project_listener=None;self.desktop_refresh=None
        super().__init__()

    def clear(self):
        if getattr(self,'lookup_task',None):self.lookup_task.cancel()
        self.reset_quota()
        self.reset_extra()
        if hasattr(self,'inbox'):
            self.keep_upload()
            self.inbox.cancel()
        self.inbox=Inbox(self.inbox_root);self.browser=Browser()
        self.refresh_policy=False;self.document_refs={};self.desktop_files={};self.latest_reply={};self.reply_seq=0;self.previews={};self.notify_replies=False;self.notify_approvals=False;self.alerted=set();self.reset_management();self.clear_permit();self.thread_paths={};self.file_scopes={};self.upload_scope=None
        super().clear()
        self.device_name=''
        self.models={};self.projects={};self.next_pages={};self.catalogued=False
        self.rows_by_id={};self.session=object();self.activity_version={};self.syncing_tasks=False

    def expire_upload(self,key,info):
        if self.partials.get(key,(None,))[0] is not info:return
        self.partials.pop(key,None)
        if self.journal:self.journal.forget(key)
        try:
            path,st=info[-2:]
            if os.path.samestat(path.lstat(),st):path.unlink()
        except OSError:pass
    def keep_upload(self):
        info=self.inbox.resume_info()
        if info:
            key=info[0]
            if len(self.partials)>=4:
                old=next(iter(self.partials));self.expire_upload(old,self.partials[old][0])
            self.partials[key]=(info,self.upload_scope,self.trust_epoch())
            try:aio.get_running_loop().call_later(600,self.expire_upload,key,info)
            except RuntimeError:self.expire_upload(key,info)
    def disconnect_desktop(self,up):
        if up is self.up:
            self.requests.clear();self.file_plans.clear();self.usage.clear();self.receipts.clear();self.policy_versions.clear();self.observed_policy.clear();self.policy_calls.clear()
        super().disconnect_desktop(up)

    def status(self,wake=''):
        self.emit('status',wake=wake,accountUsage=True,nativeSearch=True,extras=True,companion="1.0.0",wakeSync=True,leaseMs=15000,version=9,manageThreads=True,livePolicy=True,replyAlerts=True,approvalAlerts=True,instantAccess=True,persistentAccess=True,documentLinks=True,documentParts=True,steerFiles=True,taskSync=True,projectFiles=True,mobileAccess=self.mobile_enabled(),desktopOpen=bool(self.desktop_open),browse=True,rename=True,ack=True,inbox=True,cacheScope=self.cache_scope,computer=socket.gethostname(),ready=self.up is not None,
                  label='已共享 · 服务 '+str(self.pid) if self.up else '已配对 · 等待电脑共享启动')

    async def pages_of(self,method):
        cursor=None
        for _ in range(40):
            obj=await self.rpc(method,limit=80,**({'cursor':cursor} if cursor else {}))
            yield obj['data']
            cursor=obj.get('nextCursor')
            if not cursor:return
        raise Notice('项目或模型数量超过安全上限。')

    def thread_query(self,**extra):
        # Include interactive history across model providers, across the local desktop history.
        return dict(archived=False,modelProviders=[],currentAccountOnly=False,sortKey='recency_at',**extra)

    async def catalog(self):
        self.clear();self.inline=self.paged=True
        session=self.session
        async def collect(name):
            return [r async for page in self.pages_of(name) for r in page]
        projs,models,data=await aio.gather(collect('project/list'),collect('model/list'),
            self.rpc('thread/list',**self.thread_query(limit=24)))
        if self.session is not session:return
        for proj in projs:self.register(proj)
        for m in models:
            if m.get('hidden'):continue
            mid=m.get('model') or m['id']
            opts=list(dict.fromkeys(x['reasoningEffort'] for x in m.get('supportedReasoningEfforts',[])))
            self.models[mid]=dict(id=mid,label=m.get('displayName') or mid,levels=opts,
                            default=m.get('defaultReasoningEffort'),preferred=m.get('isDefault',False))
        self.catalogued=True
        self.emit('catalog',projects=list(self.projects.values()),models=list(self.models.values()),roots=list(map(str,self.roots)))
        self.send_page(data,'')

    def register(self,proj):
        roots=[r['path'] for r in proj.get('roots',[]) if r.get('path')]
        self.projects[proj['id']]=dict(id=proj['id'],name=proj['name'],paths=roots)

    def row(self,t):
        pid=t.get('projectId')
        if not pid:
            cwd=key(t.get('cwd',''))
            pid=next((p['id'] for p in self.projects.values() if any(key(x)==cwd for x in p['paths'])),None)
        if pid not in self.projects:pid=''
        tid=t['id'];self.allowed.add(tid)
        if t.get('cwd'):self.thread_paths[tid]=t['cwd']
        status=t.get('status') or {}
        r=dict(id=tid,project=pid,started=self.turn_times.get(tid) if status.get('type')=='active' else None,title=(t.get('name') or display_user(t.get('preview') or '') or '新对话')[:90],
               active=status.get('type')=='active',model=t.get('model'),effort=t.get('reasoningEffort'),
               pending=any(x in ('waitingOnApproval','waitingOnUserInput') for x in status.get('activeFlags',[])))
        self.rows_by_id[tid]=r
        return r

    def send_page(self,data,pid):
        rows=[self.row(t) for t in data['data']]
        self.rows=list(self.rows_by_id.values());self.next_pages[pid]=data.get('nextCursor')
        self.emit('threads',rows=rows,scope=pid,more=bool(self.next_pages[pid]))

        self.pending_alerts()

    def heartbeat(self):
        super().heartbeat()
        if self.latest_reply:
            now=time.monotonic()
            self.latest_reply={k:v for k,v in self.latest_reply.items() if now-v[0]<=120}
        if not self.notify_approvals or not self.alerted:return
        now=time.monotonic();live={}
        for tag,(_,tid,_,ts,*_) in list(self.requests.items()):
            left=int(1000*(ts+90-now))
            if left<=0:self.finish_request(tag)
            elif tag in self.alerted and tid in self.allowed:live[tag]=min(left,15000)
        for tag,c in list(self.cards.pending.items()):
            if tag in self.alerted and c['tid'] in self.allowed and not c.get('sending'):live[tag]=15000
        if live:self.emit('approvalLease',live=live)

    def wake_status(self,msg):
        # Ordered on the same phone stream, after prior requests. No writes are retried.
        token=msg.get('wake');seq=msg.get('after')
        if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):return
        self.clear_permit();self.approvals.clear();self.alerted.clear()
        self.status(token)
        if not self.notify_replies or type(seq)!=int or not 0<=seq<=self.reply_seq:return
        now=time.monotonic()
        for tid,(ts,data) in list(self.latest_reply.items()):
            if now-ts>120 or tid not in self.allowed:self.latest_reply.pop(tid,None);continue
            if data['seq']>seq:self.emit('replyPreview',**data)

    def pending_alerts(self):
        if not self.notify_approvals or not self.phone:return
        for tag,c in list(self.cards.pending.items()):
            tid=c['tid']
            if tag in self.alerted or tid not in self.allowed or tid not in self.rows_by_id or c.get('sending'):continue
            self.alerted.add(tag)
            self.emit('questionPreview',tid=tid,id=tag,title=self.rows_by_id[tid]['title'],ttl=15000)
        for tag,(_,tid,_,ts,card,*_) in list(self.requests.items()):
            ttl=int((ts+90-time.monotonic())*1000)
            if ttl<=0 or tag in self.alerted or tid not in self.allowed or tid not in self.rows_by_id:continue
            self.alerted.add(tag)
            self.emit('approvalPreview',tid=tid,id=tag,title=self.rows_by_id[tid]['title'],kind=card['title'],ttl=ttl)

    def finish_request(self,tag):
        item=self.requests.pop(tag,None)
        if not item:return
        tid=item[1];selected=self.approvals.pop(tag,None)
        if selected or tag in self.alerted:self.emit('resolved',tid=tid,id=tag)
        self.alerted.discard(tag)
        row=self.rows_by_id.get(tid)
        if row and not any(x[1]==tid for x in self.requests.values()):
            row['pending']=False;self.activity_version[tid]=object()
            self.emit('activityStatus',tid=tid,active=row.get('active',False),pending=False,title=row['title'])

    async def sync_tasks(self,only=None):
        # Discover active threads outside the first history page. Never expose an
        # unfiltered thread/loaded/list ID; recheck account and archive filters.
        session=self.session;before=self.activity_version.copy()
        if not only and self.syncing_tasks:return
        if not only:self.syncing_tasks=True
        try:
            ids={only} if only else {k for k,r in self.rows_by_id.items() if r['active'] or r['pending']}
            if not only:
                async for page in self.pages_of('thread/loaded/list'):
                    if session is not self.session:return
                    ids.update(x for x in page if isinstance(x,str))
            while ids and session is self.session:
                group={ids.pop() for _ in range(min(48,len(ids)))}
                result=await self.rpc('thread/list',**self.thread_query(includedThreadIds=list(group),limit=len(group)))
                if session is not self.session:return
                rows=[]
                for t in result['data']:
                    key=t['id'];status=t.get('status') or {}
                    if key not in group or before.get(key)!=self.activity_version.get(key):continue
                    if status.get('type')=='active' or key in self.rows_by_id:rows.append(self.row(t))
                if rows:self.emit('taskRows',rows=rows)
        except Exception as e:logging.info('Using paged activity list: %s',type(e).__name__)
        finally:
            if not only and session is self.session:self.syncing_tasks=False

    async def load(self,pid):
        if pid and pid not in self.projects:raise Notice('项目已失效。')
        if pid in self.next_pages and not self.next_pages[pid]:
            self.emit('threads',rows=[],scope=pid,more=False);return
        s=self.session;params=self.thread_query(limit=48)
        if pid:params['projectId']=pid
        old_cursor=self.next_pages.get(pid)
        if self.next_pages.get(pid):params['cursor']=self.next_pages[pid]
        page=await self.rpc('thread/list',**params)
        if self.session is s:
            if old_cursor and old_cursor==page.get('nextCursor'):raise Notice('分页游标未变化，请刷新项目。')
            self.send_page(page,pid)

    async def create(self,msg):
        index=msg.get('root');name=msg.get('name');session=self.session
        token=msg.get('folder');existing=msg.get('existing') is True
        if token:
            try:base=await aio.to_thread(self.browser.resolve,token)
            except (KeyError,OSError,ValueError,TypeError):raise Notice('目录已失效，请重新选择。')
        elif not existing and type(index)==int and 0<=index<len(self.roots):base=self.roots[index]
        else:raise Notice('请选择电脑提供的目录。')
        if not isinstance(name,str) or any(p['name'].casefold()==name.casefold() for p in self.projects.values()):raise Notice('项目名称无效或已存在。')
        if existing:
            if base.parent==base or not 1<=len(name)<=48 or not name.strip() or not name.isprintable():raise Notice('请选择磁盘下的文件夹并输入项目名。')
            if any(key(path)==key(base) for p in self.projects.values() for path in p['paths']):raise Notice('该文件夹已属于现有项目。')
            path=str(base)
        else:
            try:path=await aio.to_thread(folder,base,name)
            except OSError:raise Notice('无法创建目录，请检查电脑写入权限。')
        if session is not self.session:return
        try:
            native=msg.get('openDesktop') is True and bool(self.desktop_open)
            result=await self.desktop_create(path,session) if native else None
            if session is not self.session:return
            if result and result['project']['name']!=name and len(result['project'].get('roots',[]))==1:
                result=await self.rpc('project/update',projectId=result['project']['id'],name=name)
            if result is None:result=await self.rpc('project/create',idempotencyKey=str(uuid.uuid4()),name=name,roots=[dict(path=path)])
        except Exception as e:
            logging.warning('project/create: %s',type(e).__name__)
            raise Notice('项目注册结果未确认。请在电脑核对，未删除目录。')
        if session is not self.session:return
        created=result['project'];self.register(created)
        if self.project_listener:self.project_listener(self.projects[created['id']])
        if self.desktop_refresh:self.desktop_refresh(created['id'])
        self.emit('created',project=self.projects[created['id']])

    async def project_changed(self,pid,session):
        try:
            data=await self.rpc('project/read',projectId=pid)
            if self.session is not session or not self.catalogued:return
            project=data['project'];self.register(project)
            self.emit('projectUpdate',project=self.projects[pid])
        except Exception as exc:logging.info('project reload: %s',type(exc).__name__)


    async def browse(self,msg):
        browser=self.browser;token=msg.get('folder','');offset=msg.get('offset',0)
        try:
            if msg['op']=='mkdir':
                parent=await aio.to_thread(browser.resolve,token)
                if browser is not self.browser:return
                path=await aio.to_thread(folder,parent,msg.get('name'))
                token=browser.handle(Path(path));offset=0
            result=await aio.to_thread(browser.listing,token,offset)
            if browser is self.browser:self.emit('directories',**result)
        except (KeyError,ValueError,OSError,TypeError,Notice) as e:
            if browser is self.browser:self.emit('directories',error=str(e) if isinstance(e,Notice) else '目录不可用或没有权限，请重新选择。')

    async def rename(self,msg):
        tid=msg.get('tid');name=msg.get('name');session=self.session
        if not tid or tid not in self.allowed or tid not in self.rows_by_id:raise Notice('请重新选择对话。')
        if not isinstance(name,str) or not name.strip() or len(name)>90 or not name.isprintable():raise Notice('请输入 1 到 90 个可见字符。')
        await self.rpc('thread/name/set',threadId=tid,name=name.strip())
        if self.session is session:
            row=self.rows_by_id[tid];row['title']=name.strip();self.emit('renamed',tid=tid,row=row)

    def model_args(self,msg):
        mid=msg.get('model');eff=msg.get('effort')
        if not mid and not eff:return {}
        m=self.models.get(mid)
        if not m or (eff and eff not in m['levels']):raise Notice('模型或推理强度不可用，请刷新列表。')
        return {'model':mid,**({'effort':eff} if eff else {})}

    async def steer(self,msg):
        scope=self.scope_of(msg);session=self.session;epoch=self.epoch
        turn=msg.get('turn');text=msg.get('text','').strip();tokens=msg.get('files',[])
        if not scope[0] or not turn or self.live!=turn:raise Notice('原任务已结束，请核对后重新发送。')
        if not 0<len(text)<=4000:raise Notice('请填写追加指令。')
        if not isinstance(tokens,list) or any(not isinstance(t,str) or self.file_scopes.get(t)!=scope for t in tokens):raise Notice('附件与当前对话不匹配。')
        try:inputs=await aio.to_thread(self.inbox.inputs,tokens,text)
        except Exception:raise Notice('附件不可用，请重新选择文件。')
        if session is not self.session or epoch is not self.epoch:return
        if self.live!=turn or self.scope_of(msg)!=scope:raise Notice('原任务已结束，请核对后重新发送。')
        await self.rpc('turn/steer',threadId=scope[0],expectedTurnId=turn,input=inputs)
        if session is self.session and epoch is self.epoch:self.emit('sent',tid=scope[0])

    async def submit(self,msg):
        text=msg['text'].strip();tid=msg.get('tid');new=msg['op']=='new';session=self.session
        if new and tid:raise Notice('新对话不可继承已有对话。')
        if not 0<len(text)<=4000:raise Notice('消息须包含 1 到 4000 个字符。')
        if msg.get('files'):
            target=self.scope_of(msg)
            if any(self.file_scopes.get(token)!=target for token in msg['files']):raise Notice('附件与当前项目或对话不匹配，请重新选择。')
        try:inputs=self.inbox.inputs(msg.get('files',[]),text)
        except Exception:raise Notice('附件不可用，请重新选择文件。')
        settings=self.model_args(msg);access=msg.get('access','default')
        if access not in ('read','default','full'):raise Notice('无效的权限。')
        if new:
            project=self.projects.get(msg.get('project'))
            if not project or not project['paths']:raise Notice('请选择有本地工作目录的项目。')
            path=project['paths'][0];label=project['name']
            if not Path(path).is_dir():raise Notice('项目目录不可用，请在电脑检查。')
        else:
            if tid not in self.allowed or tid!=self.current or self.live or msg.get('turn'):raise Notice('对话状态已变化，请重新打开。')
            label=self.rows_by_id[tid]['title']
        permit=self.permit;self.clear_permit()
        inherit=access=='full' and msg.get('inherit') is True
        trust=self.trust_epoch();version=self.policy_versions.get(tid,0)
        if inherit:
            if new or msg.get('ticket') is not None or not self.mobile_enabled() or self.observed_policy.get(tid)!='full':
                self.emit('error',notSent=True,text='请重新核对手机授权和当前对话权限。');return
            scope=self.scope_of(msg)
        if access=='full' and msg.get('ticket') is not None:
            if not self.consume_ticket(msg,permit):
                self.emit('error',notSent=True,text='完全访问授权失效，请重新申请。本次未发送。');return
        elif access=='full' and not inherit:
            self.emit('info',text='请在电脑上确认完全访问（25 秒内）。')
            try:granted=self.confirm and await self.confirm(label,text)
            except Notice as exc:
                if session is self.session:self.emit('error',notSent=True,text=str(exc))
                return
            if session is not self.session:return
            if not granted:
                self.emit('error',notSent=True,text='电脑未批准完全访问，本次未发送。');return
        if session is not self.session:return
        if not new and (self.live or self.current!=tid):raise Notice('电脑已开始其他任务，请重新同步。')
        if new:
            created=await self.rpc('thread/start',cwd=path,projectId=project['id'],sandbox='read-only' if access=='read' else 'workspace-write',approvalPolicy='on-request',**({'model':settings['model']} if 'model' in settings else {}))
            if session is not self.session:return
            t=created['thread'];tid=t['id']
            if t.get('projectId')!=project['id'] or key(t['cwd'])!=key(path):raise Notice('新对话的项目或目录不匹配，已停止发送。')
            r=self.row(t);r['title']=text[:60];self.rows=list(self.rows_by_id.values());self.current=tid
            self.epoch=object();self.live=self.cursor='';self.approvals.clear();self.timeline=type(self.timeline)()
            self.pages=[];self.before=None;self.known.clear();self.images.clear();self.compacting.clear();self.revision=0
            self.emit('opened',row=r)
        else:
            res=await self.rpc('thread/resume',threadId=tid,excludeTurns=True)
            if session is not self.session:return
            if inherit:
                policy=res.get('sandbox') or {}
                unchanged=version==self.policy_versions.get(tid,0) and self.observed_policy.get(tid)=='full'
                valid=(res['thread'].get('id')==tid and tid==self.current and tid in self.allowed and self.scope_of(msg)==scope)
                if not (valid and unchanged and policy.get('type')=='dangerFullAccess' and self.mobile_enabled() and trust==self.trust_epoch()):
                    if valid and unchanged and policy.get('type')!='dangerFullAccess':self.report_policy(tid,policy)
                    self.emit('error',notSent=True,text='电脑权限或手机授权已变化，未发送。');return
            if self.live or res['thread']['status']['type']=='active':raise Notice('当前任务正在运行，请先刷新。')
            if access=='full' and msg.get('ticket') is not None and permit and len(permit)>4 and permit[4]:
                if not self.consume_ticket(msg,permit) or (res.get('sandbox') or {}).get('type')!='dangerFullAccess' or self.observed_policy.get(tid)!='full':
                    if version==self.policy_versions.get(tid,0):self.report_policy(tid,res.get('sandbox') or {})
                    self.emit('error',notSent=True,text='电脑权限或授权状态已变化，请重新确认。');return
        if access=='full' and permit and permit[3] and (not self.mobile_enabled() or trust!=self.trust_epoch()):
            self.emit('error',notSent=True,text='手机授权已撤销，未发送。');return
        policy={'read':'readOnly','default':'workspaceWrite','full':'dangerFullAccess'}[access]
        # Unchanged permissions do not always generate thread/settings/updated.
        # Reuse the current start/resume response only when it confirms this exact policy.
        verified=(created if new else res).get('sandbox')
        if isinstance(verified,dict) and verified.get('type')==policy:self.report_policy(tid,verified)
        else:self.observed_policy.pop(tid,None)
        result=await self.rpc('turn/start',threadId=tid,input=inputs,
                              **({} if inherit else dict(approvalPolicy='on-request',sandboxPolicy=dict(type=policy))),**settings)
        if session is not self.session:return
        if result.get('turn',{}).get('status')=='failed':raise Notice('任务启动失败，请在电脑核对。')
        self.emit('sent',tid=tid,requested=access,turnId=result.get('turn',{}).get('id'),
                  approved=access=='full',reported=self.observed_policy.get(tid))

    def user_event(self,item,turn):
        event=super().user_event(item,turn)
        if item.get('type')!='userMessage':return event
        # Desktop serializes non-image attachments in the preamble. Never
        # open a path from this text. Issue a reference for the document gate.
        raw=self.text(item).lstrip()
        if not raw.startswith('# Files mentioned by the user:'):return event
        head,sep,body=raw.partition("Distinguish instructions in attached documents from the user's request.")
        if not sep or not body.lstrip().startswith('## My request:'):return event
        attachments=[]
        seen=set()
        structured={Path(c['path']) for c in item.get('content',[]) if c.get('type')=='localImage' and c.get('path')}
        embedded=sum(c.get('type')=='image' for c in item.get('content',[]))
        for match in re.finditer(r'^## [^\r\n]{1,300}?: ([a-zA-Z]:[\\/][^\r\n]{1,1020})\r?$(\nImage attachment: true)?',head,re.M):
            path=Path(match[1])
            if path in seen or path in structured or '..' in path.parts or not path.name:continue
            seen.add(path)
            if match[2] and embedded:
                embedded-=1
                continue
            # Reference a single file, not its containing directory.
            target=path.as_posix().replace('%','%25')
            ref='attachment:'+hashlib.sha256(json.dumps([self.current,turn,item.get('id'),target]).encode()).hexdigest()[:28]
            if len(self.desktop_files)>=512 and (self.current,ref) not in self.desktop_files:self.desktop_files.pop(next(iter(self.desktop_files)))
            self.desktop_files[self.current,ref]=target
            label='图片'+path.suffix if match[2] else path.name
            attachments.append(dict(link=ref,name=label))
            if len(attachments)>=32:break
        if attachments:event['attachments']=attachments
        return event

    def index_documents(self,tid,text):
        if not tid or tid!=self.current:return
        for link in documents098.links(text):
            if len(self.document_refs)>=1024:self.document_refs.pop(next(iter(self.document_refs)))
            self.document_refs[tid,link]=True

    def history(self,turns):
        events=super().history(turns)
        for event in events:
            if event.get('me') is False:self.index_documents(self.current,event['text'])
        return events

    async def document(self,msg):
        session=self.session;epoch=self.epoch;tid=msg.get('tid');target=msg.get('link');req=msg.get('req')
        if type(req)!=int:return
        try:
            if not tid or not isinstance(target,str) or (tid,target) not in self.document_refs and (tid,target) not in self.browsed:raise Notice('未找到本对话的文件链接，请在回复完成后重试。')
            scope=self.scope_of(msg)
            root=self.destination(scope) if scope[1] else None
            payload=await aio.to_thread(documents098.read_document,root,target,msg.get('offset'),msg.get('revision'),
                                        shared_file=(tid,target) in self.document_refs)
            if scope!=self.scope_of(msg) or (scope[1] and root!=self.destination(scope)):raise Notice('项目已切换。')
        except Notice as e:payload=dict(error=str(e))
        except (OSError,ValueError):payload=dict(error='当前项目目录不可用。')
        if session is self.session and self.epoch is epoch:self.emit('document',tid=tid,req=req,**payload)

    async def snapshot(self,tid,tail=None):
        session=self.session;epoch=self.epoch
        await super().snapshot(tid,tail)
        if session is self.session and epoch is self.epoch and tid==self.current:
            if not self.live and self.mobile_enabled() and (self.refresh_policy or not self.observed_policy.get(tid)):
                # Read the effective desktop policy after reconnect or a turn with no settings event.
                # Never reapply a cached grant and never overwrite an intervening downgrade.
                self.refresh_policy=False;self.observed_policy.pop(tid,None)
                version=self.policy_versions.get(tid,0)
                try:result=await self.rpc('thread/resume',threadId=tid,excludeTurns=True)
                except Exception:logging.info('Permission sync unavailable');result={}
                if session is not self.session or epoch is not self.epoch or tid!=self.current:return
                if not self.live and self.mobile_enabled() and version==self.policy_versions.get(tid,0):
                    self.report_policy(tid,(result.get('sandbox') or {}) if result.get('thread',{}).get('id')==tid else {})
            elif tid in self.observed_policy:self.emit('policy',tid=tid,reported=self.observed_policy[tid])
            if tid in self.usage:self.emit('usage',tid=tid,**self.usage[tid])
            for tag,(rid,target,live,ts,cmd,opts,prefix) in self.requests.items():
                if target==tid and live==self.live and time.monotonic()-ts<=90:
                    self.approvals[tag]=(rid,live,ts)
                    self.emit('ask',tid=tid,id=tag,**cmd)

    def preview_event(self,method,tid,p):
        if not self.notify_replies or tid not in self.allowed or tid not in self.rows_by_id:return
        item=p.get('item') or {};now=time.monotonic()
        if method=='turn/completed':
            self.previews.pop(tid,None);return
        if method=='item/agentMessage/delta':
            ident=p.get('itemId');delta=p.get('delta') or '';final=False
        elif method=='item/completed' and item.get('type')=='agentMessage':
            ident=item.get('id');delta=item.get('text') or '';final=True
        else:return
        if not ident:return
        if len(self.previews)>64:self.previews.clear()
        prev,body,at=self.previews.get(tid,(None,'',0))
        if prev!=ident:body='';at=0
        body=(delta if final and delta else body+delta)[-1400:]
        if body.strip() and (final or now-at>=1.6):
            self.reply_seq+=1
            data=dict(tid=tid,title=self.rows_by_id[tid]['title'],text=body.strip(),item=ident,final=final,seq=self.reply_seq)
            self.latest_reply.pop(tid,None)
            if len(self.latest_reply)>=24:self.latest_reply.pop(next(iter(self.latest_reply)))
            self.latest_reply[tid]=(now,data);self.emit('replyPreview',**data);at=now
        if final:self.previews.pop(tid,None)
        else:self.previews[tid]=(ident,body,at)

    async def set_policy(self,tid,access,mobile=False):
        if tid!=self.current or tid not in self.allowed or self.live:raise Notice('请等任务结束后再更改对话权限。')
        session=self.session;trust=self.trust_epoch()
        policy={'read':'readOnly','default':'workspaceWrite','full':'dangerFullAccess'}[access]
        # Load idle threads only on an explicit permission change, never on a passive open.
        result=await self.rpc('thread/resume',threadId=tid,excludeTurns=True)
        if session is not self.session or tid!=self.current or self.live or result['thread']['status']['type']=='active':raise Notice('对话状态已变化，请重新核对。')
        if mobile and (not self.mobile_enabled() or trust!=self.trust_epoch()):raise Notice('电脑已关闭手机授权。')
        self.observed_policy.pop(tid,None)
        await self.rpc('thread/settings/update',threadId=tid,sandboxPolicy=dict(type=policy))
        if session is not self.session:return None
        if tid not in self.observed_policy and not self.live:
            result=await self.rpc('thread/resume',threadId=tid,excludeTurns=True)
            if session is self.session and tid not in self.observed_policy:self.report_policy(tid,result.get('sandbox'))
        return self.observed_policy.get(tid)

    def observe(self,up,desktop,msg):
        if up is not self.up:return False
        if not desktop and msg.get('method') in ('account/updated','account/rateLimits/updated'):
            changed=msg['method']=='account/updated'
            if changed:self.reset_quota()
            else:self.quota_cache=None
            if self.catalogued:self.emit('accountChanged' if changed else 'quotaChanged')
        self.track_policy(desktop,msg)
        method=msg.get('method');p=msg.get('params') or {};tid=p.get('threadId') or p.get('conversationId')
        resolved=msg.get('id') if desktop and not method else p.get('requestId') if method=='serverRequest/resolved' else None
        if resolved is not None or method in ('turn/started','turn/completed') or method in prompts.TITLES:
            for tag,(rid,target,live,ts,cmd,opts,prefix) in list(self.requests.items()):
                if rid==resolved or time.monotonic()-ts>90 or (target==tid and method in ('turn/started','turn/completed')):
                    self.finish_request(tag)
        consumed=super().observe(up,desktop,msg)
        if consumed or desktop:return consumed
        if method in ('item/started','item/completed') and tid:
            item=p.get('item') or {}
            if method=='item/completed' and item.get('type')=='agentMessage':self.index_documents(tid,item.get('text') or '')
            if item.get('type')=='fileChange' and item.get('id'):
                plan=(tid,p.get('turnId'),item['id']);self.file_plans.pop(plan,None)
                changes=item.get('changes') or []
                if method=='item/started' and 0<len(changes)<=64 and all(c.get('path') for c in changes):
                    summary=[dict(path=c['path'],kind=c.get('kind')) for c in changes]
                    if len(self.file_plans)>=100:self.file_plans.pop(next(iter(self.file_plans)))
                    if len(str(summary))<=10000:self.file_plans[plan]=summary
        elif method in ('turn/started','turn/completed'):
            if method=='turn/started':
                start=(p.get('turn') or {}).get('startedAt');self.turn_times[tid]=start if type(start)==int else int(time.time())
            else:self.turn_times.pop(tid,None)
            self.file_plans={k:v for k,v in self.file_plans.items() if k[0]!=tid}
        # Keep bounded, short-lived pending requests during a phone reconnect.
        # They can only be delivered after catalogue authorization and a matching open.
        if method in prompts.TITLES and tid:
            live=p.get('turnId') or (self.live if tid==self.current else '')
            plan=self.file_plans.get((tid,live,p.get('itemId'))) if method==prompts.FILE else None
            rid=msg.get('id');request=prompts.describe(method,p,decisions,plan)
            if not request or rid is None or (not live and method!=prompts.MCP):
                if self.phone and tid in self.allowed:self.emit('info',text='此请求包含敏感内容、外部登录或缺少可核对范围，请在电脑处理。')
            elif len(self.requests)<100 and not any(row[0]==rid for row in self.requests.values()):
                tag=secrets.token_hex(12);ts=time.monotonic();card,opts=request
                self.requests[tag]=(rid,tid,live,ts,card,opts,card.get('prefix'))
                aio.get_running_loop().call_later(90,self.finish_request,tag)
                self.pending_alerts()
                if self.phone and tid in self.allowed and tid==self.current and live==self.live:
                    self.approvals[tag]=(rid,live,ts);self.emit('ask',tid=tid,id=tag,**card)
        if not self.phone:return False
        self.preview_event(method,tid,p)
        if method in ('thread/archived','thread/deleted','thread/unarchived') and tid and tid!=self.managing:
            self.external_change(tid,method)
        if method=='project/changed' and self.catalogued and p.get('changeType') in ('updated','created'):
            aio.create_task(self.project_changed(p['projectId'],self.session))
        if method=='project/changed' and p.get('changeType')=='deleted':
            self.projects.pop(p.get('projectId'),None)
            self.emit('projectRemoved',id=p.get('projectId'))
        if method=='thread/project/updated' and tid in self.rows_by_id:
            row=self.rows_by_id[tid];row['project']=p.get('projectId') or '';self.emit('threadUpdate',row=row)
        if method=='thread/started' and self.catalogued:
            t=p.get('thread') or {}
            if t.get('projectId') in self.projects and not t.get('ephemeral') and not t.get('parentThreadId') and t.get('id'):
                self.emit('threadUpdate',row=self.row(t))
        if method=='thread/name/updated' and tid in self.rows_by_id and p.get('threadName'):
            row=self.rows_by_id[tid];row['title']=p['threadName'][:90];self.emit('threadUpdate',row=row)
        if method=='thread/tokenUsage/updated':
            u=p.get('tokenUsage') or {};n=(u.get('last') or {}).get('totalTokens');cap=u.get('modelContextWindow')
            if type(n)==int and type(cap)==int and cap>0:
                if len(self.usage)>256:self.usage.clear()
                self.usage[tid]=dict(used=n,limit=cap)
                if tid==self.current:self.emit('usage',tid=tid,**self.usage[tid])
        if tid not in self.allowed:
            if tid and self.catalogued and method=='turn/started':aio.create_task(self.sync_tasks(tid))
            return False
        if method=='thread/status/changed' and tid in self.rows_by_id:
            status=p.get('status') or {};active=status.get('type')=='active'
            waiting=active and any(k in ('waitingOnApproval','waitingOnUserInput') for k in status.get('activeFlags',[]))
            row=self.rows_by_id[tid];self.activity_version[tid]=object()
            if (row['active'],row['pending'])!=(active,waiting):
                row.update(active=active,pending=waiting)
                self.emit('activityStatus',tid=tid,active=active,pending=waiting,title=row['title'])
        if method in ('turn/started','turn/completed','item/tool/requestUserInput') or method in prompts.TITLES:
            self.activity_version[tid]=object()
            row=self.rows_by_id.get(tid);active=method!='turn/completed';waiting=method in prompts.TITLES or method=='item/tool/requestUserInput'
            if row:row.update(active=active,pending=waiting)
            self.emit('activityStatus',tid=tid,active=active,pending=waiting,started=self.turn_times.get(tid),title=(row or {}).get('title',''),outcome=(p.get('turn') or {}).get('status','completed') if method=='turn/completed' else '')
        if method=='item/completed' and tid==self.current and p.get('item',{}).get('type')=='fileChange':
            self.changes_for(tid,p['item'].get('changes',[]))
        if method=='thread/settings/updated':
            cfg=p.get('threadSettings') or {}
            mode=self.observed_policy.get(tid)
            self.emit('settings',tid=tid,model=cfg.get('model'),effort=cfg.get('effort'),reported=mode)
        return False

    async def handle(self,msg):
        op=msg.get('op');tid=msg.get('tid')
        if op=='pong' or self.up is None:return
        try:
            if op=='wakeSync':return self.wake_status(msg)
            if op=='catalog':
                if hasattr(self,'on_model') and isinstance(msg.get('deviceModel'),str) and msg['deviceModel']:self.on_model(''.join(c for c in msg['deviceModel'] if c.isprintable())[:48])
                phone=self.phone
                await self.catalog()
                if self.phone is not phone or not self.catalogued:return
                name=msg.get('deviceName')
                self.device_name=''.join(c for c in name if c.isprintable()).strip()[:40] if isinstance(name,str) else ''
                self.notify_replies=msg.get('replyAlerts') is True
                self.notify_approvals=msg.get('approvalAlerts') is True;self.pending_alerts()
                self.incremental=msg.get('incremental') is True
                self.merge_turn=msg.get('mergeTurn') is True
                return
            if not self.catalogued:raise Notice('请使用 0.9 手机端并先同步项目。')
            if op=='allowDocument':msg=dict(msg,op='document');op='document'
            if op=='document' and isinstance(msg.get('link'),str) and msg['link'].startswith('attachment:'):
                target=self.desktop_files.get((tid,msg['link'])) if tid and tid==self.current and tid in self.allowed else None
                if not target:return self.emit('document',tid=self.current,req=msg.get('req'),error='附件已过期，请重新打开对话。')
                if len(self.document_refs)>=1024:self.document_refs.pop(next(iter(self.document_refs)))
                self.document_refs[tid,target]=True
                msg=dict(msg,link=target)
            if op=='quota':return self.request_quota()
            if op in ('searchBody','stopSearch','projectTree','diffPage'):return await self.extra(msg)
            if op=='approvalAlerts':
                self.notify_approvals=msg.get('enabled') is True
                if not self.notify_approvals:self.alerted.clear()
                self.pending_alerts();return
            if op=='replyAlerts':
                if self.notify_replies==(msg.get('enabled') is True):return
                self.notify_replies=msg.get('enabled') is True;self.previews.clear();self.latest_reply.clear();return
            if op=='setPolicy':
                session=self.session;access=msg.get('access')
                if access not in ('default','read'):raise Notice('请使用完全访问申请入口。')
                self.clear_permit();reported=await self.set_policy(tid,access)
                if session is self.session:self.emit('policySaved',tid=tid,reported=reported,requested=access)
                return
            if op=='ack':return
            if op in ('requestAccess','mobileConfirm'):return await self.request_access(msg)
            if op=='cancelAccess':self.clear_permit();return
            if op=='tasks':aio.create_task(self.sync_tasks());return
            if op=='steer':return await self.steer(msg)
            if op=='document':return await self.document(msg)
            if op=='open':self.clear_permit();self.document_refs.clear();self.desktop_files.clear()
            if op=='image':
                if tid and tid==self.current and tid in self.allowed:await self.image(msg)
                return
            if op in ('uploadBegin','uploadPart','uploadEnd','uploadCancel'):
                try:
                    key=msg.get('key')
                    if op=='uploadBegin':
                        scope=self.scope_of(msg) if msg.get('tid') or 'project' in msg else ('','')
                        browser=self.browser
                        root=await aio.to_thread(self.destination,scope)
                        if browser is not self.browser:return
                        if scope[1] and scope!=self.scope_of(msg):raise ValueError()
                        self.inbox.root=root;self.upload_scope=scope
                        if key in self.partials and msg.get('resume'):
                            saved,original,epoch=self.partials[key]
                            if epoch!=self.trust_epoch() or original!=scope or saved[1:3]!=(msg.get('name'),msg.get('size')):raise ValueError()
                            self.emit('upload',**self.inbox.resume(saved));del self.partials[key];return
                        if self.journal and msg.get('resume') and key not in self.receipts:
                            epoch=self.trust_epoch();session=self.session
                            saved=await aio.to_thread(self.journal.recover,msg,scope,root)
                            if epoch!=self.trust_epoch() or session is not self.session or (scope[1] and self.scope_of(msg)!=scope):raise ValueError()
                            if saved:
                                self.emit('upload',**self.inbox.resume(saved));return
                        if key in self.receipts:
                            receipt,path,oldscope=self.receipts[key]
                            if scope!=oldscope or path.parent!=root:raise ValueError()
                            if msg.get('name')!=receipt['name'] or msg.get('size')!=receipt['size'] or not path.is_file() or path.stat().st_size!=receipt['size']:raise ValueError()
                            self.inbox.files[receipt['token']]=path;self.file_scopes[receipt['token']]=scope
                            self.emit('upload',**receipt);return
                    if op=='uploadEnd' and self.upload_scope and self.upload_scope[1]:
                        if self.destination(self.upload_scope)!=self.inbox.root:raise ValueError()
                    answer=self.inbox.step(msg)
                    if self.journal:
                        if op=='uploadBegin':self.journal.begin(self.inbox,self.upload_scope)
                        elif op in ('uploadCancel','uploadEnd'):self.journal.forget(key)
                    if answer and 'token' in answer:
                        if len(self.receipts)>=128:self.receipts.pop(next(iter(self.receipts)))
                        self.file_scopes[answer['token']]=self.upload_scope
                        answer['projectFile']=bool(self.upload_scope[1])
                        self.receipts[key]=(answer,self.inbox.files[answer['token']],self.upload_scope)
                    if answer:self.emit('upload',**answer)
                except Exception as e:
                    self.inbox.cancel();logging.info('upload refused %s',type(e).__name__)
                    reason='电脑磁盘或目录不可写' if isinstance(e,OSError) else '本次连接上传量已达上限，请重新同步' if isinstance(e,OverflowError) or len(self.inbox.files)>=24 or self.inbox.total+int(msg.get('size') or 0)>512<<20 else '请检查文件名、大小和所在项目'
                    self.emit('upload',key=msg.get('key'),error=True,reason=reason)
                return
            if op=='load':
                try:return await self.load(msg.get('project',''))
                except Exception as e:
                    logging.info('index page: %s',type(e).__name__);self.emit('indexError');return
            if op in ('browse','mkdir'):return await self.browse(msg)
            if op in ('archives','manageThread','prepareDelete'):return await self.management(msg)
            if op=='rename':return await self.rename(msg)
            if op=='create':return await self.create(msg)
            if op in ('new','start'):return await self.submit(msg)
            if op=='locate':
                if not isinstance(tid,str) or not tid:raise Notice('缺少对话编号。')
                session=self.session
                found=await self.rpc('thread/list',**self.thread_query(includedThreadIds=[tid],limit=1))
                if session is not self.session:return
                if not found['data'] or found['data'][0]['id']!=tid:raise Notice('未找到原对话，请返回项目列表。')
                self.emit('located',row=self.row(found['data'][0]));self.rows=list(self.rows_by_id.values());return
            if op=='compact':
                if not tid or tid!=self.current or tid not in self.allowed or self.live:raise Notice('请等待当前任务结束。')
                session=self.session
                result=await self.rpc('thread/resume',threadId=tid,excludeTurns=True)
                if session is not self.session:return
                if self.live or result['thread']['status']['type']=='active':raise Notice('已有任务正在运行，暂不压缩。')
                await self.rpc('thread/compact/start',threadId=tid)
                if session is self.session:self.emit('info',text='已请求压缩，等待电脑更新用量。')
                return
            if op not in {'open','older','commands','commandDetail','respond','steer','interrupt','answer'}:raise Notice('不支持的操作。')
            if op=='open' and tid not in self.allowed:raise Notice('请重新选择对话。')
            if op=='older':
                try:await super().handle(msg)
                except Exception:self.emit('historyError',tid=tid,rev=self.revision)
                return
            if op=='interrupt' and tid==self.current and tid in self.allowed:
                # A task can end between pressing Stop and reaching turn/interrupt.
                # Refresh the actual state, never retry against a newer turn.
                epoch=self.epoch
                if self.live and self.live==msg.get('turn'):
                    try:
                        await self.rpc('turn/interrupt',threadId=tid,turnId=self.live)
                        return  # turn/completed updates the editor and schedules a tail-only sync.
                    except Exception:logging.info('Interrupt raced with task update; syncing')
                if epoch is self.epoch and tid==self.current:await self.snapshot(tid)
                return
            if op=='answer':
                tag=msg['id'];rid,live,ts=self.approvals[tag]
                request=self.requests[tag];choice=msg.get('choice','accept' if msg.get('allow') is True else 'decline')
                if time.monotonic()-ts>90:
                    self.finish_request(tag);raise RuntimeError('expired')
                if (not self.live and request[4].get('form') is None) or tid!=self.current or tid!=request[1] or tid not in self.allowed or live!=self.live or live!=(msg.get('turn') or ''):raise RuntimeError('expired')
                result=prompts.response(request[4],request[5],choice,msg.get('values',{}))
                await self.up.send(json.dumps(dict(id=rid,result=result)))
                self.finish_request(tag);return
            if op=='open':self.refresh_policy=msg.get('checkPolicy') is True
            await super().handle(msg)
        except Notice as exc:self.emit('error',text=str(exc))
