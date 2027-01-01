using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;
using Microsoft.Win32;

class Setup {
    const string Key=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ChengYingPlayer";
    static string root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ChengYingPlayer");
    static string link=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),"澄映.lnk");
    static string exe=Assembly.GetExecutingAssembly().Location;
    static string Quote(string s){return "\""+s+"\"";}
    static void Run(string program,string args,string cwd){
        using(var p=Process.Start(new ProcessStartInfo(program,args){UseShellExecute=false,WorkingDirectory=cwd})){
            p.WaitForExit();
            if(p.ExitCode!=0) throw new Exception(Path.GetFileName(program)+" 失败 "+p.ExitCode);
        }
    }
    static void Verify(string path,string expected){
        using(var sha=SHA256.Create())
        using(var f=File.OpenRead(path)){
            if(!BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").Equals(expected,StringComparison.OrdinalIgnoreCase))
                throw new Exception("校验失败 "+Path.GetFileName(path));
        }
    }
    static void Install(string dir){
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
        using(var zip=new ZipArchive(stream)) zip.ExtractToDirectory(dir);
        string libs=Path.Combine(dir,"Lib","site-packages");
        Directory.CreateDirectory(libs);
        foreach(string row in File.ReadAllLines(Path.Combine(dir,"windows-downloads.txt"))){
            var parts=row.Split(' ');
            string url=parts[1], name=Path.GetFileName(url);
            string file=Path.Combine(dir,name);
#if EMBED_MPV
            if(name.EndsWith(".7z")){
                Console.WriteLine("解包并验证内置 mpv");
                using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("mpv"))
                using(var output=File.Create(file)) input.CopyTo(output);
            } else {
                string host=new Uri(url).Host;
                if(host!="www.python.org" && host!="files.pythonhosted.org")
                    throw new Exception("未知下载源 "+host);
                Console.WriteLine("下载并验证 "+host+" / "+name);
                Run(Path.Combine(Environment.SystemDirectory,"curl.exe"),"-q -fsS --proto =https --retry 2 --max-time 900 -o "+Quote(file)+" "+Quote(url),dir);
            }
#else
            Console.WriteLine("下载并验证 "+name);
            string cache=Environment.GetEnvironmentVariable("CHENGYING_DOWNLOAD_CACHE");
            if(cache!=null && File.Exists(Path.Combine(cache,parts[0]))) File.Copy(Path.Combine(cache,parts[0]),file);
            else Run(Path.Combine(Environment.SystemDirectory,"curl.exe"),"-fSL --proto =https --proto-redir =https --retry 2 --max-time 900 -o "+Quote(file)+" "+Quote(url),dir);
#endif
            Verify(file,parts[0]);
            if(name.EndsWith(".7z")){
                Run(Path.Combine(Environment.SystemDirectory,"tar.exe"),"-xf "+Quote(file)+" libmpv-2.dll",dir);
                Verify(Path.Combine(dir,"libmpv-2.dll"),"0CDEA144D82472C0FA7B74E6184D30CBEA123D2BCAD9F4F8DEC9BDED4FCCB62A");
            } else ZipFile.ExtractToDirectory(file,name.EndsWith(".whl")?libs:dir);
            File.Delete(file);
        }
        File.WriteAllText(Path.Combine(dir,"python311._pth"),"python311.zip\n.\nLib/site-packages\nimport site\n");
        Run(Path.Combine(dir,"python.exe"),"-I -c \"import player,media_ui,cryptography; print(player.mpv.MPV(vo='null').mpv_version)\"",dir);
        File.Copy(exe,Path.Combine(dir,"Uninstall.exe"));
    }
    [STAThread] static int Main(string[] args){
        bool quiet=Array.IndexOf(args,"/quiet")>=0;
        bool remove=Array.IndexOf(args,"/remove")>=0;
        try{
            if(!quiet && MessageBox.Show(remove?"卸载澄映并删除程序目录？个人设置和模型会保留。":"为当前用户安装澄映基础播放器？\n将从 Python.org、PyPI 和 GitHub 下载约 170 MB 依赖，按各自许可使用。无需管理员权限。请保持联网。\n\n"+root,"澄映",MessageBoxButtons.OKCancel)!=DialogResult.OK) return 2;
            if(remove){
                if(!File.Exists(Path.Combine(root,"windows-downloads.txt")) || (File.GetAttributes(root)&FileAttributes.ReparsePoint)!=0) throw new Exception("未找到安装目录");
                if(exe.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase)){
                    string temp=Path.Combine(Path.GetTempPath(),Guid.NewGuid()+".exe");
                    File.Copy(exe,temp);
                    Process.Start(new ProcessStartInfo(temp,"/remove /quiet /wait "+Process.GetCurrentProcess().Id){WorkingDirectory=Path.GetTempPath(),UseShellExecute=false});
                    return 0;
                }
                if(args.Length==4 && args[2]=="/wait"){
                    try{Process.GetProcessById(int.Parse(args[3])).WaitForExit(5000);}catch(ArgumentException){}
                }
                foreach(string name in new[]{"澄映.exe","python.exe","pythonw.exe","libmpv-2.dll"}){
                    string path=Path.Combine(root,name);
                    if(File.Exists(path)) using(File.Open(path,FileMode.Open,FileAccess.ReadWrite,FileShare.None)){}
                }
                string marker=Path.Combine(root,"windows-downloads.txt");
                foreach(string folder in Directory.GetDirectories(root)) Directory.Delete(folder,true);
                foreach(string path in Directory.GetFiles(root))
                    if(path!=marker && Path.GetFileName(path)!="Uninstall.exe") File.Delete(path);
                File.Delete(Path.Combine(root,"Uninstall.exe"));
                File.Delete(marker);
                Directory.Delete(root);
                File.Delete(link);
                Registry.CurrentUser.DeleteSubKeyTree(Key,false);
                return 0;
            }
            if(Directory.Exists(root)||File.Exists(link)) throw new Exception("已存在程序目录或同名快捷方式，请先卸载旧版。");
            string stage=root+"-"+Guid.NewGuid();
            Directory.CreateDirectory(stage);
            try{Install(stage);Directory.Move(stage,root);}
            finally{if(Directory.Exists(stage))Directory.Delete(stage,true);}
            string app=Path.Combine(root,"澄映.exe");
            using(var key=Registry.CurrentUser.CreateSubKey(Key)){
                key.SetValue("DisplayName","澄映 · 本地播放器");
                key.SetValue("DisplayIcon",app);
                key.SetValue("UninstallString",Quote(Path.Combine(root,"Uninstall.exe"))+" /remove");
            }
            dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            dynamic shortcut=shell.CreateShortcut(link);
            shortcut.TargetPath=app;
            shortcut.WorkingDirectory=root;
            shortcut.Save();
            if(!quiet) MessageBox.Show("安装完成，请在开始菜单打开澄映。","澄映");
            return 0;
        }catch(Exception e){
            Console.Error.WriteLine(e);
            if(!quiet || args.Length==4)MessageBox.Show(remove?"请先关闭澄映及相关进程，再重试。\n"+e.Message:e.Message,"澄映安装程序");
            return 1;
        }
    }
}
