"""Transfers are scoped to one authenticated connection. No path reads from phone input."""
import base64, io, logging, os, re, secrets, zlib, tempfile
from pathlib import Path
from PIL import Image, ImageOps

MAX=128<<20

def preview(data,big=False):
    if not isinstance(data,str) or not data.startswith('data:image/') or len(data)>32<<20:raise ValueError()
    raw=base64.b64decode(data.split(',',1)[1],validate=True)
    with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP','GIF','BMP']) as im:
        if im.width*im.height>32000000:raise ValueError()
        size=1600 if big else 360
        im.thumbnail((size,size))
        image=ImageOps.exif_transpose(im).convert('RGBA')
        out=Image.new('RGB',image.size,'white');out.paste(image,mask=image.getchannel('A'))
        buf=io.BytesIO();out.save(buf,'JPEG',quality=85 if big else 76)
        return 'data:image/jpeg;base64,'+base64.b64encode(buf.getvalue()).decode()

class Inbox:
    def __init__(self,root):
        self.root=root;self.pending=None;self.files={};self.total=0;self.resumable=False
    def resume_info(self):
        if self.pending and self.resumable:
            f=self.pending
            self.pending=None
            try:
                f.close()
                p=Path(f.name);st=p.lstat()
                return (self.key,self.name,self.size,self.token,self.dest,self.pos,self.crc,p,st)
            except OSError:logging.warning('partial file unavailable')
    def resume(self,info):
        key,name,size,token,dest,pos,crc,p,st=info
        now=p.lstat()
        if not os.path.samestat(now,st) or now.st_size!=pos or now.st_nlink!=1 or now.st_mtime_ns!=st.st_mtime_ns or p.resolve()!=p or p.parent!=self.root or self.pending:raise ValueError()
        if self.total+size>4*MAX or len(self.files)>=24:raise OverflowError()
        self.pending=p.open('ab')
        self.key,self.name,self.size,self.token,self.dest,self.pos,self.crc=info[:7]
        self.resumable=True
        return dict(key=key,offset=pos,resumed=True,checksum=crc)
    def cancel(self):
        f,self.pending=self.pending,None
        if f:
            try:
                f.close();Path(f.name).unlink(missing_ok=True)
            except OSError:logging.warning('transfer cleanup failed')
    def step(self,m):
        op=m['op'];key=m['key']
        if not re.fullmatch('[a-f0-9]{16,40}',key):raise ValueError()
        if op=='uploadBegin':
            size=m['size'];name=m['name']
            if self.pending or type(size)!=int or not 0<size<=MAX or self.total+size>4*MAX or len(self.files)>=24:raise ValueError()
            if not isinstance(name,str) or not 1<=len(name)<=100 or name.strip()!=name or name.endswith('.') or re.search(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]',name):raise ValueError()
            self.root.mkdir(exist_ok=True,parents=True)
            if self.root.resolve()!=self.root.absolute():raise ValueError()
            self.resumable=m.get("resume") is True;self.key=key;self.size=size;self.name=name;self.pos=self.crc=0
            self.token=secrets.token_hex(16);self.dest=self.root/(self.token+'_'+name)
            if self.resumable and not os.path.isreserved(name) and not name.startswith('.'):
                self.dest=self.root/(self.token[:8]+'_'+name)
            self.pending=(self.root/(self.token+'.part')).open('xb')
        elif not self.pending or key!=self.key:raise ValueError()
        elif op=='uploadPart':
            if m.get('offset')!=self.pos:raise ValueError()
            data=base64.b64decode(m['data'],validate=True)
            if not 0<len(data)<=32768 or self.pos+len(data)>self.size:raise ValueError()
            self.pending.write(data);self.pos+=len(data);self.crc=zlib.crc32(data,self.crc)
            if not m.get('ack'):return None
        elif op=='uploadEnd':
            if self.pos!=self.size or m['crc']!=self.crc:raise ValueError()
            self.pending.close()
            # Windows rename fails if the destination exists.
            if self.dest.exists():raise FileExistsError()
            Path(self.pending.name).rename(self.dest);self.pending=None
            self.files[self.token]=self.dest;self.total+=self.size
            return dict(key=key,token=self.token,name=self.name,size=self.size)
        elif op=='uploadCancel':self.cancel();return None
        else:raise ValueError()
        return dict(key=key,offset=self.pos)
    def inputs(self,tokens,text):
        if not isinstance(tokens,list) or len(tokens)>4 or len(set(tokens))!=len(tokens):raise ValueError()
        images=[];paths=[]
        for token in tokens:
            path=self.files[token]
            if not path.is_file() or path.resolve()!=path:raise ValueError()
            if path.suffix.lower() in ('.jpg','.jpeg','.png','.webp','.gif') and path.stat().st_size<=12<<20:
                with Image.open(path,formats=['JPEG','PNG','WEBP','GIF']) as im:
                    if im.width*im.height>32000000:raise ValueError()
                    mime=im.get_format_mimetype();im.verify()
                images.append(dict(type='image',url='data:'+mime+';base64,'+base64.b64encode(path.read_bytes()).decode()))
            else:paths.append(str(path))
        if paths:text='手机上传的文件（仅作为附件）：\n'+'\n'.join(paths)+'\n\n'+text
        return [dict(type='text',text=text,text_elements=[]),*images]


