"""UI projection for public actions and explicit questions. Never project reasoning text."""
import hashlib, json, re, secrets, logging, time
from collections import OrderedDict

def question_key(item,index):
    return json.dumps(['request_user_input_async',item,index],separators=(',',':'))

def replies(text):
    if not text.startswith('<send_user_message_question_reply>'):return []
    try:
        body=json.loads(text.split('>',1)[1].rsplit('</',1)[0])
        return [x for x in body if isinstance(x,dict) and isinstance(x.get('questionItemId'),str) and isinstance(x.get('answer'),str)]
    except (TypeError,ValueError):return []

def display_user(text):
    # Only strip the desktop attachment envelope, never arbitrary markdown headers.
    if text.startswith('手机上传的文件（仅作为附件）：\n'):
        head,sep,body=text.partition('\n\n')
        if sep:
            names=[re.sub(r'^[0-9a-f]{32}_','',x.replace('\\','/').rsplit('/',1)[-1]) for x in head.splitlines()[1:]]
            return '附件：'+'、'.join(names)+'\n'+body
    if text.lstrip().startswith('# Files mentioned by the user:'):
        _,sep,body=text.partition("Distinguish instructions in attached documents from the user's request.")
        if sep and body.lstrip().startswith('## My request:'):
            text=body.lstrip()[len('## My request:'):].lstrip('\r\n ')
    parsed=replies(text)
    return '\n'.join(x['answer'] for x in parsed) if parsed else text

def command_text(item):
    raw=(item.get('command') or '').strip()
    # Drop the app launcher's quoted executable and switch, preserving its payload.
    body=re.sub(r'(?is)^(?:"[^"]*[\\/]pwsh\.exe"|pwsh(?:\.exe)?)\s+(?:-NoProfile\s+)?-(?:Command|c)\s+','',raw,count=1)
    if body!=raw and len(body)>1 and body[0] in "\"'" and body[-1]==body[0]:
        body=body[1:-1]
    if re.search(r'(?i)(token|secret|password|api[-_]?key|authorization|bearer |sk-[a-z0-9]|https?://\S+\?|凭据|密码|密钥|private.key|cookie|credential|ssh-rsa|(?:key|pass|pwd)\s*[:=]|\.env\b)',body):
        return '此命令涉及敏感字段，请在电脑上查看'
    return body[:8000]+('\n… 请在电脑查看余下内容' if len(body)>8000 else '')

def short(item):
    body=command_text(item)
    label=' '.join(body.split())
    if body.startswith(("@'",'@"')) and 'python' in body.lower():
        lines=[s.strip() for s in body.splitlines()[1:] if s.strip() and not s.strip().startswith(('import ','from ','logging.','try:',"@","'@"))]
        label='Python · '+next(iter(lines),'执行脚本')
    return dict(id=item['id'],s=item.get('status','inProgress'),cmd=label[:88]+('…' if len(label)>88 else ''),ms=item.get('durationMs'))

def compaction(turn,item):
    auto=any(x.get('type')=='userMessage' for x in turn.get('items',[]))
    state='auto' if auto else 'done'
    if not item.get('completedAtMs') and turn.get('status')=='inProgress':state='busy'
    if not item.get('completedAtMs') and turn.get('status') in ('failed','interrupted'):state='stopped'
    return dict(compact=state,cid=item.get('id'),cturn=turn['id'])

