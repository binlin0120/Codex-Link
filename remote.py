"""Small, allowlisted phone adapter, bound to the connected desktop WebSocket."""
import asyncio as aio, json, logging, secrets, time, contextlib, zlib, base64

import hashlib
from transfers import preview,local_preview
from pathlib import Path
from activity_cards import Cards,display_user,Timeline

class Remote:
    def __init__(self):
        self.up=self.phone=None
        self.pending={}
        self.cards=Cards(self)
        self.clear()

    def clear(self):
        if getattr(self,'timer',None):self.timer.cancel()
        self.timer=self.batch=None
        self.epoch=object()
        self.before=None
        self.images={};self.image_cache={};self.known=set();self.incremental=False
        self.user_turn='';self.compacting={};self.revision=0;self.merge_turn=False;self.partial_turn=''
        self.current=''
        self.live=''
        self.allowed=set()
        self.rows=[]
        self.paged=False
        self.inline=False
        self.timeline=Timeline()
        self.pages=[]
        self.cursor=''
        self.approvals={}


    def flush(self):
        if self.timer:self.timer.cancel()
        batch,self.batch,self.timer=self.batch,None,None
        if batch:self.emit('delta',**batch)

    def stream(self,tid,item,text):
        if not text:return
        if self.batch and (self.batch['tid'],self.batch['id'])!=(tid,item):self.flush()
        if not self.batch:
            self.batch=dict(tid=tid,id=item,text='')
            self.timer=aio.get_running_loop().call_later(.065,self.flush)
        self.batch['text']+=text
        if len(self.batch['text'])>=480:self.flush()

    def emit(self,op,**args):
        if self.batch:self.flush()
        if self.phone and not self.phone.is_closing():
            if self.phone.transport.get_write_buffer_size()>4*1024*1024:
                self.phone.close()
                return
            raw=json.dumps(dict(op=op,**args),ensure_ascii=False,separators=(',',':')).encode()
            wire=raw
            if op!='image' and len(raw)>700 and getattr(self,'z1',False):
                zipped=b'~'+base64.b64encode(zlib.compress(raw,3))
                if len(zipped)<len(raw):wire=zipped
            if op in ('catalog','threads','snapshot','older'):
                logging.info('phone: tx %s bytes=%d wire=%d',op,len(raw),len(wire))
            self.phone.write(wire+b'\n')

    def connect_desktop(self,up,pid):
        self.up=up
        self.cards=Cards(self)
        self.pid=pid
        self.clear()
        self.status()

    def disconnect_desktop(self,up):
        if up is self.up:
            self.up=None
            for fut in list(self.pending.values()):
                if not fut.done():fut.set_exception(ConnectionError())
            self.clear()
            self.status()

    def status(self):
        self.emit('status',ready=self.up is not None,label=('已共享 · 服务 '+str(self.pid)) if self.up else '已配对 · 等待电脑共享启动')

    async def rpc(self,method,**params):
        if not self.up:raise ConnectionError()
        seq='link-'+secrets.token_hex(16)
        fut=self.pending[seq]=aio.get_running_loop().create_future()
        try:
            await self.up.send(json.dumps(dict(id=seq,method=method,params=params)))
            return await aio.wait_for(fut,25)
        finally:self.pending.pop(seq,None)

    def observe(self,up,desktop,msg):
        if self.up is not up:return False
        rid=msg.get('id')
        m=msg.get('method')
        p=msg.get('params') or {}
        if not desktop and not m and rid in self.pending:
            fut=self.pending[rid]
            if not fut.done():
                if 'error' in msg:fut.set_exception(RuntimeError('request failed'))
                else:fut.set_result(msg.get('result',{}))
            return True
        try:self.cards.track(up,desktop,msg)
        except Exception as exc:logging.warning('activity skipped %s',type(exc).__name__)
        if not self.phone:return False
        if (desktop and not m) or m=='serverRequest/resolved':
            resolved=rid if desktop else p.get('requestId')
            for tag,(request,_,_) in list(self.approvals.items()):
                if request==resolved:
                    self.approvals.pop(tag,None)
                    self.emit('resolved',tid=self.current,id=tag)
        if desktop and m=='thread/compact/start' and self.current and p.get('threadId')==self.current:
            self.emit('compactRequested',tid=self.current)
        if desktop or not self.current or p.get('threadId')!=self.current:return False
        tid=self.current
        turn=p.get('turn') or {}
        if m=='turn/started':
            self.live=turn.get('id','')
            self.emit('turn',tid=tid,turn=self.live)
            self.nframes=0
        elif m=='item/agentMessage/delta':
            self.nframes=getattr(self,'nframes',0)+1
            self.stream(tid,p.get('itemId'),p.get('delta',''))
        elif m=='item/completed' and p.get('item',{}).get('type')=='userMessage':
            self.user_turn=p.get('turnId') or self.live
            self.emit('user',tid=tid,**self.user_event(p['item'],self.user_turn))
        elif (m in ('item/started','item/completed') and (p.get('item') or {}).get('type')=='contextCompaction') or m=='thread/compacted':
            self.timeline.split()
            ct=p.get('turnId') or self.live
            cid=(p.get('item') or {}).get('id')
            state='busy' if m=='item/started' else ('auto' if ct and self.user_turn==ct else 'done')
            if cid:self.compacting[cid]=state
            self.emit('compaction',tid=tid,cid=cid,cturn=ct,compact=state)
        elif m=='item/completed' and p.get('item',{}).get('type')=='imageView':
            self.timeline.split()
            self.emit('viewed',tid=tid,**self.user_event(p['item'],p.get('turnId') or self.live))
        elif m=='turn/completed':
            logging.info('phone: turn finished status=%s frames=%d',turn.get('status'),getattr(self,'nframes',0))
            self.live='';self.approvals.clear()
            self.emit('turn',tid=tid,turn='',failed=turn.get('status')=='failed',interrupted=turn.get('status')=='interrupted')
            aio.create_task(self.reconcile(tid,turn.get('id'),self.epoch))

        return False

    @staticmethod
    def text(i):
        return ''.join(x.get('text','') for x in i.get('content',[]) if x.get('type')=='text')

    async def reconcile(self,tid,turn_id,epoch):
        await aio.sleep(.25)
        if self.current==tid and not self.live and self.up and self.epoch is epoch:
            try:await self.snapshot(tid,turn_id)
            except Exception:self.emit('error',text='同步失败，请重新打开对话。')

    def user_event(self,item,turn):
        if item.get('type')=='imageView':
            tag=hashlib.sha256(json.dumps([self.current,turn,item['id'],item['path']]).encode()).hexdigest()[:28]
            if tag not in self.images and len(self.images)>=512:self.images.pop(next(iter(self.images)))
            self.images[tag]=(None,'',item['path'])
            return dict(viewed=[tag],vt=turn)
        text=display_user(self.text(item));images=[]
        for i,x in enumerate(item.get('content',[])):
            if x.get('type') not in ('image','localImage'):continue
            ref=x.get('imageRef') or dict(turnId=turn,itemId=item.get('id'),index=i)
            params={k:ref[k] for k in ('turnId','itemId','index','sourceKey') if k in ref}
            tag=hashlib.sha256(json.dumps([self.current,params],sort_keys=True).encode()).hexdigest()[:28]
            url=x.get('url') or ''
            if tag not in self.images and len(self.images)>=512:self.images.pop(next(iter(self.images)))
            path=x.get('path') if x.get('type')=='localImage' else None
            inline=url if url.startswith('data:image/') and len(url)<(24<<20) else ''
            if inline:
                budget=32<<20
                for prior,(request,source,local) in reversed(self.images.items()):
                    if prior!=tag and source:
                        if len(source)+len(inline)>budget:self.images[prior]=(request,'',local)
                        else:budget-=len(source)
            self.images[tag]=(params,inline,path)
            images.append(tag)
        return dict(me=True,text=text,**({'images':images} if images else {}))

    async def image(self,msg):
        tid=msg['tid'];key=msg['key'];big=msg.get('big') is True;epoch=self.epoch
        try:
            params,data,path=self.images[key]
            if path and params is not None and not data:
                # Temp attachments can disappear after the thumbnail is displayed.
                # Reuse a bounded pair only while this desktop still reports that attachment.
                stamp=(tid,key,str(path));now=time.monotonic()
                self.image_cache={k:v for k,v in self.image_cache.items() if now-v[0]<900}
                cached=self.image_cache.get(stamp)
                if not cached:
                    pid=self.rows_by_id.get(tid,{}).get('project')
                    roots=[Path(v) for v in self.projects.get(pid,{}).get('paths',[])]
                    pair=await aio.to_thread(local_preview,path,roots+[self.inbox_root],big,attached=True,both=True)
                    if epoch is not self.epoch:return
                    cached=(now,pair);self.image_cache[stamp]=cached
                    while len(self.image_cache)>36 or sum(len(a)+len(b) for _,(a,b) in self.image_cache.values())>12<<20:
                        self.image_cache.pop(next(iter(self.image_cache)))
                out=cached[1][int(big)]
            elif path and params is None:
                pid=self.rows_by_id.get(tid,{}).get('project')
                roots=[Path(v) for v in self.projects.get(pid,{}).get('paths',[])]
                out=await aio.to_thread(local_preview,path,roots+[self.inbox_root],big,viewed=True)
            else:
                if not data:data=(await self.rpc('thread/images/read',threadId=tid,**params))['url']
                out=await aio.to_thread(preview,data,big)
        except Exception as e:
            logging.info('image unavailable: %s',type(e).__name__);out=''
        if epoch is self.epoch:self.emit('image',tid=tid,key=key,big=big,src=out)

    @staticmethod
    def pages_for(messages,first=32768):
        pages=[];page=[];budget=first
        for msg in reversed(messages):
            cost=len(msg.get('text','').encode())+128
            if page and (budget<cost or len(page)>=48):
                pages.append(page[::-1]);page=[];budget=32768
            page.append(msg);budget-=cost
        if page:pages.append(page[::-1])
        return pages or [[]]

    def pack_events(self,events):
        if not self.incremental:return events
        packed=[]
        for e in events:
            key=hashlib.sha256(json.dumps(e,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:24]
            packed.append(dict(ref=key) if key in self.known else dict(e,hash=key))
        return packed

    def history(self,turns):
        events=self.timeline.history(turns,self.text,project=self.user_event)
        for e in events:
            if e.get('compact') and e['cid'] in self.compacting and e['cturn']==self.live:
                e['compact']=self.compacting[e['cid']]
        return events

    def emit_rows(self,offset=0):
        rows=self.rows[offset:offset+6] if self.paged else self.rows
        end=offset+len(rows)
        self.emit('list',rows=rows,offset=offset,more=end if end<len(self.rows) else 0)
        logging.info('phone: sent recent list count=%d service=%s',len(rows),self.pid)

    async def snapshot(self,tid,tail=None):
        epoch=self.epoch
        started=time.monotonic()
        before=None
        if self.inline:
            try:
                page=await self.rpc('thread/turns/list',threadId=tid,itemsView='full',limit=1,sortDirection='desc',deferImages=True)
                turns=page['data'][::-1]
                before=page.get('nextCursor')
                th=dict(id=tid,name=next((x['title'] for x in self.rows if x['id']==tid),''))
            except (KeyError,RuntimeError):
                logging.info('phone: paged RPC unavailable, using legacy read')
                th=(await self.rpc('thread/read',threadId=tid,includeTurns=True))['thread']
                turns=th.get('turns',[])
        else:
            th=(await self.rpc('thread/read',threadId=tid,includeTurns=True))['thread']
            turns=th.get('turns',[])
        if th['id']!=tid or self.current!=tid or self.epoch is not epoch:return
        # A final snapshot used to discard every earlier page, forcing a visible reload.
        # Reconcile only the finished turn; retain its predecessors and their cursor.
        if tail and self.inline and self.merge_turn and self.pages and self.partial_turn!=tail:
            if self.live or not turns or turns[-1]['id']!=tail or turns[-1]['status']=='inProgress':return
            events=self.history(turns[-1:])
            if len(events)<=1000 and sum(len(e.get('text','').encode())+256 for e in events)<=524288:
                self.emit('snapshot',tid=tid,tail=tail,turn='',interrupted=turns[-1]['status']=='interrupted',
                          messages=self.pack_events(events),rev=self.revision,timeline=True,older=self.cursor)
                return
        self.before=before
        self.turns_left=10000-len(turns)
        last=turns[-1] if turns else {}
        self.live=last['id'] if last.get('status')=='inProgress' else ''
        messages=[]
        total=0
        self.timeline=Timeline()
        if self.inline:
            self.images={};self.revision+=1
            if any(i['type']=='userMessage' for i in last.get('items',[])):self.user_turn=last['id']
            messages=self.history(turns)[::-1]
        for t in ([] if self.inline else reversed(turns[-25:])):
            for i in reversed(t.get('items',[])):
                if i['type'] not in ('agentMessage','userMessage'):continue
                text=display_user(self.text(i)) if i['type']=='userMessage' else i.get('text','')
                if text and total<60000:
                    messages.append(dict(text=text[:60000],me=i['type']=='userMessage'))
                    total+=len(text)
        self.pages=self.pages_for(messages[::-1]) if self.paged else [messages[::-1]]
        self.partial_turn=self.live if len(self.pages)>1 else ''
        self.remaining=8000000-sum(len(x.get('text','')) for x in messages)
        self.cursor=self.next_cursor()
        logging.info('phone: snapshot prepared in %d ms, turns=%d',(time.monotonic()-started)*1000,len(turns))
        self.emit('snapshot',tid=tid,lastId=last.get('id'),turn=self.live,interrupted=last.get('status')=='interrupted',
                  messages=self.pack_events(self.pages[0]),rev=self.revision,timeline=self.inline,older=self.cursor,name=(th.get('name') or '')[:48])
        self.cards.snapshot(tid,last)
        logging.info('phone: history pages=%d firstPageBytes=%d',len(self.pages),sum(len(x.get('text','').encode()) for x in self.pages[0]))

    def next_cursor(self):
        more=len(self.pages)>1 or (self.before and self.turns_left>0 and self.remaining>0)
        return secrets.token_hex(8) if more else ''

    async def older(self,tid,token):
        # Never make the first screen wait for older turns or their command output.
        while len(self.pages)==1 and self.before and self.turns_left>0 and self.remaining>0:
            before=self.before
            res=await self.rpc('thread/turns/list',threadId=tid,itemsView='full',limit=min(3,self.turns_left),cursor=before,sortDirection='desc',deferImages=True)
            if self.current!=tid or token!=self.cursor:return
            turns=res['data'][::-1]
            self.before=res.get('nextCursor') if turns and res.get('nextCursor')!=before else None
            self.turns_left-=len(turns)
            tail=self.timeline.tail
            try:events=self.history(turns)
            finally:self.timeline.tail=tail
            self.remaining-=sum(len(x.get('text','')) for x in events)
            if events:self.pages.extend(self.pages_for(events))
        if len(self.pages)>1:
            self.pages.pop(0)
            events=self.pages[0]
        else:events=[]
        self.cursor=self.next_cursor()
        self.emit('older',tid=tid,messages=self.pack_events(events),rev=self.revision,timeline=self.inline,older=self.cursor)

    async def handle(self,msg):
        op=msg.get('op')
        if op=='pong' or not self.up:return
        tid=msg.get('tid')
        if op=='rows':
            offset=msg.get('offset')
            if self.current or not self.paged or type(offset)!=int or not 0<offset<len(self.rows):raise ValueError()
            self.emit_rows(offset)
            return
        if op=='list' or (op=='open' and not self.allowed):
            self.clear()
            self.paged=msg.get('paged') is True
            self.inline=self.paged and msg.get('timeline') is True
            epoch=self.epoch
            res=await self.rpc('thread/list',limit=40,archived=False)
            if epoch is not self.epoch:return
            rows=[dict(id=t['id'],title=(t.get('name') or t.get('preview') or '未命名对话')[:90]) for t in res['data']]
            self.rows=rows
            self.allowed={r['id'] for r in rows}
            if op=='open' and tid in self.allowed:
                self.current=tid
                await self.snapshot(tid)
                return
            self.emit_rows()
            return
        if not tid or tid not in self.allowed:raise RuntimeError('invalid selection')
        if op in ('older','open'):
            known=msg.get('known')
            self.incremental=isinstance(known,list) and len(known)<=420
            self.known=set(known) if self.incremental else set()
        if op=='older':
            if self.incremental and msg.get('rev')!=self.revision:return
            if tid!=self.current or not self.cursor or msg.get('cursor')!=self.cursor:raise ValueError()
            await self.older(tid,msg['cursor'])
            return
        if op=='open':
            self.approvals.clear()
            self.flush()
            self.live=self.cursor=self.user_turn=''
            self.compacting.clear()
            self.epoch=object()
            self.current=tid
            await self.snapshot(tid)
            logging.info('phone: opened conversation, active=%s',bool(self.live))
            return
        if tid!=self.current or (msg.get('turn') or '')!=self.live:raise RuntimeError('expired turn')
        if op in ('commands','commandDetail') and self.inline:
            self.timeline.request(self,msg)
            return
        if op=='commands':
            self.cards.post('commands',rows=list(self.cards.commands.values()))
            return
        if op=='respond':
            await self.cards.answer(msg)
            return
        if op in ('start','steer'):
            text=msg.get('text','').strip()
            if not 0<len(text)<=4000:raise RuntimeError('size')
            inputs=[dict(type='text',text=text,text_elements=[])]
            if op=='start' and not self.live:
                v=await self.rpc('thread/resume',threadId=tid,excludeTurns=True)
                if self.live or v['thread']['status']['type']=='active':raise RuntimeError('busy')
                await self.rpc('turn/start',threadId=tid,input=inputs)
            elif op=='steer' and self.live:
                await self.rpc('turn/steer',threadId=tid,expectedTurnId=self.live,input=inputs)
            else:raise RuntimeError('state')
            self.emit('sent',tid=tid)
        elif op=='interrupt' and self.live:
            await self.rpc('turn/interrupt',threadId=tid,turnId=self.live)
        elif op=='answer' and self.live:
            rid,t,ts=self.approvals.pop(msg['id'])
            if t!=self.live or time.monotonic()-ts>90:raise RuntimeError('expired')
            await self.up.send(json.dumps(dict(id=rid,result=dict(decision='accept' if msg.get('allow') is True else 'decline'))))
        else:raise RuntimeError('unsupported')
        logging.info('phone: submitted %s',op)

    def heartbeat(self):
        self.emit('ping')

    async def serve(self,r,w):
        if self.phone:self.phone.close()
        self.phone=w;self.z1=False;self.clear();self.status()
        # Do not wait for a read timeout: phone keepalives can otherwise suppress
        # every server ping and trip the phone receive deadline while idle.
        async def heartbeat():
            while self.phone is w:
                await aio.sleep(5)
                if self.phone is w:self.heartbeat()
        beat=aio.create_task(heartbeat())
        try:
            while self.phone is w:
                b=await aio.wait_for(r.readline(),75)
                if not b or self.phone is not w:break
                try:
                    msg=json.loads(b)
                    if msg.get('op')=='unpair' and hasattr(self,'unpair'):
                        self.unpair();self.emit('unpaired');await w.drain();break
                    if msg.get('op')=='catalog':self.z1=msg.get('codec')=='z1'
                    if msg.get('op')=='ack':
                        if msg.get('kind') in ('catalog','threads','snapshot','older') and type(msg.get('ms')) is int:
                            logging.info('phone: rx ack %s elapsed=%d ms',msg['kind'],msg['ms'])
                        continue
                    await self.handle(msg)
                except Exception as e:
                    logging.warning('phone request %s',type(e).__name__)
                    if self.phone is w:self.emit('error',text='操作未确认或状态已变化，请刷新核对。未自动重发。')
        finally:
            beat.cancel()
            with contextlib.suppress(aio.CancelledError):await beat
            if self.phone is w:self.phone=None;self.clear()
