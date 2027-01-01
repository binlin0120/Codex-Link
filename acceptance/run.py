import sys,subprocess,logging,concurrent.futures as cf
from pathlib import Path
logging.basicConfig(level=logging.INFO)
def step(tag,cmd,cwd='.'):
 try:
  with Path('acceptance',tag+'.log').open('wb') as stream:subprocess.run(cmd,cwd=cwd,stdout=stream,stderr=subprocess.STDOUT,timeout=190,check=True)
  logging.info('OK %s',tag);return True
 except Exception: logging.exception('failed %s',tag);return False
def py(tag):return step('test_'+tag,[sys.executable,'-X','utf8','-B','test_'+tag+'.py'])
try:
 with cf.ThreadPoolExecutor(3) as pool:
  targets=sys.argv[1:] or ['apk','exe','prompts','rc','beta','wheel','reading','099','098','097','096','095','094','controls','server','mobile','history','integrated']
  jobs=[]
  if 'exe' in targets:
   jobs.append(pool.submit(step,'exe',[sys.executable,'-m','PyInstaller','--noconfirm','CodexLink.spec']))
  if 'apk' in targets:assert step('apk',[sys.executable,'-X','utf8','-B','pack.py'],'mobile')
  jobs.extend(pool.submit(py,t) for t in targets if t not in ['apk','exe']);assert all([x.result() for x in jobs])
except Exception:logging.exception('run');raise
