using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32;

internal static class ManagedProbe
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr GetModuleHandle(string name);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern uint GetModuleFileName(IntPtr module, StringBuilder path, int count);

    private static string ModulePath(string name)
    {
        IntPtr module = GetModuleHandle(name);
        var path = new StringBuilder(1024);
        return module != IntPtr.Zero && GetModuleFileName(module, path, path.Capacity) != 0
            ? path.ToString() : "not-loaded";
    }

    private static int Main(string[] args)
    {
        if (args.Length != 1)
            return 64;
        using (var output = new StreamWriter(new FileStream(args[0], FileMode.CreateNew), new UTF8Encoding(false)))
        {
            output.WriteLine("managed-main");
            output.WriteLine("bits=" + 8 * IntPtr.Size);
            output.WriteLine("runtimeVersion=" + Environment.Version);
            output.WriteLine("mscorlib=" + typeof(object).Assembly.FullName);
            string framework = ModulePath("clr.dll");
            output.WriteLine("clr=" + framework);
            output.WriteLine("coreclr=" + ModulePath("coreclr.dll"));
            if (framework != "not-loaded")
            {
                object release = Registry.GetValue(
                    @"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full", "Release", null);
                output.WriteLine("frameworkRelease=" + release);
            }
        }
        return 37;
    }
}