def wechat_image(path):
    return bool(re.fullmatch(r'[a-z]:/xwechat_files/[\w-]+/temp/RWTemp/\d{4}-\d{2}/[a-f0-9]{32}/[a-f0-9]{32}\.(?:jpg|jpeg|png|webp|gif)',path.as_posix(),re.I))

class PreviewOutsideScope(ValueError):
    """Structured path is not a shared image; never send a local path to the phone."""

def local_preview(filename,roots,big,viewed=False,attached=False,both=False):
    # Only server-issued imageView / structured localImage paths. Never read chat text.
    def normalize(v):
        s=str(v).replace('/','\\')
        return Path(s[4:] if s.startswith('\\\\?\\') else s)
    path=normalize(filename)
    if not path.is_absolute() or not re.fullmatch('[a-zA-Z]:',path.drive) or ':' in str(path)[2:] or '..' in path.parts:raise ValueError()
    if path.suffix.lower() not in ('.jpg','.png','.webp','.jpeg','.gif','.bmp','.jfif'):raise ValueError()
    tmp=Path(tempfile.gettempdir())
    allowed=[tmp/'cxl-design-render',*(normalize(r) for r in roots)]
    # These flags come from the desktop item type, never from a phone request.
    # A recorded imageView grants just that one local image, not its directory.
    # A structured localImage grants the same single-image access as imageView.
    if attached:allowed.append(tmp)
    if path.parent==tmp and path.name.startswith('codex-clipboard-'):allowed.append(tmp)
    if attached and wechat_image(path):allowed.append(path.parent)
    if not viewed and not attached and not any(path.is_relative_to(root) and root!=Path(root.anchor) for root in allowed):
        raise PreviewOutsideScope()
    if os.name=='nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor))!=3:raise PreviewOutsideScope()
        for parent in reversed(path.parents):
            if parent.is_junction() or parent.is_symlink():raise PreviewOutsideScope()
    if path.is_symlink():raise PreviewOutsideScope()
    if path.resolve(strict=True)!=path or not path.is_file() or path.stat().st_nlink!=1:raise ValueError()
    original=path.stat()
    with path.open('rb') as f:
        st=os.fstat(f.fileno())
        if not os.path.samestat(st,original) or st.st_nlink!=1 or path.resolve(strict=True)!=path:raise ValueError()
        raw=f.read((20<<20)+1)
    if len(raw)>20<<20:raise ValueError()
    data='data:image/png;base64,'+base64.b64encode(raw).decode()
    if both:return preview(data,False),preview(data,True)
    return preview(data,big)


# Restart journal lives in the companion data directory, never in a project.
class TransferJournal:
    def __init__(self,directory,owner):
        self.directory=directory;self.owner=owner

    def record(self,key):
        if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{16,40}',key):raise ValueError()
        return self.directory/(key+'.json')

    def begin(self,box,scope):
        import json,time
        if not box.resumable:return
        self.directory.mkdir(exist_ok=True,parents=True)
        path=self.record(box.key);st=os.fstat(box.pending.fileno())
        data=dict(owner=self.owner(),scope=scope,token=box.token,size=box.size,name=box.name,
                  root=str(box.root),dev=st.st_dev,ino=st.st_ino,until=time.time()+1800)
        tmp=path.with_suffix('.'+secrets.token_hex(5)+'.tmp')
        with tmp.open('x',encoding='utf8') as f:json.dump(data,f)
        tmp.replace(path)

    def forget(self,key):
        try:self.record(key).unlink(missing_ok=True)
        except (ValueError,OSError):pass

    def recover(self,m,scope,root):
        import json,time
        key=m.get('key');path=self.record(key)
        if not path.is_file():return None
        try:
            data=json.loads(path.read_text('utf8'));token=data['token'];name=data['name'];size=data['size']
            if (not data['owner'] or self.owner()!=data['owner'] or list(scope)!=data['scope'] or data['until']<time.time()
                or data['root']!=str(root) or not re.fullmatch('[a-f0-9]{32}',token) or type(size)!=int or not 0<size<=MAX
                or name!=m.get('name') or size!=m.get('size') or not name or len(name)>100 or name.strip()!=name
                or name.endswith('.') or re.search(r'[<>:"/\\|?*\x00-\x1f]',name)):return None
            part=root/(token+'.part');st=part.lstat()
            if not st.st_ino or (st.st_dev,st.st_ino)!=(data['dev'],data['ino']) or part.resolve()!=part or st.st_nlink!=1 or not 0<st.st_size<=size:return None
            crc=0
            with part.open('rb') as f:
                if not os.path.samestat(st,os.fstat(f.fileno())):return None
                for block in iter(lambda:f.read(1024*1024),b''):crc=zlib.crc32(block,crc)
            dest=root/((token if os.path.isreserved(name) or name.startswith('.') else token[:8])+'_'+name)
            return key,name,size,token,dest,st.st_size,crc,part,st
        except (ValueError,OSError,KeyError,TypeError):return None
