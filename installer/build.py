from pathlib import Path
import logging,hashlib,subprocess,tempfile,os
logging.basicConfig(level=logging.INFO)
try:
 root=Path(__file__).resolve().parent.parent
 os.chdir(root)
 payload=Path("dist/CodexLink.exe")
 setup=Path("dist/CodexLink-Setup.exe")
 compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
 with tempfile.TemporaryDirectory() as tmp:
  src=Path(tmp)/'Setup.cs'
  src.write_text(Path('installer/Setup.cs').read_text('utf8').replace('PAYLOAD_HASH',hashlib.sha256(payload.read_bytes()).hexdigest()),'utf-8-sig')
  subprocess.run([compiler,'/nologo','/optimize+','/target:winexe','/win32icon:link09.ico','/resource:'+str(payload)+',payload','/out:'+str(setup),str(src)],check=True)
 subprocess.run([setup,'--self-test'],check=True,timeout=45)
 logging.info('PASS installer hash, extract and replace in temporary directory')
except Exception:
 logging.exception('installer build failed');raise
