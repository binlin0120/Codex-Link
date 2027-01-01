package io.github.binlin0120.codexlink;
import android.app.*;
import java.io.*;
import android.content.Context;
import org.json.*;
import java.util.*;
import android.os.*;
import android.net.Uri;
import android.net.Network;
import android.net.ConnectivityManager;
import android.util.Log;
import android.content.Intent;
import android.util.Base64;
import android.webkit.*;
import android.view.*;
import java.nio.charset.StandardCharsets;
public class Probe extends Activity {
 static { System.loadLibrary("check"); }
 private static native void boot(String d);
 private static native String poll();
 private static native void attach();
 private static native void reconnect();
 private static native void redial();
 private static native void checkLink();
 private volatile boolean visible;
 private static Transport transport;
 private static Transport runtime(Context c){
  if(transport==null)transport=new Transport(c.getApplicationContext());
  return transport;
 }
 private static final String KEEP="keepLink",CHANNEL="connection";
 public static class LinkService extends Service {
  @Override public void onDestroy(){if(transport!=null){transport.serving=false;transport.stopIfUnused();}super.onDestroy();}
  public IBinder onBind(Intent i){return null;}
  public int onStartCommand(Intent intent,int flags,int id){
   if(!getSharedPreferences("network",MODE_PRIVATE).getBoolean(KEEP,false)){stopSelf();return START_NOT_STICKY;}
   NotificationManager manager=getSystemService(NotificationManager.class);
   manager.createNotificationChannel(new NotificationChannel(CHANNEL,"后台连接",NotificationManager.IMPORTANCE_LOW));
   Transport rt=runtime(this);rt.start();
   Notification n=statusNote(this);
   try{startForeground(96,n);rt.serving=true;}catch(RuntimeException e){Log.w("CodexLink","foreground unavailable");getSharedPreferences("network",MODE_PRIVATE).edit().putBoolean(KEEP,false).apply();stopSelf();}
   if(rt.serving&&rt.page!=null)rt.page.maybeGuide();
   return rt.serving?START_STICKY:START_NOT_STICKY;
  }
 }
 private boolean enabled(){return getSharedPreferences("network",MODE_PRIVATE).getBoolean(KEEP,false);}
 private boolean canNotify(){return getSystemService(NotificationManager.class).areNotificationsEnabled();}
 private static final String REPLY="replyAlerts", APPROVAL="approvalAlerts";
 private static final Map<String,String> tasks=new LinkedHashMap<>();
 private static final LinkedHashSet<String> seen=new LinkedHashSet<>();
 private static String opened="", status="等待连接";
 private String requesting="";
 private NotificationManager manager(){return getSystemService(NotificationManager.class);}
 private static PendingIntent link(Context c,String tid){
  Intent i=new Intent(c,Probe.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP|Intent.FLAG_ACTIVITY_CLEAR_TOP);
  if(!tid.isEmpty())i.setAction("link.thread."+tid);
  return PendingIntent.getActivity(c,0,i,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
 }
 private static Notification.Builder note(Context c,String channel,String title,String body,String tid){
  int icon=c.getApplicationInfo().icon;
  Notification safe=new Notification.Builder(c,channel).setSmallIcon(icon).setContentTitle("Codex Link").setContentText(channel.equals(APPROVAL)?"有提问或审批待处理":channel.equals(REPLY)?"收到新回复":"后台连接").build();
  return new Notification.Builder(c,channel).setSmallIcon(icon).setContentTitle(title).setContentText(body)
    .setVisibility(Notification.VISIBILITY_PRIVATE).setPublicVersion(safe).setOnlyAlertOnce(true).setContentIntent(link(c,tid));
 }
 private static Notification statusNote(Context c){
  String key="";for(String id:tasks.keySet())key=id;
  return note(c,CHANNEL,"Codex Link",transport!=null&&transport.options().optBoolean("private")?"后台连接 · "+status:tasks.containsKey(key)?tasks.get(key):status,key).setShowWhen(false).setOngoing(true).build();
 }
 private boolean pref(String key){return getSharedPreferences("network",MODE_PRIVATE).getBoolean(key,false);}
 private static final String GUIDED="batteryGuideShown";
 private boolean guidePending;
 private boolean vivo(){return "vivo".equalsIgnoreCase(Build.MANUFACTURER)||"vivo".equalsIgnoreCase(Build.BRAND)||"iqoo".equalsIgnoreCase(Build.BRAND);}
 private boolean openBattery(){
  if(!ready||!visible||isFinishing()||isDestroyed())return false;
  Uri pkg=Uri.fromParts("package",getPackageName(),null);
  String label=getApplicationInfo().loadLabel(getPackageManager()).toString();
  // The vendor's per-app editor is system-only. Open the public management list instead.
  if(vivo())try{
   startActivity(new Intent("com.iqoo.powersaving.battery.high.power.jump").setPackage("com.iqoo.powersaving"));
   guideToast("选择「"+label+"」→「允许后台耗电」");return true;
  }catch(RuntimeException unavailable){/* use app details, not the unrelated Android background toggle */}
  else try{
   startActivity(new Intent("android.settings.VIEW_ADVANCED_POWER_USAGE_DETAIL",pkg));
   guideToast("请允许后台运行或选择「不受限制」");return true;
  }catch(RuntimeException unavailable){/* try the application details below */}
  try{
   startActivity(new Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,pkg));
   guideToast(vivo()?"电量 → 后台耗电管理 → 允许后台耗电":"请在电池设置中允许后台运行");return true;
  }catch(RuntimeException e){web.evaluateJavascript("notify('请在系统设置中打开 Codex Link 的电池设置')",null);return false;}
 }
 private void guideToast(String text){android.widget.Toast.makeText(this,text,android.widget.Toast.LENGTH_LONG).show();}
 private void maybeGuide(){
  if(!guidePending||!visible||!ready||!hasWindowFocus()||!transport.serving||!enabled()||!canNotify())return;
  guidePending=false;
  if(!pref(GUIDED)&&openBattery())getSharedPreferences("network",MODE_PRIVATE).edit().putBoolean(GUIDED,true).apply();
 }
 @Override public void onWindowFocusChanged(boolean focus){super.onWindowFocusChanged(focus);if(focus)maybeGuide();}
 private void setOption(String key,boolean value){setOption(key,value,false);}
 private void setOption(String key,boolean value,boolean userAction){
  if(!Arrays.asList(KEEP,REPLY,APPROVAL).contains(key))return;
  if(value&&!canNotify()&&key.equals(KEEP)){
   if(visible&&requesting.isEmpty()&&Build.VERSION.SDK_INT>=33&&checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)!=0){requesting=key;requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},96);return;}
   value=false;
  }
  if(key.equals(KEEP)){
   Intent service=new Intent(this,LinkService.class);
   try{if(value)startForegroundService(service);else stopService(service);}catch(RuntimeException e){value=false;}
   guidePending=value&&userAction&&!enabled()&&!pref(GUIDED);
  }else if(!value)transport.clearNotes(key.equals(REPLY)?97:98,null);
  getSharedPreferences("network",MODE_PRIVATE).edit().putBoolean(key,value).apply();
  if(ready)web.evaluateJavascript("linkSetting('"+key+"',"+value+")",null);
 }
 @Override public void onRequestPermissionsResult(int code,String[] names,int[] results){
  super.onRequestPermissionsResult(code,names,results);
  if(code==96){String key=requesting;requesting="";setOption(key,results.length>0&&results[0]==0&&canNotify(),true);}
 }
 @Override protected void onStart(){super.onStart();transport.checkGap();visible=true;if(enabled())setOption(KEEP,canNotify());}
 @Override protected void onResume(){super.onResume();if(locked){authenticate();return;}if(preview!=null)preview.onResume();transport.checkGap();checkLink();if(ready){web.evaluateJavascript("linkSetting('',false);resumePrompts()",null);deliver();}}
 @Override protected void onStop(){if(reader!=null)reader.dismiss();if(preview!=null)preview.onPause();guidePending=false;visible=false;transport.background=true;if(lockEnabled()&&!authenticating){closePreview(false);cover(true);}super.onStop();}
 @Override protected void onNewIntent(Intent i){super.onNewIntent(i);setIntent(i);deliver();}
 private void deliver(){
  if(locked)return;receiveShare(getIntent());
  String a=getIntent().getAction();if(!ready||a==null||!a.matches("link[.]thread[.][a-zA-Z0-9_-]{1,128}"))return;
  closePreview(true);getIntent().setAction(null);web.evaluateJavascript("notificationOpen('"+a.substring(12)+"')",null);
 }
 private static native void send(String s);
 WebView web;
 boolean ready;
 Handler h=new Handler(Looper.getMainLooper());
 // The shared intent only queues data. Choosing a chat and attaching it are separate user actions.
 private volatile Uri[] sharedFiles;
 private volatile String sharedText="";
 private volatile boolean locked,authenticating,importNow;
 private android.widget.Button gate;
 private boolean lockEnabled(){return getSharedPreferences("network",MODE_PRIVATE).getBoolean("appLock",false);}
 private void cover(boolean value){
  locked=value;gate.setVisibility(value?View.VISIBLE:View.GONE);web.setVisibility(value?View.INVISIBLE:View.VISIBLE);
  if(value||lockEnabled())getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
  else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
 }
 private void authenticated(boolean ok){
  authenticating=false;
  if(!ok||isDestroyed())return;
  if(!locked)getSharedPreferences("network",MODE_PRIVATE).edit().putBoolean("appLock",!lockEnabled()).apply();
  cover(false);if(ready){web.evaluateJavascript("if(modal==='privacy')sheet();resumePrompts()",null);deliver();}
 }
 private void authenticate(){
  if(authenticating||isDestroyed()||!visible)return;
  KeyguardManager k=getSystemService(KeyguardManager.class);
  if(k==null||!k.isDeviceSecure()){
   if(locked)gate.setText("请先在系统设置中恢复锁屏密码，再点此解锁");
   else guideToast("请先设置手机锁屏密码");return;
  }
  authenticating=true;
  try{
   String title=locked?"解锁 Codex Link":"确认更改应用锁";
   if(Build.VERSION.SDK_INT>=29){
    new android.hardware.biometrics.BiometricPrompt.Builder(this).setTitle(title).setDeviceCredentialAllowed(true).build()
     .authenticate(new CancellationSignal(),getMainExecutor(),new android.hardware.biometrics.BiometricPrompt.AuthenticationCallback(){
       @Override public void onAuthenticationSucceeded(android.hardware.biometrics.BiometricPrompt.AuthenticationResult r){authenticated(true);}
       @Override public void onAuthenticationError(int code,CharSequence msg){authenticated(false);}
     });
   }else startActivityForResult(k.createConfirmDeviceCredentialIntent(title,""),92);
  }catch(RuntimeException e){authenticating=false;guideToast("暂时无法验证，请重试");}
 }
 private void receiveShare(Intent i){
  try{
   boolean multi=Intent.ACTION_SEND_MULTIPLE.equals(i.getAction());
   if(!multi&&!Intent.ACTION_SEND.equals(i.getAction()))return;
   i.setAction(null);sharedFiles=null;sharedText="";
   ArrayList<Uri> items=multi?i.getParcelableArrayListExtra(Intent.EXTRA_STREAM):new ArrayList<>();
   if(items==null)items=new ArrayList<>();
   if(!multi&&i.hasExtra(Intent.EXTRA_STREAM))items.add(i.getParcelableExtra(Intent.EXTRA_STREAM));
   if(items.size()>4)throw new IOException();
   for(Uri u:items){
    if(u==null||!"content".equals(u.getScheme())||u.getAuthority()==null||u.getAuthority().contains(getPackageName())||
     checkUriPermission(u,android.os.Process.myPid(),android.os.Process.myUid(),Intent.FLAG_GRANT_READ_URI_PERMISSION)!=android.content.pm.PackageManager.PERMISSION_GRANTED)throw new IOException();
   }
   String text=i.getStringExtra(Intent.EXTRA_TEXT);
   if(text!=null&&text.length()>3999)throw new IOException();
   sharedText=text==null?"":text;sharedFiles=items.toArray(new Uri[0]);
   if(ready)web.evaluateJavascript("draw(true)",null);
   guideToast("请选择目标对话，再点「添加分享内容」");
  }catch(Exception ex){guideToast("分享内容不可用，最多 4 个文件和 3999 字");}
 }
 private String accessNonce;
 private void finishVerification(boolean approved){
  String n=accessNonce;accessNonce=null;
  if(ready && n!=null && "file:///android_asset/index.html".equals(web.getUrl()))
   web.evaluateJavascript("verifiedMobile('"+n+"',"+approved+")",null);
 }
 public class Phone {
  @JavascriptInterface public boolean appLocked(){return lockEnabled();}
  @JavascriptInterface public void toggleLock(){runOnUiThread(()->{if(!locked)authenticate();});}
  @JavascriptInterface public void clearOffline(){
   android.content.SharedPreferences prefs=getSharedPreferences("local-ui",MODE_PRIVATE);android.content.SharedPreferences.Editor change=prefs.edit();
   for(String k:prefs.getAll().keySet())if(k.startsWith("pc-")&&k.endsWith("-offline"))change.remove(k);
   change.apply();
  }
  @JavascriptInterface public int shareLength(){return sharedText.length();}
  @JavascriptInterface public int incomingCount(){return sharedFiles==null?-1:sharedFiles.length;}
  @JavascriptInterface public String takeShare(){
   if(locked||!visible||sharedFiles==null)return "";
   String text=sharedText;sharedText="";importNow=sharedFiles.length>0;if(!importNow)sharedFiles=null;return text;
  }
  @JavascriptInterface public void dropShare(){importNow=false;sharedText="";sharedFiles=null;}
  @JavascriptInterface public boolean isVisible(){return visible&&!locked;}
  @JavascriptInterface public String deviceName(){
   try{
    String name=android.provider.Settings.Global.getString(getContentResolver(),"device_name");
    if(name==null)return "";
    name=name.replaceAll("\\p{Cntrl}","").trim();
    return name.substring(0,name.offsetByCodePoints(0,Math.min(40,name.codePointCount(0,name.length()))));
   }catch(RuntimeException ignored){return "";}
  }
  @JavascriptInterface public String deviceModel(){return Build.MANUFACTURER+" "+Build.MODEL;}
  @JavascriptInterface public String loadLocal(String key){
   if(key==null||key.length()>160)return "";
   return getSharedPreferences("local-ui",MODE_PRIVATE).getString(key,"");
  }
  @JavascriptInterface public void saveLocal(String key,String data){
   if(key!=null&&key.length()<=160&&(key.equals("options")||key.equals("updateStatus")||key.startsWith("pc-"))&&data!=null&&data.length()<250000)
    getSharedPreferences("local-ui",MODE_PRIVATE).edit().putString(key,data).apply();
  }
  private String readState(String file,String fallback){
   try{File f=new File(getFilesDir(),file);if(f.length()>65536)return fallback;return new String(java.nio.file.Files.readAllBytes(f.toPath()),StandardCharsets.UTF_8).trim();}
   catch(Exception e){return fallback;}
  }
  @JavascriptInterface public String peerList(){return readState("peers.json","[]");}
  @JavascriptInterface public String target(){return readState("target","");}
  @JavascriptInterface public void selectTarget(String id){
   if(id==null||!id.matches("[a-zA-Z0-9_-]{0,100}"))return;
   try{
    File tmp=new File(getFilesDir(),"target.new");
    java.nio.file.Files.write(tmp.toPath(),("logout".equals(id)?"":id).getBytes(StandardCharsets.UTF_8));
    if(!tmp.renameTo(new File(getFilesDir(),"target")))throw new IOException();
    if("logout".equals(id))new File(getFilesDir(),"signout.request").createNewFile();
    runOnUiThread(()->{
     transport.clearNotes(97,null);transport.clearNotes(98,null);
     transport.online=false;transport.lastReply=0;tasks.clear();seen.clear();
     if(ready)web.evaluateJavascript("recoverLink()",null);
     reconnect();
    });
   }catch(Exception e){runOnUiThread(()->guideToast("保存电脑选择失败，请重试"));}
  }
  @JavascriptInterface public long previewBytes(){
   long total=0;File[] files=new File(getCacheDir(),"link-preview").listFiles();
   if(files!=null)for(File f:files)if(f.isFile())total+=f.length();
   return total;
  }
  @JavascriptInterface public void clearPreviews(){
   synchronized(Probe.this){
    File[] files=new File(getCacheDir(),"link-preview").listFiles();
    if(files!=null)for(File f:files)if(f.isFile()&&f.getName().startsWith("doc-")&&
       (saving==null||!saving.file.equals(f))&&(download==null||download.complete()))f.delete();
   }
  }
  @JavascriptInterface public void checkVersion(boolean beta,String requested,boolean auto){
   if(requested==null||requested.length()>60)return;
   new Thread(()->{
    JSONObject info=Updates.check(Probe.this,beta,requested);
    runOnUiThread(()->{
     if(!ready||isDestroyed())return;
     web.evaluateJavascript("versionResult(JSON.parse("+JSONObject.quote(info.toString())+"),"+auto+")",null);
    });
   },"version-check").start();
  }

  @JavascriptInterface public String backgroundState(){
   if(getSystemService(ActivityManager.class).isBackgroundRestricted())return "restricted";
   if(getSharedPreferences("network",MODE_PRIVATE).getBoolean("delayed",false))return "delayed";
   if(getSystemService(PowerManager.class).isPowerSaveMode())return "saving";
   return "normal";
  }
  @JavascriptInterface public boolean vivoBattery(){return vivo();}
  @JavascriptInterface public void batterySettings(){runOnUiThread(()->openBattery());}
  @JavascriptInterface public void exportFile(String name,String data,boolean share){
   try{
    if(data.length()>350000||!name.matches("(?i).+\\.(md|markdown|txt)"))return;
    byte[] bytes=Base64.decode(data,Base64.NO_WRAP);Document d=new Document(Probe.this,name,bytes.length);
    d.append(0,bytes);runOnUiThread(()->export(d,share?"share":"save"));
   }catch(Exception e){runOnUiThread(()->guideToast("无法缓存文件，请检查可用空间"));}
  }
  // Revision is issued by the PC for this exact version. No external path is accepted.
  @JavascriptInterface public int resumeDocument(int id,String name,int total,String scope){
   synchronized(Probe.this){
    try{
     if(scope==null||scope.length()>512||total<=262144)return 0;
     String hash=new java.math.BigInteger(1,java.security.MessageDigest.getInstance("SHA-256").digest((scope+"|"+name+"|"+total).getBytes(StandardCharsets.UTF_8))).toString(16);
     cancelDownload();Document d=new Document(Probe.this,name,total);download=d;downloadId=id;
     File part=new File(d.file.getParentFile(),"doc-"+hash+".part");
     if(part.isFile()&&part.length()>0&&part.length()<total&&part.length()%262144==0&&part.lastModified()>System.currentTimeMillis()-1800000L){
      if(!part.renameTo(d.file))return 0;
     }
     if(!d.file.renameTo(part))return 0;
     d.checkpoint=part;return (int)part.length();
    }catch(Exception e){return 0;}
   }
  }
  @JavascriptInterface public void pauseDocument(int id){synchronized(Probe.this){if(downloadId==id)pauseDownload();}}
  @JavascriptInterface public boolean documentChunk(int id,String name,int total,int offset,String data){
   synchronized(Probe.this){
    try{
     if(data.length()>350000)return false;
     if(offset==0&&(download==null||downloadId!=id||download.file.length()!=0)){cancelDownload();download=new Document(Probe.this,name,total);downloadId=id;}
     if(download==null||id!=downloadId||!download.name.equals(name)||download.size!=total)return false;
     download.append(offset,Base64.decode(data,Base64.NO_WRAP));return true;
    }catch(Exception e){cancelDownload();return false;}
   }
  }
  @JavascriptInterface public void cancelDocument(int id){synchronized(Probe.this){if(downloadId==id)cancelDownload();}}
  @JavascriptInterface public boolean useDocument(int id,String action){
   synchronized(Probe.this){
    Document d=download;if(id!=downloadId||d==null||!d.complete())return false;
    if("inline".equals(action)){runOnUiThread(()->openReader(d));return true;}
    if("html".equals(action)){
     if(!"text/html".equals(d.type)||d.size>8*1024*1024)return false;
     runOnUiThread(()->previewHtml(id,d));return true;
    }
    runOnUiThread(()->export(d,action));return true;
   }
  }
  @JavascriptInterface public String notificationState(String k){
   if(!canNotify())return "blocked";
   NotificationChannel c=manager().getNotificationChannel(k);
   return c!=null&&c.getImportance()==NotificationManager.IMPORTANCE_NONE?"channel":c!=null&&c.getImportance()<NotificationManager.IMPORTANCE_DEFAULT?"quiet":"ok";
  }
  @JavascriptInterface public boolean notificationGuided(){return pref("notificationGuide");}
  @JavascriptInterface public void guideSeen(){getSharedPreferences("network",MODE_PRIVATE).edit().putBoolean("notificationGuide",true).apply();}
  @JavascriptInterface public void notificationSettings(String k){runOnUiThread(()->{
   boolean channel=REPLY.equals(k)||APPROVAL.equals(k);
   Intent i=new Intent(channel?android.provider.Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS:android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS);
   i.putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,getPackageName());if(channel)i.putExtra(android.provider.Settings.EXTRA_CHANNEL_ID,k);
   try{startActivity(i);}catch(RuntimeException ex){try{startActivity(new Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.fromParts("package",getPackageName(),null)));}catch(RuntimeException e){guideToast("请在系统设置中打开 Codex Link 的通知管理");}}
  });}
  @JavascriptInterface public boolean option(String k){return pref(k)&&canNotify()&&(KEEP.equals(k)||!"channel".equals(notificationState(k)));}
  @JavascriptInterface public void toggle(String k,boolean v){runOnUiThread(()->setOption(k,v,true));}
  @JavascriptInterface public void viewing(String tid){runOnUiThread(()->{opened=tid;if(visible&&!tid.isEmpty()){transport.clearNotes(97,tid);transport.clearNotes(98,tid);}});}
  @JavascriptInterface public String order(String pc){return getSharedPreferences("order",MODE_PRIVATE).getString(pc,"[]");}
  @JavascriptInterface public void sort(String pc,String data){if(data.length()<131072)getSharedPreferences("order",MODE_PRIVATE).edit().putString(pc,data).apply();}
  @JavascriptInterface public boolean background(){return enabled();}
  @JavascriptInterface public void keepLink(boolean value){runOnUiThread(()->setOption(KEEP,value,true));}
  @JavascriptInterface public void held(){runOnUiThread(()->{if(ready)web.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS);});}
  @JavascriptInterface public void verifyAccess(String nonce){
   if(nonce==null || !nonce.matches("[0-9a-f]{32}"))return;
   runOnUiThread(()->{
    if(accessNonce!=null || !ready || !"file:///android_asset/index.html".equals(web.getUrl()))return;
    accessNonce=nonce;
    try{
     android.app.KeyguardManager km=getSystemService(android.app.KeyguardManager.class);
     Intent verify=km!=null && km.isDeviceSecure()?km.createConfirmDeviceCredentialIntent("确认完全访问","允许访问工作区外的文件和网络。已授权手机可在完全访问对话中持续发送。请核对电脑及对话。"):null;
     if(verify==null){finishVerification(false);return;}
     startActivityForResult(verify,95);
    }catch(RuntimeException e){finishVerification(false);}
   });
  }
  @JavascriptInterface public String appearance(){return getPreferences(MODE_PRIVATE).getString("appearance", "");}
  @JavascriptInterface public void theme(boolean dark){
   getPreferences(MODE_PRIVATE).edit().putString("appearance",dark?"dark":"light").apply();
   runOnUiThread(()->{
    getWindow().getDecorView().setBackgroundColor(dark?0xff191b21:0xffffffff);
    if(Build.VERSION.SDK_INT>=30){
     WindowInsetsController c=getWindow().getInsetsController();
     int light=WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS|WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
     if(c!=null)c.setSystemBarsAppearance(dark?0:light,light);
    }
   });
  }
  @JavascriptInterface public void refreshLink(){redial();}
  @JavascriptInterface public boolean copyCode(String code){
   if(code==null||code.isEmpty()||code.length()>200000)return false;
   try{getSystemService(android.content.ClipboardManager.class).setPrimaryClip(android.content.ClipData.newPlainText("代码",code));return true;}
   catch(RuntimeException e){return false;}
  }
  @JavascriptInterface public void retry(){reconnect();}
  @JavascriptInterface public void trace(String s){
   if(s.matches("(progress|snapshot|list|open|delta|failure|status|stale|direct|indirect|cache|older|detail|inputLength|inputBottom|submitBottom|viewport|recovery|openMs|commands) [0-9]{1,9}"))Log.i("CodexLink",s);
  }
  @JavascriptInterface public void write(String v){if(transport!=null&&!transport.blocked&&v.length()<16000)send(Base64.encodeToString(v.getBytes(StandardCharsets.UTF_8),Base64.NO_WRAP));}
  @JavascriptInterface public void login(String s){if(s.startsWith("https://login.tailscale.com/a/"))runOnUiThread(()->startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(s))));}
 }
 // Only snapshots explicitly exported from the read-only viewer can be shared.
 private Document download;private int downloadId;
 private synchronized void cancelDownload(){
  if(download!=null&&!download.complete()){download.file.delete();if(download.checkpoint!=null)download.checkpoint.delete();}download=null;
 }
 private synchronized void pauseDownload(){
  if(download!=null&&download.checkpoint!=null&&download.checkpoint.length()>0)download=null;
  else cancelDownload();
 }
 static final class Document {
  File checkpoint;
  final String name,type;final File file;final int size;final boolean viewable;
  final long until=SystemClock.elapsedRealtime()+900000;
  static String mime(String ext){
   switch(ext){
    case "doc":return "application/msword";
    case "ppt":return "application/vnd.ms-powerpoint";
    case "xls":return "application/vnd.ms-excel";
    case "docx":return "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
    case "pptx":return "application/vnd.openxmlformats-officedocument.presentationml.presentation";
    case "xlsx":return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    case "pdf":return "application/pdf";
    case "md":case "markdown":return "text/markdown";
    case "csv":return "text/csv";
    case "html":case "htm":return "text/html";
    case "svg":case "xml":return "text/plain";
    default:String t=MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);return t==null?"application/octet-stream":t;
   }
  }
  Document(Context c,String name,int size)throws IOException{
   if(size<0||size>134217728||name.length()>255||name.startsWith(".")||!name.matches("[^/\\\\:\\p{Cntrl}]+"))throw new IOException();
   this.name=name;this.size=size;String ext=name.substring(name.lastIndexOf('.')+1).toLowerCase(Locale.ROOT);
   type=mime(ext);viewable=ext.matches("docx?|pptx?|xlsx?|pdf|odt|ods|odp|rtf|csv|txt|md|markdown|epub|wps|et|dps")||type.matches("(audio|video|image)/.+");
   File dir=new File(c.getCacheDir(),"link-preview");if(!dir.isDirectory()&&!dir.mkdir())throw new IOException();
   long used=0;File[] entries=dir.listFiles();if(entries!=null)for(File f:entries){
    if(f.lastModified()<System.currentTimeMillis()-1800000L&&f.delete())continue;used+=f.length();
   }
   if(used+size>384L*1024*1024||dir.getUsableSpace()<size+8388608L)throw new IOException();
   file=File.createTempFile("doc-",".bin",dir);
   new Handler(Looper.getMainLooper()).postDelayed(()->file.delete(),1800000);
  }
  void append(int offset,byte[] bytes)throws IOException{
   File target=checkpoint==null?file:checkpoint;
   if(target.length()!=offset||offset<0||bytes.length!=Math.min(262144,size-offset))throw new IOException();
   try(FileOutputStream out=new FileOutputStream(target,true)){out.write(bytes);}
   if(target.length()==size&&checkpoint!=null){if(!target.renameTo(file))throw new IOException();checkpoint=null;}
  }
  boolean complete(){return file.isFile()&&file.length()==size&&SystemClock.elapsedRealtime()<until;}
 }
 public static class Share extends android.content.ContentProvider {
  private static final LinkedHashMap<Uri,Document> items=new LinkedHashMap<>();
  static synchronized Uri add(Context c,Document doc){
   Uri uri=new Uri.Builder().scheme("content").authority(c.getPackageName()+".preview").appendPath(UUID.randomUUID().toString()).appendPath(doc.name).build();
   if(items.size()>=8)items.remove(items.keySet().iterator().next());items.put(uri,doc);
   new Handler(Looper.getMainLooper()).postDelayed(()->{synchronized(Share.class){items.remove(uri);}},900000);
   return uri;
  }
  static synchronized Document get(Uri uri){Document d=items.get(uri);return d!=null&&SystemClock.elapsedRealtime()<d.until?d:null;}
  public boolean onCreate(){return true;}
  public String getType(Uri uri){Document d=get(uri);return d==null?null:d.type;}
  public android.database.Cursor query(Uri uri,String[] fields,String s,String[] args,String order){
   Document d=get(uri);if(d==null)return null;
   if(fields==null)fields=new String[]{"_display_name","_size"};
   android.database.MatrixCursor result=new android.database.MatrixCursor(fields);
   android.database.MatrixCursor.RowBuilder row=result.newRow();
   for(String key:fields)row.add("_display_name".equals(key)?d.name:"_size".equals(key)?Long.valueOf(d.size):null);
   return result;
  }
  public ParcelFileDescriptor openFile(Uri uri,String mode)throws java.io.FileNotFoundException{
   Document doc=get(uri);if(doc==null||!"r".equals(mode))throw new java.io.FileNotFoundException();
   return ParcelFileDescriptor.open(doc.file,ParcelFileDescriptor.MODE_READ_ONLY);
  }
  public Uri insert(Uri u,android.content.ContentValues v){throw new UnsupportedOperationException();}
  public int delete(Uri u,String w,String[] a){throw new UnsupportedOperationException();}
  public int update(Uri u,android.content.ContentValues v,String w,String[] a){throw new UnsupportedOperationException();}
 }
 // A separate offline WebView: never give generated files access to the app's Phone bridge.
 private WebView preview;
 private android.widget.LinearLayout previewPanel;
 private int previewRequest;
 private static final String HTML_HEAD="<!doctype html><meta charset=utf-8><meta http-equiv=Content-Security-Policy content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; base-uri 'none'; form-action 'none'; frame-src 'none'; connect-src 'none'\">";
 private void closePreview(boolean back){
  if(preview==null)return;
  int req=previewRequest;
  ((ViewGroup)previewPanel.getParent()).removeView(previewPanel);
  previewPanel.removeView(preview);preview.stopLoading();preview.destroy();preview=null;previewPanel=null;
  web.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_AUTO);
  if(back&&ready)web.evaluateJavascript("if(modal==='document'&&doc?.req==="+req+")close()",null);
 }
 private android.widget.TextView label(String text,int size,int gravity){
  android.widget.TextView t=new android.widget.TextView(this);t.setText(text);t.setTextSize(size);
  t.setGravity(gravity);t.setTextColor(0xff24252a);t.setSingleLine(true);return t;
 }
 private synchronized boolean currentDocument(int id,Document d){return id==downloadId&&download==d;}
 private void previewHtml(int id,Document d){
  if(!ready||!visible||!currentDocument(id,d))return;
  new Thread(()->{
   try{
    byte[] bytes=java.nio.file.Files.readAllBytes(d.file.toPath());
    if(bytes.length!=d.size)throw new IOException();
    String source=new String(bytes,StandardCharsets.UTF_8);
    String page=Base64.encodeToString((HTML_HEAD+source).getBytes(StandardCharsets.UTF_8),Base64.NO_WRAP);
    runOnUiThread(()->{
     if(!ready||!visible||!currentDocument(id,d)||!d.complete())return;
     web.evaluateJavascript("modal==='document'&&doc?.req==="+id,ok->{
      if(ready&&visible&&currentDocument(id,d)&&"true".equals(ok))openPreview(id,d,page);
     });
    });
   }catch(IOException ex){runOnUiThread(()->guideToast("网页缓存不可用，请重新打开"));}
  },"html-preview").start();
 }
 private void openPreview(int id,Document d,String page){
  closePreview(false);previewRequest=id;
  android.widget.LinearLayout panel=new android.widget.LinearLayout(this),bar=new android.widget.LinearLayout(this);
  panel.setOrientation(android.widget.LinearLayout.VERTICAL);panel.setBackgroundColor(0xffffffff);panel.setClickable(true);
  int item=Math.round(52*getResources().getDisplayMetrics().density);
  android.widget.TextView back=label("‹",32,Gravity.CENTER),title=label(d.name,15,Gravity.CENTER),menu=label("⋯",24,Gravity.CENTER);
  title.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);title.setTypeface(null,android.graphics.Typeface.BOLD);
  back.setContentDescription("返回对话");menu.setContentDescription("文件操作");back.setOnClickListener(v->closePreview(true));
  bar.addView(back,item,item);bar.addView(title,new android.widget.LinearLayout.LayoutParams(0,item,1));bar.addView(menu,item,item);
  panel.addView(bar,-1,item);
  WebView viewer=new WebView(this);WebSettings settings=viewer.getSettings();
  settings.setAllowFileAccess(false);settings.setAllowContentAccess(false);settings.setBlockNetworkLoads(true);
  settings.setAllowFileAccessFromFileURLs(false);settings.setAllowUniversalAccessFromFileURLs(false);
  settings.setDomStorageEnabled(false);settings.setGeolocationEnabled(false);settings.setJavaScriptCanOpenWindowsAutomatically(false);
  settings.setSupportMultipleWindows(true);settings.setBuiltInZoomControls(true);settings.setDisplayZoomControls(false);
  settings.setUseWideViewPort(true);settings.setLoadWithOverviewMode(true);settings.setJavaScriptEnabled(true);
  viewer.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
  viewer.setDownloadListener((u,a,c,t,l)->{});
  android.widget.TextView failure=label("网页加载失败，请从右上角查看源码或下载",14,Gravity.CENTER);
  failure.setSingleLine(false);failure.setVisibility(View.GONE);
  panel.addView(failure,new android.widget.LinearLayout.LayoutParams(-1,0,1));
  viewer.setWebViewClient(new WebViewClient(){
   private void failed(WebResourceRequest request){
    if(!request.isForMainFrame()||viewer!=preview)return;
    viewer.setVisibility(View.GONE);failure.setVisibility(View.VISIBLE);
   }
   @Override public void onReceivedError(WebView v,WebResourceRequest r,WebResourceError error){failed(r);}
   @Override public void onReceivedHttpError(WebView v,WebResourceRequest r,WebResourceResponse response){failed(r);}
   @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return true;}
   @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
    // Android also sends loadData() through this callback. Let WebView decode
    // in-memory documents and embedded assets, never delegate external loads.
    if("data".equalsIgnoreCase(r.getUrl().getScheme()))return null;
    return new WebResourceResponse("text/plain","utf-8",403,"Offline",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));
   }
  });
  final boolean[] source={false};
  menu.setOnClickListener(v->{
   android.widget.PopupMenu pop=new android.widget.PopupMenu(this,v);
   pop.getMenu().add(0,1,0,source[0]?"预览网页":"查看源码");pop.getMenu().add(0,2,1,"下载到手机");pop.getMenu().add(0,3,2,"分享");
   pop.setOnMenuItemClickListener(m->{
    if(viewer!=preview)return false;
    if(m.getItemId()==1){
     source[0]=!source[0];failure.setVisibility(View.GONE);viewer.setVisibility(View.VISIBLE);
     if(!source[0])viewer.loadData(page,"text/html","base64");
     else new Thread(()->{
      try{
       String code=Base64.encodeToString(java.nio.file.Files.readAllBytes(d.file.toPath()),Base64.NO_WRAP);
       runOnUiThread(()->{if(viewer==preview&&source[0])viewer.loadData(code,"text/plain;charset=utf-8","base64");});
      }catch(IOException e){runOnUiThread(()->guideToast("请重新打开文件"));}
     },"html-source").start();
    }else export(d,m.getItemId()==2?"save":"share");return true;
   });pop.show();
  });
  previewPanel=panel;preview=viewer;panel.addView(viewer,new android.widget.LinearLayout.LayoutParams(-1,0,1));
  web.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
  ((ViewGroup)web.getParent()).addView(panel,-1,-1);viewer.loadData(page,"text/html","base64");
 }
 private Document saving;

 // VideoView's default seek jumps to the previous keyframe. That can be
 // the start of the clip even when the user drags close to the end.
 private static final class PreviewVideo extends android.widget.VideoView {
  private android.media.MediaPlayer prepared;
  PreviewVideo(Context context){super(context);}
  @Override public void seekTo(int ms){
   if(prepared!=null && getDuration()>0){
    try{prepared.seekTo(ms,android.media.MediaPlayer.SEEK_CLOSEST);return;}
    catch(IllegalStateException released){prepared=null;}
   }
   super.seekTo(ms);
  }
  @Override public void stopPlayback(){prepared=null;super.stopPlayback();}
 }
 private android.app.Dialog reader;
 private void openReader(Document doc){
  if(!visible||!ready||!doc.complete())return;
  final Dialog dialog=new Dialog(this,android.R.style.Theme_Material_Light_NoActionBar);
  reader=dialog;
  android.widget.LinearLayout panel=new android.widget.LinearLayout(this);panel.setOrientation(1);
  android.widget.Button back=new android.widget.Button(this);back.setText("‹  返回  ·  "+doc.name);back.setSingleLine(true);back.setOnClickListener(v->dialog.dismiss());panel.addView(back);
  dialog.setContentView(panel);
  try{
   if(doc.type.equals("application/pdf")){
    final android.graphics.pdf.PdfRenderer pdf=new android.graphics.pdf.PdfRenderer(ParcelFileDescriptor.open(doc.file,ParcelFileDescriptor.MODE_READ_ONLY));
    final android.widget.ImageView view=new android.widget.ImageView(this);
    panel.addView(view,new android.widget.LinearLayout.LayoutParams(-1,0,1));
    android.widget.LinearLayout nav=new android.widget.LinearLayout(this);panel.addView(nav);
    android.widget.Button prev=new android.widget.Button(this),next=new android.widget.Button(this);
    android.widget.TextView pos=label("",16,Gravity.CENTER);
    prev.setText("上一页");next.setText("下一页");nav.addView(prev);nav.addView(pos,new android.widget.LinearLayout.LayoutParams(0,-1,1));nav.addView(next);
    int[] page={0};java.util.concurrent.ExecutorService worker=java.util.concurrent.Executors.newSingleThreadExecutor();
    Runnable render=()->{
     int index=page[0];prev.setEnabled(false);next.setEnabled(false);pos.setText((index+1)+" / "+pdf.getPageCount());
     worker.execute(()->{
      try(android.graphics.pdf.PdfRenderer.Page p=pdf.openPage(index)){
       double scale=Math.min(1900.0/Math.max(1,p.getWidth()),2500.0/Math.max(1,p.getHeight()));
       android.graphics.Bitmap pic=android.graphics.Bitmap.createBitmap(Math.max(1,(int)(p.getWidth()*scale)),Math.max(1,(int)(p.getHeight()*scale)),android.graphics.Bitmap.Config.ARGB_8888);
       pic.eraseColor(0xffffffff);p.render(pic,null,null,android.graphics.pdf.PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY);
       runOnUiThread(()->{if(dialog.isShowing()){view.setImageBitmap(pic);prev.setEnabled(index>0);next.setEnabled(index+1<pdf.getPageCount());}});
      }catch(Exception e){runOnUiThread(()->{guideToast("页面无法读取，请使用其他应用");dialog.dismiss();});}
     });
    };
    prev.setOnClickListener(v->{page[0]--;render.run();});next.setOnClickListener(v->{page[0]++;render.run();});
    dialog.setOnDismissListener(d->{worker.execute(pdf::close);worker.shutdown();reader=null;});dialog.show();render.run();
   }else if(doc.type.startsWith("video/")||doc.type.startsWith("audio/")){
    PreviewVideo video=new PreviewVideo(this);
    panel.addView(video,new android.widget.LinearLayout.LayoutParams(-1,0,1));
    android.widget.MediaController controller=new android.widget.MediaController(this);video.setMediaController(controller);
    video.setOnErrorListener((mp,w,x)->{guideToast("设备不支持此媒体格式，请使用其他应用");dialog.dismiss();return true;});
    video.setOnPreparedListener(mp->{
     if(doc.type.startsWith("video/"))video.prepared=mp;
     video.start();controller.show(4000);
    });
    dialog.setOnDismissListener(d->{video.stopPlayback();reader=null;});dialog.show();video.setVideoURI(Share.add(this,doc));
   }else guideToast("请使用其他应用打开");
  }catch(Exception e){dialog.dismiss();guideToast("无法预览，请检查格式或使用其他应用");}
 }
 // SAF document IDs are opaque. Show a virtual location, never a numeric ID as a path.
 static String location(String provider,String id){
  if("com.android.providers.downloads.documents".equals(provider)){
   if(id!=null&&id.startsWith("raw:")){
    int slash=id.lastIndexOf('/');
    if(slash>4)return id.substring(4,slash);
   }
   return "系统文件管理器 → 下载（搜索文件名）";
  }
  if("com.android.externalstorage.documents".equals(provider)&&id!=null){
   int colon=id.indexOf(':');
   if(colon>0){
    String label=id.startsWith("primary:")?"内部存储":"外部存储";
    int slash=id.lastIndexOf('/');
    return slash>colon?label+" / "+id.substring(colon+1,slash):label;
   }
  }
  return "系统文件管理器 → 最近使用（搜索文件名）";
 }
 private void remembered(String name,Uri dest){
  try{
   android.content.SharedPreferences prefs=getSharedPreferences("local-ui",MODE_PRIVATE);
   JSONArray old=new JSONArray(prefs.getString("downloads","[]")),list=new JSONArray();
   String actual=name;
   try(android.database.Cursor c=getContentResolver().query(dest,new String[]{android.provider.OpenableColumns.DISPLAY_NAME},null,null,null)){
    if(c!=null&&c.moveToFirst()&&!c.isNull(0))actual=c.getString(0);
   }catch(RuntimeException ignored){}
   list.put(actual+" · "+java.text.DateFormat.getDateTimeInstance().format(new Date())+"\n"+location(dest.getAuthority(),dest.getLastPathSegment()));
   for(int i=0;i<Math.min(29,old.length());i++)list.put(old.getString(i));
   prefs.edit().putString("downloads",list.toString()).apply();
  }catch(Exception ignored){Log.w("CodexLink","download history unavailable");}
 }

 private void export(Document doc,String action){
  if(!ready||!visible||saving!=null||web==null||!"file:///android_asset/index.html".equals(web.getUrl())||!doc.complete())return;
  try{
   if("save".equals(action)){
    saving=doc;startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(doc.type).putExtra(Intent.EXTRA_TITLE,doc.name),94);return;
   }
   boolean view="view".equals(action);if(view?!doc.viewable:!"share".equals(action))return;
   Uri uri=Share.add(this,doc);
   Intent intent=view?new Intent(Intent.ACTION_VIEW).setDataAndType(uri,doc.type):new Intent(Intent.ACTION_SEND).setType(doc.type).putExtra(Intent.EXTRA_STREAM,uri);
   intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
   intent.setClipData(android.content.ClipData.newUri(getContentResolver(),doc.name,uri));
   if(view)startActivity(intent);else startActivity(Intent.createChooser(intent,"分享文件"));
  }catch(android.content.ActivityNotFoundException e){saving=null;guideToast("未找到可打开此文件的应用，请下载或安装对应阅读器");}
  catch(RuntimeException e){saving=null;guideToast("无法打开文件操作，请重试");}
 }
 private ValueCallback<Uri[]> selected;
 @Override protected void onActivityResult(int code,int result,Intent data){
  super.onActivityResult(code,result,data);
  if(code==92){authenticated(result==RESULT_OK);return;}
  if(code==94){
   Document doc=saving;saving=null;
   Uri dest=result==RESULT_OK&&data!=null?data.getData():null;
   if(doc!=null&&dest!=null&&"content".equals(dest.getScheme()))new Thread(()->{
    try{try(InputStream in=new FileInputStream(doc.file);OutputStream out=getContentResolver().openOutputStream(dest,"wt")){
     byte[] buf=new byte[65536];int n;long count=0;while((n=in.read(buf))!=-1){out.write(buf,0,n);count+=n;}if(count!=doc.size)throw new IOException();}
     remembered(doc.name,dest);runOnUiThread(()->guideToast("已保存到手机"));
    }catch(Exception e){runOnUiThread(()->guideToast("保存失败，请检查目录权限和可用空间"));}
   }).start();return;
  }
  if(code==95){finishVerification(result==RESULT_OK);return;}
  if(code!=93 || selected==null)return;
  ValueCallback<Uri[]> cb=selected;selected=null;
  LinkedHashSet<Uri> uris=new LinkedHashSet<>();
  if(result==RESULT_OK&&data!=null){
   android.content.ClipData clip=data.getClipData();
   if(clip!=null)for(int n=0;n<clip.getItemCount();n++)uris.add(clip.getItemAt(n).getUri());
   if(data.getData()!=null)uris.add(data.getData());
   for(Uri u:uris)if(u==null||!"content".equals(u.getScheme())){guideToast("所选文件不可用，请重新选择");cb.onReceiveValue(null);return;}
  }
  cb.onReceiveValue(uris.isEmpty()?null:uris.toArray(new Uri[0]));
 }
 protected void onCreate(Bundle b){
  super.onCreate(b);runtime(this).bind(this);opened="";
  manager().createNotificationChannel(new NotificationChannel(REPLY,"对话回复",NotificationManager.IMPORTANCE_DEFAULT));
  manager().createNotificationChannel(new NotificationChannel(APPROVAL,"提问与审批提醒",NotificationManager.IMPORTANCE_HIGH));
  web=new WebView(this);
  android.widget.FrameLayout frame=new android.widget.FrameLayout(this);
  frame.addView(web);
  gate=new android.widget.Button(this);gate.setText("点此解锁 Codex Link");gate.setOnClickListener(v->authenticate());
  frame.addView(gate,new android.widget.FrameLayout.LayoutParams(-1,-1));cover(lockEnabled());
  getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
  if(Build.VERSION.SDK_INT>=30){
   getWindow().setDecorFitsSystemWindows(false);
   frame.setOnApplyWindowInsetsListener((v,insets)->{
    android.graphics.Insets edge=insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
    if(v.getPaddingBottom()!=edge.bottom)Log.i("CodexLink","bottomInset "+edge.bottom);
    v.setPadding(edge.left,edge.top,edge.right,edge.bottom);
    return WindowInsets.CONSUMED;
   });
  }
  web.getSettings().setJavaScriptEnabled(true);
  web.getSettings().setAllowFileAccess(false);
  web.getSettings().setAllowContentAccess(false);
  web.getSettings().setBlockNetworkLoads(true);
  web.addJavascriptInterface(new Phone(),"Phone");
  web.setWebChromeClient(new WebChromeClient(){
   @Override public boolean onShowFileChooser(WebView v,ValueCallback<Uri[]> cb,FileChooserParams params){
    if(selected!=null || !ready || !"file:///android_asset/index.html".equals(v.getUrl()))return false;
    if(importNow&&sharedFiles!=null&&!locked){Uri[] incoming=sharedFiles;sharedFiles=null;importNow=false;cb.onReceiveValue(incoming);return true;}
    String[] types=params.getAcceptTypes();
    String type=(types!=null && types.length==1)?types[0]:"*/*";
    boolean media="image/*".equals(type)||"video/*".equals(type);
    Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(media?type:"*/*");
    boolean multi=params.getMode()==FileChooserParams.MODE_OPEN_MULTIPLE;
    i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,multi);
    if(media){
     Intent album=Build.VERSION.SDK_INT>=33?new Intent(android.provider.MediaStore.ACTION_PICK_IMAGES).setType(type):new Intent(multi?Intent.ACTION_GET_CONTENT:Intent.ACTION_PICK).setType(type);
     if(multi&&Build.VERSION.SDK_INT>=33)album.putExtra(android.provider.MediaStore.EXTRA_PICK_IMAGES_MAX,4);
     else album.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,multi);
     album.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
     selected=cb;
     try{startActivityForResult(album,93);return true;}catch(android.content.ActivityNotFoundException unavailable){ /* use documents */ }
    }
    i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
    selected=cb;
    try{startActivityForResult(i,93);}catch(RuntimeException ex){selected=null;cb.onReceiveValue(null);}
    return true;
   }
  });
  web.setWebViewClient(new WebViewClient(){
   public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return true;}
   public boolean onRenderProcessGone(WebView v,RenderProcessGoneDetail detail){ready=false;if(!isFinishing())recreate();return true;}
   public void onPageFinished(WebView v,String u){
    if(v==web && "file:///android_asset/index.html".equals(u)){ready=true;transport.pageReady(Probe.this);deliver();}
   }
  });
  if(Build.VERSION.SDK_INT>=33)getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
    android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,this::navigateBack);
  setContentView(frame);
  web.loadUrl("file:///android_asset/index.html");
 }
 private void navigateBack(){
  if(locked){moveTaskToBack(true);return;}
  if(preview!=null){closePreview(true);return;}
  if(!ready){moveTaskToBack(true);return;}
  web.evaluateJavascript("goBackToList()",res->{
   if(!isDestroyed() && !"true".equals(res))moveTaskToBack(true);
  });
 }
 @Override public void onBackPressed(){navigateBack();}
 protected void onDestroy(){if(reader!=null)reader.dismiss();closePreview(false);if(isFinishing())stopService(new Intent(this,LinkService.class));ready=false;pauseDownload();if(selected!=null){selected.onReceiveValue(null);selected=null;}transport.unbind(this);web.destroy();web=null;super.onDestroy();}

 // This singleton never keeps a destroyed Activity. The service and the page share one
 // consumer of the native stream; a renderer is not needed to post or expire notices.
 private static final class Transport extends android.content.ContextWrapper implements Runnable {
  final Handler h=new Handler(Looper.getMainLooper());
  final java.util.concurrent.ExecutorService writer=java.util.concurrent.Executors.newSingleThreadExecutor();
  Probe page;
  boolean serving,started,online,modern,background,questionSupport;
  volatile boolean blocked;
  long previous,lastReply,waitUntil,lease=90000;
  String barrier="";
  Transport(Context c){super(c);cm=getSystemService(ConnectivityManager.class);}
  boolean hasPage(){return page!=null&&page.ready;}
  NotificationManager manager(){return getSystemService(NotificationManager.class);}
  boolean pref(String key){return getSharedPreferences("network",MODE_PRIVATE).getBoolean(key,false);}
  void start(){
   if(started)return;
   started=true;previous=SystemClock.elapsedRealtime();boot(getFilesDir().getAbsolutePath());
   cm.registerDefaultNetworkCallback(callback,h);h.post(this);
  }
  void bind(Probe p){page=p;start();}
  void pageReady(Probe p){
   if(page!=p)return;
   checkGap();if(!blocked)attach();else p.web.evaluateJavascript("recoverLink()",null);
   h.removeCallbacks(this);h.post(this);
  }
  void unbind(Probe p){if(page==p){page=null;opened="";}stopIfUnused();}
  void stopIfUnused(){
   if(page!=null||serving||!started)return;
   h.removeCallbacks(this);h.removeCallbacks(changed);cm.unregisterNetworkCallback(callback);
   started=false;online=false;blocked=false;barrier="";tasks.clear();clearNotes(98,null);
  }
  void write(String text){writer.execute(()->send(Base64.encodeToString(text.getBytes(StandardCharsets.UTF_8),Base64.NO_WRAP)));}
  void renew(JSONObject live){
   if(!pref(APPROVAL)||!manager().areNotificationsEnabled())return;
   // Renew existing notifications only: never resurrect a dismissed or expired card.
   for(android.service.notification.StatusBarNotification n:manager().getActiveNotifications()){
    if(n.getId()!=98)continue;
    long left=Math.min(lease,live.optLong(n.getTag()));
    if(left<=0){cancel(98,n.getTag());continue;}
    Notification renewed=Notification.Builder.recoverBuilder(this,n.getNotification()).setOnlyAlertOnce(true).setTimeoutAfter(left).build();
    manager().notify(n.getTag(),98,renewed);
   }
  }
  void checkGap(){
   long now=SystemClock.elapsedRealtime(),gap=now-previous;previous=now;
   if(background&&gap>=9000){
    if(pref(KEEP))getSharedPreferences("network",MODE_PRIVATE).edit().putBoolean("delayed",true).apply();
    clearNotes(98,null);tasks.clear();status="正在核对连接";refreshStatus();checkLink();
    if(online){
     blocked=true;barrier=UUID.randomUUID().toString().replace("-", "");waitUntil=now+9000;
     if(hasPage())page.web.evaluateJavascript("recoverLink()",null);
     if(modern)write("{\"op\":\"wakeSync\",\"wake\":\""+barrier+"\",\"after\":"+lastReply+"}");
     else redial();
    }else{
     // No confirmed session: discard the backlog, keeping only the native connection snapshot.
     attach();status="等待连接";refreshStatus();
    }
   }
   background=page==null||!page.visible;
   if(blocked&&now>=waitUntil){waitUntil=now+10000;redial();checkLink();}
  }
  JSONArray fresh(JSONArray batch)throws JSONException{
   if(!blocked)return batch;
   JSONArray clean=new JSONArray();
   for(int j=0;j<batch.length();j++){
    JSONObject m=batch.getJSONObject(j);String op=m.optString("op");
    if(blocked){
     boolean disconnect=op.equals("network")&&!m.optString("s").startsWith("node ");
     if(!disconnect&&!(op.equals("status")&&(!m.optBoolean("ready")||barrier.equals(m.optString("wake")))))continue;
     blocked=false;barrier="";
    }
    clean.put(m);
   }
   return clean;
  }
  public void run(){
   if(!started)return;
   try{
    checkGap();
    if(hasPage()||serving){
     String b=poll();
     if(b!=null){
      String raw=new String(Base64.decode(b,Base64.DEFAULT),StandardCharsets.UTF_8);
      boolean gated=blocked;
      if(gated||raw.contains("Preview")||raw.contains("\"question\"")||raw.contains("\"dismiss\"")||raw.contains("activityStatus")||raw.contains("resolved")||raw.contains("threads")||raw.contains("taskRows")||raw.contains("network")||raw.contains("status")||raw.contains("managed")||raw.contains("approvalLease")||raw.contains("catalog")){
       JSONArray frames=fresh(new JSONArray(raw));if(frames.length()==0)return;
       alerts(frames);
       if(gated)b=Base64.encodeToString(frames.toString().getBytes(StandardCharsets.UTF_8),Base64.NO_WRAP);
      }
      if(hasPage())page.web.evaluateJavascript("receive('"+b+"')",null);
     }
    }
   }catch(Exception e){Log.w("CodexLink","reader: "+e.getClass().getSimpleName());}
   finally{if(started)h.postDelayed(this,hasPage()&&page.visible?65:blocked?180:650);}
  }
 private void refreshStatus(){if(serving&&pref(KEEP)&&manager().areNotificationsEnabled()&&manager().getNotificationChannel(CHANNEL)!=null)manager().notify(96,statusNote(this));}
 private void cancel(int id,String tag){manager().cancel(tag,id);}
 private void clearNotes(int id,String tid){
  if(id==98)clearNotes(99,tid);
  for(android.service.notification.StatusBarNotification n:manager().getActiveNotifications()){
   if(n.getId()==id&&(tid==null||tid.equals(n.getNotification().extras.getString("thread"))))cancel(id,n.getTag());
  }
 }
 private void task(String tid,String title,boolean active,boolean waiting){
  tasks.remove(tid);if(active||waiting)tasks.put(tid,title+(waiting?" · 等待审批":" · 正在思考"));
 }

 private JSONObject options(){
  try{return new JSONObject(getSharedPreferences("local-ui",MODE_PRIVATE).getString("options","{}"));}catch(Exception ex){return new JSONObject();}
 }
 private boolean quiet(JSONObject o){
  if(!o.optBoolean("quiet"))return false;
  String now=new java.text.SimpleDateFormat("HH:mm",Locale.US).format(new Date());
  String from=o.optString("from","22:00"),to=o.optString("to","08:00");
  return from.compareTo(to)>0?now.compareTo(from)>=0||now.compareTo(to)<0:now.compareTo(from)>=0&&now.compareTo(to)<0;
 }
 private final Runnable connectionWarning=()->{
  if(serving&&!online&&options().optBoolean("disconnect")&&!quiet(options())&&pref(REPLY)&&manager().areNotificationsEnabled())
   manager().notify(100,note(this,REPLY,"Codex Link","连接尚未恢复，点按检查电脑状态","").setAutoCancel(true).build());
 };

 private void alerts(JSONArray frames){
  try{
   boolean refresh=false;
   for(int i=0;i<frames.length();i++){
    JSONObject m=frames.getJSONObject(i);String op=m.optString("op"),tid=m.optString("tid"),title=m.optString("title","新对话");
    // A lost connection can be followed by buffered previews in the same poll.
    // Ignore all business notifications until a new ready status arrives.
    if(!online&&!op.equals("status")&&!op.equals("network"))continue;
    if(op.equals("approvalLease")){renew(m.getJSONObject("live"));continue;}
    if(op.equals("replyPreview"))lastReply=m.optLong("seq",lastReply);
    if(op.equals("catalog"))lastReply=0;
    if(op.equals("status")||op.equals("network")&&!m.optString("s").startsWith("node ")){
     boolean hadLink=online;online=m.optBoolean("ready");if(online){h.removeCallbacks(connectionWarning);manager().cancel(100);}else if(hadLink)h.postDelayed(connectionWarning,30000);modern=m.optBoolean("wakeSync");questionSupport=m.optBoolean("extras");lastReply=0;
     lease=modern?Math.min(15000,Math.max(1,m.optInt("leaseMs",15000))):90000;
     if(online&&!hasPage())write("{\"op\":\"catalog\",\"replyAlerts\":"+pref(REPLY)+",\"approvalAlerts\":"+pref(APPROVAL)+"}");
     tasks.clear();clearNotes(98,null);status=m.optBoolean("ready")?"已连接":"等待连接";refresh=true;continue;
    }
    if(op.equals("threads")||op.equals("taskRows")){
     JSONArray rows=m.getJSONArray("rows");for(int j=0;j<rows.length();j++){
      JSONObject row=rows.getJSONObject(j);if(tasks.containsKey(row.getString("id"))||row.optBoolean("active")||row.optBoolean("pending")){task(row.getString("id"),row.getString("title"),row.optBoolean("active"),row.optBoolean("pending"));refresh=true;}
     }continue;
    }
    if(op.equals("managed")&&!m.optString("action").equals("rename")){String id=m.getString("target");tasks.remove(id);clearNotes(97,id);clearNotes(98,id);refresh=true;continue;}
    JSONObject prefs=options();boolean hidden=prefs.optBoolean("private");boolean finish=false;
    if(op.equals("activityStatus")){
     task(tid,title,m.optBoolean("active"),m.optBoolean("pending"));refresh=true;
     String result=m.optString("outcome");
     if(result.isEmpty()||quiet(prefs))continue;
     finish=true;
     m.put("text",result.equals("failed")?"任务失败":result.equals("interrupted")||result.equals("cancelled")?"任务中断":"任务完成");
    }
    if(op.equals("resolved")||op.equals("dismiss")){cancel(98,m.getString("id"));cancel(99,m.getString("id"));continue;}
    boolean question=op.equals("questionPreview")||(!questionSupport&&op.equals("question"));
    boolean ask=op.equals("approvalPreview")||question;if(!finish&&!ask&&!op.equals("replyPreview"))continue;
    if(quiet(prefs)||!ask&&!finish&&prefs.optBoolean("finishOnly"))continue;
    String channel=ask?APPROVAL:REPLY;
    if(!tid.matches("[a-zA-Z0-9_-]{1,128}")||!pref(channel)||!manager().areNotificationsEnabled()||hasPage()&&page.visible&&tid.equals(opened))continue;
    String body=question?"有问题等待回答 · 点按查看":ask?m.getString("kind")+"待审批 · 点按查看":m.getString("text");
    if(hidden){title="Codex Link";body=question?"有问题等待回答":ask?"有待审批事项":finish?"任务状态已更新":"有新回复";}
    Notification.Builder b=note(this,channel,title,body,tid).setAutoCancel(true).setStyle(new Notification.BigTextStyle().bigText(body));
    Bundle extras=new Bundle();extras.putString("thread",tid);b.addExtras(extras);
    if(ask){
     if(!seen.add(m.getString("id")))b.setGroup("quiet-reconnect").setGroupAlertBehavior(Notification.GROUP_ALERT_SUMMARY);
     if(seen.size()>256)seen.remove(seen.iterator().next());
    }
    if(ask)b.setTimeoutAfter(question&&!questionSupport?300000:Math.max(1,Math.min(lease,m.optLong("ttl",15000))));
    manager().notify(ask?m.getString("id"):tid,ask?(question&&!questionSupport?99:98):97,b.build());
   }
   if(refresh)refreshStatus();
  }catch(Exception e){Log.w("CodexLink","notification skipped: "+e.getClass().getSimpleName());}
 }
 private ConnectivityManager cm;
 private Network lastNetwork;
 private final Runnable changed=()->checkLink();

 private final ConnectivityManager.NetworkCallback callback = new ConnectivityManager.NetworkCallback(){
  @Override public void onAvailable(Network n){
   if(lastNetwork!=null && !lastNetwork.equals(n)){
    Log.i("CodexLink","default network changed");
    h.removeCallbacks(changed);h.postDelayed(changed,1300);
   }
   lastNetwork=n;
  }
 };
 }
}
