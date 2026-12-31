// Orion.exe: starts the desktop app (Electron) from the folder it sits in.
//   csc /target:winexe /win32icon:assets\orion-logo.ico /out:Orion.exe /r:System.Windows.Forms.dll tools\native\launcher.cs
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Orion")]
[assembly: AssemblyProduct("Orion")]

static class Launcher
{
    static void Main()
    {
        string root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string electron = Path.Combine(root, @"node_modules\electron\dist\electron.exe");
        if (!File.Exists(electron))
        {
            MessageBox.Show("Electron is not installed. Run npm install in " + root, "Orion");
            return;
        }
        Process.Start(new ProcessStartInfo(electron, "\"" + Path.Combine(root, @"electron\main.js") + "\"")
        {
            WorkingDirectory = root,
            UseShellExecute = false
        });
    }
}
