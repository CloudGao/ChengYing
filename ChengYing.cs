using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;
[assembly: AssemblyTitle("澄映")]
[assembly: AssemblyProduct("澄映播放器")]
[assembly: AssemblyDescription("澄映 · 本地智能播放器")]
[assembly: AssemblyVersion("1.0.0.0")]
class ChengYing {
    [DllImport("python311.dll", CallingConvention=CallingConvention.Cdecl)]
    static extern int Py_Main(int argc, IntPtr argv);
    [DllImport("shell32.dll",CharSet=CharSet.Unicode)]
    static extern int SetCurrentProcessExplicitAppUserModelID(string id);
    [STAThread]
    static int Main(string[] input) {
        string root=AppDomain.CurrentDomain.BaseDirectory;
        string[] args=new string[5+input.Length];
        args[0]=Path.Combine(root,"pythonw.exe");
        args[1]="-I";
        args[2]="-c";
        args[3]="import runpy,sys,os;sys.argv.pop(0);sys.executable=os.path.join(os.path.dirname(sys.argv[0]),'python.exe');runpy.run_path(sys.argv[0],run_name='__main__')";
        args[4]=Path.Combine(root,"player.py");
        Array.Copy(input,0,args,5,input.Length);
        IntPtr[] ptrs=Array.ConvertAll(args,Marshal.StringToHGlobalUni);
        IntPtr buf=Marshal.AllocHGlobal((args.Length+1)*IntPtr.Size);
        try {
            SetCurrentProcessExplicitAppUserModelID("ChengYing.Player");
            Marshal.Copy(ptrs,0,buf,args.Length);
            Marshal.WriteIntPtr(buf,args.Length*IntPtr.Size,IntPtr.Zero);
            int status=Py_Main(args.Length,buf);
            if(status!=0) MessageBox.Show("播放器启动或运行失败，请检查程序目录。","澄映");
            return status;
        } catch(Exception e) {
            MessageBox.Show(e.Message,"澄映");
            return 1;
        } finally {
            foreach(var p in ptrs) Marshal.FreeHGlobal(p);
            Marshal.FreeHGlobal(buf);
        }
    }
}