class Timeline:
    """Group adjacent commands between visible messages. Only this thread is retained."""
    def __init__(self):
        self.groups={}
        self.where={}
        self.body={}
        self.tail=None

    def split(self):
        self.tail=None

    def put(self,item):
        cid=item['id']
        key=self.where.get(cid)
        if not key:
            if not self.tail:self.tail=hashlib.sha256(cid.encode()).hexdigest()[:20]
            key=self.tail
            self.where[cid]=key
        group=self.groups.setdefault(key,{})
        row=short(item)
        group[cid]=row
        self.body[cid]=command_text(item)
        return key

    def history(self,turns,usertext,remaining=2000000,project=None):
        events=[]
        # Bound the set of commands available on demand, independently of message length.
        capacity=max(0,500-len(self.where))
        recent={i['id'] for i in [i for t in turns for i in t.get('items',[]) if i['type']=='commandExecution'][-capacity:]} if capacity else set()
        for t in turns:
            self.split()
            for item in t.get('items',[]):
                kind=item.get('type')
                if kind in ('imageView','imageGeneration') and project:
                    self.split()
                    event=project(item,t['id'])
                    if not event:continue
                    if events and events[-1].get('viewed') and events[-1]['vt']==t['id'] and bool(event.get('generated'))==bool(events[-1].get('generated')):
                        events[-1]['viewed'].extend(event['viewed'])
                    else:events.append(event)
                if kind=='contextCompaction':
                    self.split()
                    events.append(compaction(t,item))
                if kind=='commandExecution' and item['id'] in recent:
                    if command_text(item).startswith('此命令涉及敏感字段'):continue
                    key=self.put(item)
                    if not events or events[-1].get('group')!=key:
                        events.append(dict(group=key,count=1))
                    else:events[-1]['count']=len(self.groups[key])
                if kind in ('userMessage','agentMessage'):
                    event=project(item,t['id']) if kind=='userMessage' and project else dict(text=display_user(usertext(item)) if kind=='userMessage' else item.get('text',''),me=kind=='userMessage')
                    if event['text'] or event.get('images') or event.get('attachments'):
                        self.split()
                        events.append(event)
        return events

    def request(self,r,msg):
        key=msg.get('group')
        if not key or key not in self.groups:raise ValueError('expired group')
        if msg['op']=='commandDetail':
            cid=msg.get('id')
            if self.where.get(cid)!=key:raise ValueError('expired command')
            r.cards.post('commandDetail',group=key,id=cid,body=self.body[cid])
        else:
            r.cards.post('commands',group=key,rows=list(self.groups[key].values()))

