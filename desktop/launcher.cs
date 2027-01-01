// Orion.exe (project root): starts the Tauri desktop app from the folder it sits in.
// Build from the project root:
//   csc /target:winexe /win32icon:assets\orion-logo.ico /out:Orion.exe /r:System.Windows.Forms.dll desktop\launcher.cs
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
        string app = Path.Combine(root, @"desktop\src-tauri\target\release\OrionAgentDesktop.exe");
        if (!File.Exists(app))
        {
            MessageBox.Show("The desktop app is not built. Run cargo build --release in " + Path.Combine(root, @"desktop\src-tauri"), "Orion");
            return;
        }
        Process.Start(new ProcessStartInfo(app) { WorkingDirectory = root, UseShellExecute = false });
    }
}
