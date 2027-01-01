from pathlib import Path
import subprocess,os,sys,logging
logging.basicConfig(level=logging.INFO)
try:
 base=Path(__file__).resolve().parent
 (base/'pkg/lib/arm64-v8a').mkdir(parents=True,exist_ok=True)
 env=dict(os.environ,GOOS='android',GOARCH='arm64',CGO_ENABLED='1',CC=os.environ['ANDROID_HOME'].replace(chr(92),'/')+'/ndk/27.1.12297006/toolchains/llvm/prebuilt/windows-x86_64/bin/clang.exe --target=aarch64-linux-android28')
 subprocess.run(['go','build','-trimpath','-buildmode=c-shared','-ldflags=-s -w -extldflags=-Wl,-z,max-page-size=16384','-o','../pkg/lib/arm64-v8a/libcheck.so','.'],env=env,cwd=base/'net',check=True)
 subprocess.run([sys.executable,'-X','utf8','-B','pack.py'],cwd=base,check=True)
except Exception:logging.exception('Android build');raise
