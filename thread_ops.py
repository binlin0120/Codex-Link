"""Only manage listed threads from the authenticated account. Never delete local files directly."""
import logging, secrets, time
from controls095 import Notice
from activity_cards import display_user

class ThreadOps:
    def reset_management(self):
        self.archives={};self.archive_cursor=None;self.managing=None;self.delete_check=None

    def archived_row(self,t):
        row=dict(id=t['id'],title=(t.get('name') or display_user(t.get('preview') or '') or '新对话')[:90],project=t.get('projectId') or '',archived=True)
        self.archives[t['id']]=row
        return row

    def retire(self,tid):
        self.latest_reply.pop(tid,None);self.previews.pop(tid,None)
        self.rows_by_id.pop(tid,None);self.allowed.discard(tid);self.rows=list(self.rows_by_id.values())
        self.thread_paths.pop(tid,None);self.observed_policy.pop(tid,None);self.usage.pop(tid,None)
        for tag,entry in list(self.requests.items()):
            if entry[1]==tid:self.finish_request(tag)
        if self.current==tid:
            self.current=self.live=self.cursor='';self.clear_permit();self.epoch=object();self.images.clear();self.pages=[]

    def external_change(self,tid,method):
        if tid not in self.allowed and tid not in self.archives:return
        action={'thread/archived':'archive','thread/deleted':'delete','thread/unarchived':'restore'}[method]
        if action=='archive' and tid in self.archives and tid not in self.allowed:return
        if action=='archive' and tid in self.rows_by_id:self.archives[tid]=dict(self.rows_by_id[tid],archived=True)
        elif action!='archive':self.archives.pop(tid,None)
        self.retire(tid);self.emit('managed',target=tid,action=action,external=True)

    async def management(self,msg):
        session=self.session;op=msg['op'];tid=msg.get('target');action=msg.get('action')
        try:
            if op=='archives':
                more=msg.get('more') is True;cursor=self.archive_cursor if more else None
                if more and not cursor:raise Notice('没有更多归档记录。')
                args=self.thread_query(limit=40);args['archived']=True
                if cursor:args['cursor']=cursor
                page=await self.rpc('thread/list',**args)
                if session is not self.session:return
                if not more:self.archives.clear()
                self.archive_cursor=page.get('nextCursor')
                self.emit('archives',rows=[self.archived_row(t) for t in page['data']],append=more,more=bool(self.archive_cursor));return
            if not isinstance(tid,str) or action not in ('archive','restore','rename','delete'):raise Notice('操作无效。')
            archived=msg.get('archived') is True
            row=(self.archives if archived else self.rows_by_id).get(tid)
            if not row or (not archived and tid not in self.allowed) or (action!='delete' and archived!=(action=='restore')):raise Notice('对话状态已变化，请刷新。')
            if op=='prepareDelete' and action!='delete':raise Notice('操作无效。')
            args=self.thread_query(limit=1,includedThreadIds=[tid]);args['archived']=archived
            records=(await self.rpc('thread/list',**args))['data']
            if session is not self.session:return
            if not records or records[0]['id']!=tid:raise Notice('原对话不在此列表中，请刷新。')
            t=records[0];title=(t.get('name') or display_user(t.get('preview') or '') or '新对话')[:90]
            if action in ('archive','delete') and ((t.get('status') or {}).get('type')=='active' or (self.current==tid and self.live) or row.get('pending') or row.get('active')):raise Notice('请先结束当前任务，再管理对话。')
            if op=='prepareDelete':
                token=secrets.token_hex(16);self.delete_check=(tid,archived,title,token,time.monotonic()+45)
                self.emit('deleteCheck',target=tid,title=title,token=token);return
            if action=='delete':
                challenge=self.delete_check;self.delete_check=None
                if not challenge or challenge[:3]!=(tid,archived,title) or time.monotonic()>=challenge[4] or msg.get('token')!=challenge[3]:raise Notice('删除确认已失效，请重新核对。')
            self.managing=tid;newrow=None
            if action=='rename':
                name=msg.get('name')
                if not isinstance(name,str) or not name.strip() or len(name)>90 or not name.isprintable():raise Notice('请输入 1 到 90 个可见字符。')
                await self.rpc('thread/name/set',threadId=tid,name=name.strip())
                if session is not self.session:return
                row['title']=name.strip();newrow=row
            else:
                method={'archive':'thread/archive','restore':'thread/unarchive','delete':'thread/delete'}[action]
                result=await self.rpc(method,threadId=tid)
                if session is not self.session:return
                if action=='restore':
                    if result['thread']['id']!=tid:raise Notice('恢复结果不匹配，请刷新。')
                    self.archives.pop(tid,None);newrow=self.row(result['thread']);self.rows=list(self.rows_by_id.values())
                else:
                    if action=='archive':self.archives[tid]=dict(row,archived=True)
                    else:self.archives.pop(tid,None)
                    self.retire(tid)
            self.emit('managed',target=tid,action=action,row=newrow)
        except Exception as exc:
            logging.info('Management %s: %s',op,type(exc).__name__)
            if session is self.session:self.emit('manageError',text=str(exc) if isinstance(exc,Notice) else '电脑未确认操作，请刷新核对。未自动重试。')
        finally:
            if session is self.session:self.managing=None
