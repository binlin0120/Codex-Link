using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;
[assembly: AssemblyCompany("林琛")]
[assembly: AssemblyProduct("Codex Link")]
[assembly: AssemblyTitle("Codex Link 安装器")]
[assembly: AssemblyFileVersion("1.0.0.2000")]
[assembly: AssemblyInformationalVersion("1.0.0")]
class Setup {
 const string key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\CodexLink";
 const string run=@"Software\Microsoft\Windows\CurrentVersion\Run";
 const string version="1.0.0";
 static string root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Programs","CodexLink");
 static string exe=Path.Combine(root,"CodexLink.exe"),setup=Path.Combine(root,"CodexLink-Setup.exe");
 static string menu=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),"Codex Link.lnk");
 static string me=Assembly.GetExecutingAssembly().Location;
 static bool confirm(string s){return MessageBox.Show(s,"Codex Link "+version,MessageBoxButtons.OKCancel,MessageBoxIcon.Information)==DialogResult.OK;}
 static void unpack(string dest){
  using(Stream payload=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
  using(FileStream output=new FileStream(dest,FileMode.CreateNew,FileAccess.Write)){payload.CopyTo(output);}
  using(var sha=SHA256.Create())using(var stream=File.OpenRead(dest)){
   var digest=BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","").ToLowerInvariant();
   if(digest!="PAYLOAD_HASH")throw new InvalidDataException("安装内容校验失败。");
  }
 }
 static void place(string source,string final){
  if(File.Exists(final))File.Replace(source,final,final+".previous",true);
  else File.Move(source,final);
 }
 static void undo(string path,bool existed){
  if(existed&&File.Exists(path+".previous"))File.Replace(path+".previous",path,null);
  else if(!existed&&File.Exists(path))File.Delete(path);
 }
 static void install(string dir,bool test,bool simulateFailure=false){
  Directory.CreateDirectory(dir);
  if((File.GetAttributes(dir)&FileAttributes.ReparsePoint)!=0)throw new IOException("安装目录不能是链接。");
  string stage=Path.Combine(dir,Guid.NewGuid().ToString("N")+".exe"),helper=stage+".setup";
  string app=Path.Combine(dir,"CodexLink.exe"),installer=Path.Combine(dir,"CodexLink-Setup.exe");
  bool existed=File.Exists(app),prior=File.Exists(installer),appPlaced=false,setupPlaced=false;
  try{
   unpack(stage);File.Copy(me,helper);
   place(stage,app);appPlaced=true;place(helper,installer);setupPlaced=true;
   if(test&&simulateFailure)throw new InvalidDataException("rollback-test");
   if(test)return;
   var probe=Process.Start(new ProcessStartInfo(app,"--check-build"){UseShellExecute=false,CreateNoWindow=true});
   if(!probe.WaitForExit(40000)||probe.ExitCode!=0)throw new Exception("自检失败，已尝试恢复旧版本。");
   dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));dynamic shortcut=shell.CreateShortcut(menu);
   shortcut.TargetPath=app;shortcut.WorkingDirectory=dir;shortcut.Save();
   using(RegistryKey k=Registry.CurrentUser.CreateSubKey(key)){
    k.SetValue("Publisher","林琛");k.SetValue("DisplayName","Codex Link");k.SetValue("DisplayVersion",version);k.SetValue("DisplayIcon",app);
    k.SetValue("UninstallString","\""+installer+"\" --uninstall");k.SetValue("InstallLocation",dir);
   }
   using(RegistryKey k=Registry.CurrentUser.OpenSubKey(run,true)){
    if(k!=null&&k.GetValue("CodexLinkCompanion")!=null)k.SetValue("CodexLinkCompanion","\""+app+"\"");
   }
  }catch{
   if(appPlaced)undo(app,existed);if(setupPlaced)undo(installer,prior);throw;
  }finally{File.Delete(stage);File.Delete(helper);}
 }
 static bool busy(){
  Mutex m;if(!Mutex.TryOpenExisting(@"Local\CodexLinkOriginalWindowV3",out m))return false;m.Dispose();return true;
 }
 [STAThread] static int Main(string[] args){
  bool test=args.Length==1&&args[0]=="--self-test";
  try{
   if(test){
    string temp=Path.Combine(Path.GetTempPath(),"CodexLinkQA-"+Guid.NewGuid().ToString("N"));
    try{
     install(temp,true);install(temp,true);
     string old=Path.Combine(temp,"CodexLink.exe"),helper=Path.Combine(temp,"CodexLink-Setup.exe");
     File.WriteAllText(old,"prior-app");File.WriteAllText(helper,"prior-setup");
     try{install(temp,true,true);return 3;}catch(InvalidDataException e){if(e.Message!="rollback-test")throw;}
     if(File.ReadAllText(old)!="prior-app"||File.ReadAllText(helper)!="prior-setup")return 4;
     install(temp,true);return 0;
    }
    finally{foreach(string name in new[]{"CodexLink.exe","CodexLink-Setup.exe"}){File.Delete(Path.Combine(temp,name));File.Delete(Path.Combine(temp,name+".previous"));}if(Directory.Exists(temp))Directory.Delete(temp);}
   }
   bool update=args.Length==2&&args[0]=="--update";
   if(update){int id=int.Parse(args[1]);try{Process.GetProcessById(id).WaitForExit(15000);}catch(ArgumentException){}}
   if(busy())throw new Exception("请先保存任务，从托盘退出共享 Codex 和伴侣后再试。");
   if(args.Length==1&&args[0]=="--uninstall"){
    if(!confirm("卸载 Codex Link？保留配对和偏好设置，不影响原版 Codex。"))return 0;
    if(!Directory.Exists(root)||(File.GetAttributes(root)&FileAttributes.ReparsePoint)!=0)return 2;
    File.Delete(exe);File.Delete(exe+".previous");File.Delete(setup+".previous");File.Delete(menu);
    using(var k=Registry.CurrentUser.OpenSubKey(run,true)){
     if(k!=null&&(string)k.GetValue("CodexLinkCompanion")=="\""+exe+"\"")k.DeleteValue("CodexLinkCompanion");
    }
    Registry.CurrentUser.DeleteSubKeyTree(key,false);
    if(!String.Equals(me,setup,StringComparison.OrdinalIgnoreCase))File.Delete(setup);
    else{
     string cleaner=Path.Combine(Path.GetTempPath(),"CodexLink-Cleanup-"+Guid.NewGuid().ToString("N")+".exe");
     File.Copy(me,cleaner);Process.Start(cleaner,"--finish "+Process.GetCurrentProcess().Id);
    }
    return 0;
   }
   if(args.Length==2&&args[0]=="--finish"){
    try{Process.GetProcessById(int.Parse(args[1])).WaitForExit(10000);}catch(ArgumentException){}
    if(!busy()&&Registry.CurrentUser.OpenSubKey(key)==null&&Directory.Exists(root)&&(File.GetAttributes(root)&FileAttributes.ReparsePoint)==0){
     File.Delete(setup);if(Directory.GetFileSystemEntries(root).Length==0)Directory.Delete(root);
    }return 0;
   }
   if(!update&&!confirm("为当前用户安装到\n"+root+"\n\n保留原版 Codex、配对和设置。"))return 0;
   install(root,false);
   if(update||confirm("安装完成，立即启动伴侣？"))Process.Start(exe);
   return 0;
  }catch(Exception ex){if(!test)MessageBox.Show(ex.Message,"Codex Link");return 1;}
 }
}
