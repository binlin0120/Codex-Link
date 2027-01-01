package io.github.binlin0120.codexlink;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.X509EncodedKeySpec;
import org.json.*;
import android.content.Intent;
import android.net.Uri;
import android.util.Base64;
import javax.net.ssl.HttpsURLConnection;

final class Updates {
 static InputStream open(String url)throws Exception{
  for(int i=0;i<5;i++){
   URL u=new URL(url);
   String host=u.getHost();
   if(!"https".equals(u.getProtocol())||!(host.equals("api.github.com")||host.equals("github.com")||host.endsWith(".githubusercontent.com")))throw new IOException();
   HttpsURLConnection c=(HttpsURLConnection)u.openConnection();
   c.setInstanceFollowRedirects(false);c.setConnectTimeout(12000);c.setReadTimeout(20000);c.setRequestProperty("User-Agent","CodexLink-Android");
   int status=c.getResponseCode();
   if(status==200)return c.getInputStream();
   if(status<300||status>=400)throw new IOException();
   url=c.getHeaderField("Location");c.disconnect();
  }
  throw new IOException();
 }
 static String read(InputStream input,int limit)throws Exception{
  try(InputStream in=input;ByteArrayOutputStream out=new ByteArrayOutputStream()){
   byte[] buf=new byte[8192];int n;
   while((n=in.read(buf))!=-1){if(out.size()+n>limit)throw new IOException();out.write(buf,0,n);}
   return new String(out.toByteArray(),StandardCharsets.UTF_8);
  }
 }
 static JSONObject verified(String raw,String key)throws Exception{
  JSONObject envelope=new JSONObject(raw);
  byte[] data=Base64.decode(envelope.getString("data"),0);
  Signature v=Signature.getInstance("SHA256withRSA");
  v.initVerify(KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(Base64.decode(key,0))));
  v.update(data);
  if(!v.verify(Base64.decode(envelope.getString("signature"),0)))throw new SignatureException();
  return new JSONObject(new String(data,StandardCharsets.UTF_8));
 }
 static long rank(String s)throws Exception{
  if(!s.matches("[0-9]{1,3}\\.[0-9]{1,3}\\.[0-9]{1,3}(-(beta|rc)\\.[0-9]{1,3})?"))throw new IOException();
  String[] p=s.split("[.-]");
  return ((Long.parseLong(p[0])*1000+Long.parseLong(p[1]))*1000+Long.parseLong(p[2]))*3000+(p.length==3?2999:(p[3].equals("rc")?1000:0)+Long.parseLong(p[4]));
 }
 static JSONObject check(Probe a,boolean beta,String requested){
  JSONObject r=new JSONObject();
  try{
   JSONObject config=new JSONObject(read(a.getAssets().open("release-config.json"),8192));
   String repo=config.getString("repo"),key=config.getString("key");
   if(!repo.matches("[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")||key.isEmpty())return r.put("message","发布仓库或签名公钥尚未配置。");
   JSONArray tags;
   try{
    tags=new JSONArray(read(open("https://api.github.com/repos/"+repo+"/releases?per_page=30"),4194304));
   }catch(IOException|JSONException unavailable){
    tags=new JSONArray(read(open("https://raw.githubusercontent.com/"+repo+"/main/updates/channels.json"),65536));
   }
   long current=rank(config.getString("version")),best=0;String version="";
   for(int i=0;i<tags.length();i++){
    JSONObject t=tags.getJSONObject(i);String tag=t.getString("tag_name");
    if(t.optBoolean("draft")||!tag.startsWith("v")||(!beta&&(t.optBoolean("prerelease")||tag.contains("-"))))continue;
    long n;try{n=rank(tag.substring(1));}catch(Exception bad){continue;}
    if(n>best){best=n;version=tag.substring(1);}
   }
   if(best==0)return r.put("message","这个渠道还没有可用版本。");
   if(best<=current)return r.put("message","当前渠道暂无更新。");
   String base="https://github.com/"+repo+"/releases/download/v"+version+"/";
   JSONObject m=verified(read(open(base+"release.json"),131072),key);
   if(!version.equals(m.getString("version"))||!repo.equals(m.getString("repo")))throw new SignatureException();
   boolean ok=m.getInt("minProtocol")<=config.getInt("protocol");
   r.put("release",m).put("compatible",ok);
   if(!ok||requested.isEmpty())return r.put("message",ok?"发现新版本":"请先升级双端协议，暂不支持单端更新。");
   if(!requested.equals(version))throw new SignatureException();
   JSONObject f=m.getJSONObject("android");
   Probe.Document file=new Probe.Document(a,"CodexLink.apk",f.getInt("size"));
   MessageDigest hash=MessageDigest.getInstance("SHA-256");
   try(InputStream in=open(base+"CodexLink.apk");FileOutputStream out=new FileOutputStream(file.file)){
    byte[] buf=new byte[65536];int count=0,n;
    while((n=in.read(buf))!=-1){count+=n;if(count>file.size)throw new IOException();hash.update(buf,0,n);out.write(buf,0,n);}
   }
   if(!file.complete()||!MessageDigest.isEqual(hash.digest(),Base64.decode(f.getString("sha256"),0)))throw new SignatureException();
   android.content.pm.PackageManager pm=a.getPackageManager();
   android.content.pm.PackageInfo pkg=pm.getPackageArchiveInfo(file.file.getPath(),android.content.pm.PackageManager.GET_SIGNING_CERTIFICATES);
   android.content.pm.PackageInfo now=pm.getPackageInfo(a.getPackageName(),android.content.pm.PackageManager.GET_SIGNING_CERTIFICATES);
   if(pkg==null||!a.getPackageName().equals(pkg.packageName)||!version.equals(pkg.versionName)||pkg.getLongVersionCode()<=now.getLongVersionCode()||
     !java.util.Arrays.equals(pkg.signingInfo.getApkContentsSigners(),now.signingInfo.getApkContentsSigners()))throw new SignatureException();
   a.runOnUiThread(()->{
    if(a.isFinishing()||a.isDestroyed())return;
    try{
     if(!pm.canRequestPackageInstalls()){
      a.startActivity(new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+a.getPackageName())));return;}
     a.startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(Probe.Share.add(a,file),"application/vnd.android.package-archive").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
    }catch(Exception error){android.widget.Toast.makeText(a,"无法打开系统安装器",1).show();}
   });
   return r.put("message",pm.canRequestPackageInstalls()?"已校验，请在系统安装器中确认。":"请允许安装来源后再次点击下载。");
  }catch(Exception error){
   try{return new JSONObject().put("message",error instanceof GeneralSecurityException?"发布签名、版本或安装包校验失败，已取消。":"无法获取或读取更新，请稍后重试。");}catch(Exception ignored){return new JSONObject();}
  }
 }
}
