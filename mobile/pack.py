import pathlib,subprocess,logging,zipfile,os
logging.basicConfig(level=logging.INFO)
sdk=pathlib.Path(os.environ['ANDROID_HOME'])
base=sdk/'build-tools/36.0.0'
jar=sdk/'platforms/android-36/android.jar'
def run(*args):
 logging.info('running %s',args[0]);subprocess.run([str(x) for x in args],check=True,timeout=80)
try:
 pathlib.Path('classes').mkdir(exist_ok=True)
 run('javac','-J-Duser.language=en','-encoding','utf-8','-source','8','-target','8','-classpath',jar,'-d','classes','android/Probe.java','android/Updates.java')
 run('java','-cp',base/'lib/d8.jar','com.android.tools.r8.D8','--min-api','28','--lib',jar,'--output','pkg',*pathlib.Path('classes').rglob('*.class'))
 run(base/'aapt2.exe','compile','--dir','android/res','-o','art.zip')
 run(base/'aapt2.exe','link','art.zip','-I',jar,'--manifest','android/AndroidManifest.xml','-o','raw.apk')
 with zipfile.ZipFile('raw.apk','a',compression=zipfile.ZIP_DEFLATED,compresslevel=2) as z:
  z.write('../release-config.json','assets/release-config.json')
  z.write('android/index.html','assets/index.html')
  z.write('android/markdown-it.min.js','assets/markdown-it.min.js')
  for p in ['lib/arm64-v8a/libcheck.so','classes.dex']:z.write('pkg/'+p,p)
 run(base/'zipalign.exe','-f','-p','4','raw.apk','aligned.apk')
 sign=base/'lib/apksigner.jar'
 args=['--ks',os.environ.get('LINK_KEYSTORE',str(pathlib.Path.home()/'.android/debug.keystore')),'--ks-pass','env:LINK_KEY_PASS' if os.environ.get('LINK_KEYSTORE') else 'pass:android']
 if os.environ.get('LINK_LINEAGE'):
  if not os.environ.get('LINK_KEYSTORE'):raise ValueError("missing signing keystore")
  args+=['--lineage',os.environ['LINK_LINEAGE'],'--rotation-min-sdk-version','28','--v1-signing-enabled','false','--v2-signing-enabled','false']
 run('java','-jar',sign,'sign',*args,'--out','CodexLink.apk','aligned.apk')
 run('java','-jar',sign,'verify','--verbose','CodexLink.apk')
except Exception:
 logging.exception('apk packaging failed');raise