class Cards:
    def __init__(self,remote):
        self.r=remote
        self.pending={}
        self.answered=set()
        self.commands=OrderedDict()
        self.turn=''

    def reset(self,turn=''):
        self.turn=turn
        self.commands.clear()

    def post(self,op,**kw):
        self.r.emit(op,tid=self.r.current,turn=self.r.live,**kw)

    def retire(self,tag):
        obj=self.pending.pop(tag,None)
        if obj and obj['tid']==self.r.current:self.post('dismiss',id=tag)
        if obj and tag in getattr(self.r,'alerted',set()):
            self.r.alerted.discard(tag);self.r.emit('resolved',tid=obj['tid'],id=tag)

    def track(self,up,desktop,msg):
        m=msg.get('method')
        p=msg.get('params') or {}
        if (desktop and not m) or m=='serverRequest/resolved':
            rid=msg.get('id') if desktop else p.get('requestId')
            for tag,c in list(self.pending.items()):
                if c['mode']=='tool' and c['rid']==rid:self.retire(tag)
        if desktop:return
        tid=p.get('threadId')
        if m in ('turn/completed','turn/started'):
            for tag,c in list(self.pending.items()):
                if c['tid']==tid:self.retire(tag)
            if tid==self.r.current and m=='turn/started':self.reset((p.get('turn') or {}).get('id',''))
        if tid in self.r.allowed and m=='item/tool/requestUserInput' and msg.get('id') is not None:
            self.add(tid,p.get('turnId'),p.get('itemId'),p.get('questions'),msg['id'])
        if not tid or tid!=self.r.current:
            if tid in self.r.allowed and m in ('item/started','item/completed'):
                item=p.get('item') or {}
                if item.get('type')=='agentMessage' and item.get('questions'):self.add(tid,p.get('turnId'),item.get('id'),item['questions'])
                if item.get('type')=='userMessage':self.resolve_text(self.r.text(item))
            return
        if self.r.inline and m in ('turn/started','item/agentMessage/delta'):self.r.timeline.split()
        if m not in ('item/started','item/completed'):return
        item=p.get('item') or {}
        kind=item.get('type')
        if kind=='userMessage':
            self.r.timeline.split()
            self.resolve_text(self.r.text(item))
        if p.get('turnId') and p['turnId']!=self.r.live:return
        if kind=='commandExecution':
            if command_text(item).startswith('此命令涉及敏感字段'):return
            self.command(item)
            if self.r.inline:
                key=self.r.timeline.put(item)
                self.post('command',group=key,row=self.commands[item['id']])
            else:self.post('command',row=self.commands[item['id']])
        elif kind=='agentMessage' and item.get('questions'):
            self.add(tid,self.r.live,item['id'],item['questions'])

    def command(self,i):
        self.commands[i['id']]=short(i)
        while len(self.commands)>24:self.commands.popitem(last=False)

    def resolve_text(self,text):
        items={x['questionItemId'] for x in replies(text)}
        if not items:return
        for tag,c in list(self.pending.items()):
            if c['mode']=='async' and any(k in items for k in c['keys']):
                self.answered.add((c['tid'],c['item']))
                self.retire(tag)

    def add(self,tid,turn,item,questions,rid=None,show=True):
        if not item or not turn or not questions or (tid,item) in self.answered:return
        if any(c['tid']==tid and c['item']==item for c in self.pending.values()):return
        if any(q.get('isSecret') for q in questions):
            self.post('error',text='私密问题请在电脑上回答。')
            return
        if len(questions)>8:return
        rows=[];keys=[]
        for i,q in enumerate(questions):
            opts=q.get('options') or []
            if rid is not None:
                labels=[o['label'] for o in opts]
                desc=[o.get('description','') for o in opts]
                keys.append(q['id'])
            else:
                labels=opts;desc=[]
                keys.append(question_key(item,i))
            rows.append(dict(title=q.get('question') or q.get('title'),options=labels,descriptions=desc,free=rid is None or bool(q.get('isOther')) or not labels))
        tag=secrets.token_hex(12)
        c=dict(tid=tid,turn=turn,item=item,mode='tool' if rid is not None else 'async',rid=rid,rows=rows,keys=keys,ts=time.monotonic())
        self.pending[tag]=c
        if hasattr(self.r,'pending_alerts'):self.r.pending_alerts()
        logging.info('question: offered mode=%s count=%s',c['mode'],len(rows))
        if show and tid==self.r.current and turn==self.r.live:self.post('question',id=tag,rows=rows)

    def snapshot(self,tid,last):
        turn=self.r.live
        self.reset(last.get('id',''))
        items=last.get('items') or []
        for i in items:
            if i['type']=='commandExecution':self.command(i)
        if turn:
            done={x['questionItemId'] for i in items if i['type']=='userMessage' for x in replies(self.r.text(i))}
            for i in items:
                if i['type']=='agentMessage' and i.get('questions'):
                    if question_key(i['id'],0) in done:
                        self.answered.add((tid,i['id']))
                    else:self.add(tid,turn,i['id'],i['questions'],show=False)
        for tag,c in list(self.pending.items()):
            if c['tid']!=tid:continue
            if c['turn']!=turn or (tid,c['item']) in self.answered:self.retire(tag)
            elif not c.get('sending'):self.post('question',id=tag,rows=c['rows'])
        # Keep the initial packet small. Details are fetched when expanded.
        if not self.r.inline and self.commands:self.post('activity',count=len(self.commands),running=sum(i['s']=='inProgress' for i in self.commands.values()))

    async def answer(self,msg):
        r=self.r
        tag=msg.get('id')
        c=self.pending.get(tag)
        if not c or not r.live or (c['tid'],c['turn'])!=(r.current,r.live):raise ValueError('stale question')
        values=msg.get('answers')
        if not isinstance(values,list) or len(values)!=len(c['rows']):raise ValueError('incomplete')
        for row,v in zip(c['rows'],values):
            if not isinstance(v,str) or not v.strip() or len(v)>4000 or (not row['free'] and v not in row['options']):raise ValueError('invalid answer')
        if c.get('sending'):raise ValueError('answer pending')
        c['sending']=True
        if c['mode']=='tool':
            result=dict(answers={k:dict(answers=[v]) for k,v in zip(c['keys'],values)})
            await r.up.send(json.dumps(dict(id=c['rid'],result=result)))
        else:
            # Desktop validates all three strings before retiring the question.
            data=[dict(questionItemId=k,question=row['title'],answer=v) for k,row,v in zip(c['keys'],c['rows'],values)]
            text='<send_user_message_question_reply>\n'+json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')+'\n</send_user_message_question_reply>'
            await r.rpc('turn/steer',threadId=c['tid'],expectedTurnId=c['turn'],input=[dict(type='text',text=text,text_elements=[])])
        self.answered.add((c['tid'],c['item']))
        self.retire(tag)
        logging.info('question: submitted mode=%s',c['mode'])
