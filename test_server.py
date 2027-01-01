"""Exercise the local installed app-server using disposable state and no user sessions."""
import asyncio as aio, json, tempfile, subprocess, logging, os
from pathlib import Path
from shared import child_env
from bridge import original
from workspaces import WorkspaceRemote
logging.basicConfig(level=logging.INFO)
async def test():
    with tempfile.TemporaryDirectory(prefix='cxl-sandbox-') as tmp:
        home=Path(tmp);env=child_env();env['CODEX_HOME']=env['CODEX_SQLITE_HOME']=tmp
        for k in list(env):
            if any(t in k.upper() for t in ('OPENAI','TOKEN','API_KEY','SECRET','PROXY')):env.pop(k)
        srv=await aio.create_subprocess_exec(str(original()[1]),'app-server','--listen','stdio://',env=env,stdin=-1,stdout=-1,stderr=-3,limit=32<<20,cwd=tmp,creationflags=subprocess.CREATE_NO_WINDOW)
        seq=0;lock=aio.Lock()
        async def call(method,**params):
            async with lock:return await exchange(method,**params)
        async def exchange(method,**params):
            nonlocal seq
            seq+=1;srv.stdin.write((json.dumps(dict(id=seq,method=method,params=params))+'\n').encode());await srv.stdin.drain()
            while True:
                line=await aio.wait_for(srv.stdout.readline(),25)
                if not line:raise EOFError()
                data=json.loads(line)
                if data.get('id')==seq:
                    if 'error'in data:raise RuntimeError(method,str(data['error'])[:350])
                    return data['result']
        try:
            await call('initialize',clientInfo=dict(name='link_contract',version='0.9'),capabilities=dict(experimentalApi=True))
            srv.stdin.write(b'{"method":"initialized"}\n');await srv.stdin.drain()
            r=WorkspaceRemote(roots=[home/'projects']);r.up=object();r.rpc=call
            r.emit=lambda op,**kw:logging.info('event=%s %s',op,kw.get('text',''))
            await r.catalog();logging.info('models=%d projects=%d',len(r.models),len(r.projects));assert not r.projects and not r.rows
            await r.create(dict(root=0,name='测试工作区'))
            proj=next(iter(r.projects.values()));path=proj['paths'][0];assert Path(path).is_relative_to(home)
            t=await call('thread/start',cwd=path,projectId=proj['id'],sandbox='read-only',approvalPolicy='on-request');thread=t['thread']
            logging.info('created: project matched=%s root=%s',thread['projectId']==proj['id'],Path(thread['cwd'])==Path(path));assert thread['projectId']==proj['id']
            await r.load(proj['id']);await r.catalog();assert proj['id'] in r.projects
            logging.info('PASS isolated project/create, thread/start, project/list, thread/list, model/list; no turn submitted')
        finally:
            srv.stdin.close()
            try:await aio.wait_for(srv.wait(),6)
            except TimeoutError:srv.terminate();await srv.wait()
if __name__=='__main__':
    try:aio.run(test())
    except Exception:logging.exception('isolated server check');raise
