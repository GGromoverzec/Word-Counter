using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;

class CheckExtractor {
    [STAThread]
    static int Main(string[] args) {
        var asm = Assembly.LoadFrom(args[0]);
        Application.EnableVisualStyles();
        using (var form = (Form)Activator.CreateInstance(asm.GetType("Unpack"))) {
            form.Opacity = 0;
            form.ShowInTaskbar = false;
            form.Show();
            Application.DoEvents();
            if (form.Controls.Count < 7) return 10;
            form.Close();
        }
        var extract = asm.GetType("Portable").GetMethod("Extract");
        int progress = 0;
        Func<bool> cancelled = () => progress > 1;
        Action<int> report = i => progress = i;
        try {
            extract.Invoke(null, new object[]{args[1],cancelled,report});
            return 11;
        } catch (TargetInvocationException e) {
            if (!(e.InnerException is OperationCanceledException)) throw;
        }
        if (Directory.EnumerateFileSystemEntries(args[1]).Any()) return 12;
        Func<bool> no = () => false;
        extract.Invoke(null, new object[]{args[1],no,report});
        if (progress != 100) return 13;
        try {
            extract.Invoke(null, new object[]{args[1],no,report});
            return 14;
        } catch (TargetInvocationException e) {
            if (!(e.InnerException is IOException)) throw;
        }
        Console.WriteLine("WinForms loaded, cancellation rolled back, extraction and overwrite protection passed");
        return 0;
    }
}
