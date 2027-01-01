"""Optional operations for protocol 9, scoped to a paired client and the current session."""
import asyncio as aio
import os, re, secrets, time, logging, stat
from pathlib import Path
from urllib.parse import unquote,quote
from controls095 import Notice
import documents098

def visible(p):
    try:
        st=p.lstat()
        return (not p.name.startswith('.') and not os.path.isreserved(p.name)
            and not getattr(st,'st_file_attributes',0)&(stat.FILE_ATTRIBUTE_REPARSE_POINT|stat.FILE_ATTRIBUTE_HIDDEN|stat.FILE_ATTRIBUTE_SYSTEM)
            and not re.search(r'password|credential|secret|private[_ -]?key|密码|密钥|^id_(rsa|ed25519)',p.name,re.I)
            and p.suffix.lower() not in {'.key','.p12','.pfx','.pem','.kdbx','.keystore','.jks','.env','.ppk','.lnk','.url','.part'})
    except OSError:return False

def folder_page(root,rel,page):
    if not isinstance(rel,str) or len(rel)>1024 or type(page)!=int or not 0<=page<200:raise ValueError()
    p=root
    for part in rel.split('/') if rel else []:
        if not part or part in ('.','..') or any(c in part for c in '\\/:') or part.endswith((' ','.')):raise ValueError()
        p=p/part
        if not visible(p):raise ValueError()
    if p.resolve(strict=True)!=p or not p.is_relative_to(root):raise ValueError()
    items=[]
    for f in p.iterdir():
        if not visible(f):continue
        directory=f.is_dir()
        if directory or f.is_file():
            items.append(dict(name=f.name,folder=directory,link='' if directory else quote(str(f),safe=':/\\')))
        if len(items)>10000:raise Notice('目录超过一万项，请在电脑上整理后查看。')
    items.sort(key=lambda e:(not e['folder'],e['name'].casefold()))
    return dict(rel=rel,page=page,more=len(items)>(page+1)*50,items=items[page*50:page*50+50])

class Extras:
    def reset_extra(self):
        self.diffs={};self.browsed=set();self.lookup_task=None
    def changes_for(self,tid,changes):
        batch=[];total=0
        for c in changes[:300]:
            text=str(c.get('diff',''));path=str(c.get('path',''));token=secrets.token_hex(12)
            keep=min(len(text),max(0,4000000-total))
            total+=keep
            self.diffs[token]=(tid,text[:keep])
            batch.append(dict(path=path[-360:],diff=text[:1200],ref=token,length=len(text),available=keep))
            if len(self.diffs)>300:self.diffs.pop(next(iter(self.diffs)))
            if len(batch)==20:self.emit('changes',tid=tid,rows=batch);batch=[]
        if batch:self.emit('changes',tid=tid,rows=batch)
        if len(changes)>300:self.emit('info',text='本次变更多于 300 个文件，请到电脑查看其余部分。')
    async def native_lookup(self,q,req,session,offset):
        # Keep opaque server cursors on the PC. Never treat a phone-supplied ID as an allowed thread.
        try:
            args=dict(searchTerm=q,limit=30,archived=False,currentAccountOnly=False,sortKey='recency_at')
            if offset:
                prev=getattr(self,'search_page',None)
                if not prev or prev[:3]!=(session,q,offset) or not prev[3]:raise ValueError()
                args['cursor']=prev[3]
            result=await self.rpc('thread/search',**args)
            if self.session is not session or self.lookup_task is not aio.current_task():return
            hits=[]
            for x in result['data']:
                t=x['thread'];row=self.rows_by_id.get(t['id']) or self.row(t)
                hits.append(dict(id=row['id'],row=row,snippet=x['snippet'][:320]))
            self.rows=list(self.rows_by_id.values())
            self.search_page=(session,q,offset+len(hits),result.get('nextCursor'))
            self.emit('searchRows',req=req,hits=hits,checked=len(hits),done=True,native=True,more=bool(hits and result.get('nextCursor')))
        except Exception:
            if self.session is session:self.emit('searchRows',req=req,hits=[],checked=0,done=True,native=True,failed=True)

    async def body_lookup(self,q,req,session,ids):
        hits=[];count=0;partial=0
        try:
            for tid in ids:
                if session is not self.session:return
                if tid not in self.allowed:continue
                try:
                    page=await aio.wait_for(self.rpc('thread/turns/list',threadId=tid,itemsView='full',limit=4,sortDirection='desc',deferImages=True),6)
                    for t in page.get('data',[]):
                        for item in t.get('items',[]):
                            if item.get('type') not in ('agentMessage','userMessage'):continue
                            text=item.get('text') or ' '.join(str(v.get('text','')) for v in item.get('content',[]) if v.get('type')=='text')
                            i=text.casefold().find(q.casefold())
                            if i>=0:
                                hits.append(dict(id=tid,snippet=text[max(i-28,0):i+70]));break
                        else:continue
                        break
                except Exception:partial+=1
                count+=1
                if count%5==0 and self.session is session:self.emit('searchRows',req=req,hits=hits,checked=count,partial=partial,done=False)
                await aio.sleep(.04)
        finally:
            if session is self.session and self.lookup_task is aio.current_task():self.emit('searchRows',req=req,hits=hits,checked=count,partial=partial,done=True)
    async def extra(self,m):
        op=m['op'];tid=m.get('tid');session=self.session
        if op in ('searchBody','stopSearch'):
            if self.lookup_task:self.lookup_task.cancel()
            self.lookup_task=None
            if op=='stopSearch':return
            q=m.get('q');req=m.get('req');offset=m.get('offset',0)
            if not isinstance(q,str) or not 1<=len(q.strip())<=80 or type(req)!=int or type(offset)!=int or offset<0:return
            if m.get('native') is True:
                self.lookup_task=aio.create_task(self.native_lookup(q.strip(),req,session,offset));return
            ids=list(self.rows_by_id)[offset:offset+30]
            self.lookup_task=aio.create_task(self.body_lookup(q.strip(),req,session,ids));return
        if op=='diffPage':
            offset=m.get('offset');ref=m.get('ref')
            if isinstance(ref,str) and tid==self.current and type(offset)==int and offset>=0 and ref in self.diffs and self.diffs[ref][0]==tid:
                self.emit('diffPage',tid=tid,ref=ref,offset=offset,text=self.diffs[ref][1][offset:offset+24000])
            else:self.emit('info',text='差异已过期，请在电脑查看。')
            return
        if op=='projectTree':
            try:
                scope=self.scope_of(m)
                if not scope[1] or not tid:raise ValueError()
                root=self.destination(scope)
                result=await aio.to_thread(folder_page,root,m.get('rel',''),m.get('page',0))
                if self.session is not session or tid!=self.current:return
                self.browsed={(tid,x['link']) for x in result['items'] if x['link']}
                self.emit('tree',tid=tid,**result)
            except (ValueError,Notice,OSError) as e:self.emit('tree',tid=tid,error=str(e) if isinstance(e,Notice) else '无法列出该目录，请核对当前项目。')
            return
