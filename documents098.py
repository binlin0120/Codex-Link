"""On-demand preview of explicit local Markdown links in assistant output."""
import base64,os,re,stat,hashlib,logging,zipfile
import xml.etree.ElementTree as ET
from transfers import preview
from pathlib import Path
from urllib.parse import unquote
from directories import local
from controls095 import Notice

LIMIT=256*1024
LINK=re.compile(r'(?<!!)\[[^\]\n]{0,512}\]\(([^()\r\n]{1,1024})\)')

def links(text):
    for chunk in text.split('```')[::2]:
        for line in chunk.splitlines():
            for match in LINK.finditer(re.sub(r'`[^`\n]*`','',line)):
                target=match[1]
                if re.match(r'^[\s\u200b-\u200f\ufeff]*/?[A-Za-z]:[\\/]',target):yield target

PART=256*1024
MAX=128<<20
TEXT=set('md markdown txt csv tsv log json jsonl xml html htm css js jsx ts tsx vue py java kt c cpp cc h hpp cs rs go sql sh ps1 toml ini yaml yml srt vtt rtf tex dart swift lua rb php bat cmd gradle properties diff patch svg'.split())
OFFICE={'docx','pptx','xlsx'}

def office(stream,ext):
    # Bounded text extraction only. Never unpack to disk or follow external targets.
    remaining=10<<20
    def xml(name):
        nonlocal remaining
        info=z.getinfo(name)
        if info.file_size>min(remaining,4<<20) or info.compress_type not in (0,8):raise ValueError()
        raw=z.read(info).decode('utf-8-sig');remaining-=info.file_size
        if '<!' in raw or '\0' in raw or raw.count('<')>140000:raise ValueError()
        return ET.fromstring(raw)
    def paragraphs(root):
        for p in root.iterfind('.//{*}p'):
            line=''.join(t.text or '' for t in p.iterfind('.//{*}t')).strip()
            if line:yield line
    def pages(folder,kind,part,tag):
        stem='sheet' if kind=='worksheet' else kind
        # Presentation order and workbook sheet order can differ from file numbering.
        try:
            refs={e.get('Id'):e.get('Target','') for e in xml(folder+'/_rels/'+part+'.xml.rels') if not e.get('TargetMode')}
            for el in xml(folder+'/'+part+'.xml').iterfind('.//{*}'+tag):
                rid=next((v for k,v in el.attrib.items() if k.endswith('}id')),None)
                target=refs.get(rid,'');name=target[1:] if target.startswith('/') else folder+'/'+target
                if re.fullmatch(folder+'/'+kind+r's/'+stem+r'\d+\.xml',name):yield name,el.get('name','')
        except KeyError:
            for name in sorted((v for v in z.namelist() if re.fullmatch(folder+'/'+kind+r's/'+stem+r'\d+\.xml',v)),key=lambda v:int(re.search(r'\d+',v)[0])):yield name,''
    lines=[];length=0
    def add(line):
        nonlocal length
        length+=len(line)+1
        if length>60000 or len(lines)>=2500:raise OverflowError()
        lines.append(line)
    # Bound metadata before ZipFile allocates the central directory.
    stream.seek(max(0,os.fstat(stream.fileno()).st_size-65557));end=stream.read();at=end.rfind(b'PK\x05\x06')
    if at<0 or int.from_bytes(end[at+10:at+12],'little')>4000 or int.from_bytes(end[at+12:at+16],'little')>2<<20:raise ValueError()
    with zipfile.ZipFile(stream) as z:
        try:
            if ext=='docx':
                for line in paragraphs(xml('word/document.xml')):add(line)
            elif ext=='pptx':
                for n,(name,_) in enumerate(pages('ppt','slide','presentation','sldId'),1):
                    if n>100:raise OverflowError()
                    add(f'\n第 {n} 页');start=length
                    for line in paragraphs(xml(name)):add(line)
                    if length==start:add('（本页没有可提取的文字）')
            else:
                strings=[''.join(t.text or '' for t in s.iterfind('.//{*}t')) for s in xml('xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in z.NameToInfo else []
                for n,(name,title) in enumerate(pages('xl','worksheet','workbook','sheet'),1):
                    if n>24:raise OverflowError()
                    add('\n工作表 · '+(title or str(n)))
                    for row in xml(name).iterfind('.//{*}row'):
                        values=[]
                        for c in row.iterfind('{*}c'):
                            ref=c.get('r','');value=c.findtext('{*}v','')
                            if c.get('t')=='s':value=strings[int(value)]
                            elif c.get('t')=='inlineStr':value=''.join(t.text or '' for t in c.iterfind('.//{*}t'))
                            elif not value and c.find('{*}f') is not None:value='='+c.findtext('{*}f','')
                            if value:values.append(ref+' '+value[:1200])
                            if len(values)>=48:values.append('…');break
                        if values:add('   |   '.join(values))
        except OverflowError:lines.append('… 预览已截断，请打开原文件。')
    return '\n'.join(lines).strip()

def describe(f,path,size):
    ext=path.suffix.lower()[1:];meta=dict(name=path.name,size=size)
    try:
        if ext in TEXT:
            data=f.read(LIMIT);sample=data[:96000]
            if b'\0' not in data:
                if size<=LIMIT and ext in ('md','markdown','txt'):
                    data.decode('utf-8-sig');meta['data']=base64.b64encode(data).decode('ascii')
                else:meta.update(text=sample.decode('utf-8-sig','replace'),partial=size>len(sample))
        elif ext in OFFICE and size<=32<<20:meta.update(text=office(f,ext),office=True)
        elif ext in ('png','jpg','jpeg','webp','gif') and size<=20<<20:
            img=preview('data:image/png;base64,'+base64.b64encode(f.read()).decode(),True)
            if len(img)<1800000:meta['image']=img
    except Exception as e:logging.info('Preview unavailable: %s',type(e).__name__)
    return meta

def read_document(root,target,offset=None,revision=None):
    try:
        raw=unquote(re.sub(r'^[\s\u200b-\u200f\ufeff]*/?','',target),errors='strict')
        if not re.fullmatch(r'[A-Za-z]:[\\/][^:\x00-\x1f<>"|?*]+',raw):raise ValueError()
        path=Path(raw);relative=path.relative_to(root)
        if not relative.parts or any(part.startswith('.') or part.endswith((' ','.')) or os.path.isreserved(part) for part in relative.parts):raise ValueError()
        if re.search(r'password|credentials?|secrets?|private[_ -]?key|密码|密钥|(?:^|[/\\])id_(?:rsa|ed25519)|[\u202a-\u202e\u2066-\u2069]',str(relative),re.I):raise ValueError()
        if path.suffix.lower() in ('.key','.p12','.pfx','.pem','.kdbx','.keystore','.jks','.env','.ppk','.lnk','.url'):raise ValueError()
        local(path.parent)
        def safe(st):
            return stat.S_ISREG(st.st_mode) and st.st_nlink==1 and not getattr(st,'st_file_attributes',0)&(stat.FILE_ATTRIBUTE_REPARSE_POINT|stat.FILE_ATTRIBUTE_HIDDEN|stat.FILE_ATTRIBUTE_SYSTEM)
        original=path.lstat()
        if not safe(original) or path.resolve(strict=True)!=path:raise ValueError()
        with path.open('rb') as stream:
            opened=os.fstat(stream.fileno())
            if not safe(opened) or not os.path.samestat(original,opened):raise ValueError()
            size=opened.st_size
            if size>MAX:raise Notice('文件超过 128 MB，请在电脑上打开。')
            def stamp(st):return hashlib.sha256(str((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)).encode()).hexdigest()
            version=stamp(opened)
            if offset is None:payload=describe(stream,path,size)
            else:
                if revision!=version:raise Notice('原文件已更改，请重新打开。')
                if type(offset)!=int or not 0<=offset<=size or offset%PART:raise ValueError()
                stream.seek(offset);data=stream.read(PART)
                if len(data)!=min(size-offset,PART):raise ValueError()
                payload=dict(offset=offset,chunk=base64.b64encode(data).decode('ascii'),size=size)
            if version!=stamp(os.fstat(stream.fileno())):raise Notice('文件正在更新，请重新打开。')
            return dict(payload,revision=version)
    except FileNotFoundError:raise Notice('文件已移动或删除，请在电脑核对。')
    except UnicodeError:raise Notice('仅支持 UTF-8 文本。')
    except (OSError,ValueError):raise Notice('文件不在当前项目内或没有读取权限。')
