"""Opaque, session-scoped handles for existing local Windows directories."""
import ctypes, os, secrets
from pathlib import Path


def local(path):
    p=Path(path)
    if not p.is_absolute() or '..' in p.parts:raise ValueError('relative path')
    if os.name=='nt':
        if len(p.drive)!=2 or ctypes.windll.kernel32.GetDriveTypeW(p.anchor) not in (2,3):raise ValueError('not local')
        if any(parent.is_junction() or parent.is_symlink() for parent in (p,*p.parents)):raise ValueError('redirect')
    if not p.is_dir() or p.resolve(strict=True)!=p:raise ValueError('invalid directory')
    return p


class Browser:
    def __init__(self):
        self.paths={};self.ids={}

    def handle(self,p):
        if p not in self.ids:
            if len(self.paths)>=12000:raise ValueError('refresh required')
            token=secrets.token_hex(12);self.paths[token]=p;self.ids[p]=token
        return self.ids[p]

    def resolve(self,token):
        return local(self.paths[token])

    def listing(self,token,offset=0):
        if type(offset)!=int or not 0<=offset<12000:raise ValueError('offset')
        if token:
            p=self.resolve(token)
            with os.scandir(p) as entries:
                children=[]
                for e in entries:
                    try:
                        if e.is_dir(follow_symlinks=False) and not e.is_junction():children.append(Path(e.path))
                    except OSError:continue
            children.sort(key=lambda d:d.name.casefold())
        else:
            p=None;children=[]
            for drive in os.listdrives():
                try:children.append(local(drive))
                except (OSError,ValueError):pass
        end=offset+64
        return dict(path=str(p) if p else '',folder=token,parent=self.handle(p.parent) if p and p.parent!=p else '',
                    items=[dict(folder=self.handle(d),name=d.name or d.anchor) for d in children[offset:end]],
                    offset=offset,more=end if len(children)>end else 0)
