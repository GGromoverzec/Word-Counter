using System;
using System.IO;
using System.IO.Compression;
using System.Drawing;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Windows.Forms;

public static class Portable {
    public const string Folder = "WordCounter";
    public static string Target(string parent) {
        return Path.Combine(Path.GetFullPath(parent), Folder);
    }

    public static void Extract(string parent, Func<bool> cancelled, Action<int> progress) {
        var target = Target(parent);
        if (!Directory.Exists(parent)) throw new DirectoryNotFoundException(parent);
        if (Directory.Exists(target) || File.Exists(target))
            throw new IOException("WordCounter already exists. Choose another folder.");
        string stage = Path.Combine(parent, ".WordCounter-" + Guid.NewGuid().ToString("N"));
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("portable.zip")) {
            using (var sha = SHA256.Create()) {
                string digest = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
                if (digest != Payload.Digest) throw new InvalidDataException("ZIP checksum mismatch.");
            }
            stream.Position = 0;
            using (var zip = new ZipArchive(stream, ZipArchiveMode.Read)) {
                long total = 0, written = 0;
                foreach (var entry in zip.Entries) total = checked(total + entry.Length);
                var drive = new DriveInfo(Path.GetPathRoot(target));
                if (drive.AvailableFreeSpace < total + 16777216)
                    throw new IOException("Insufficient disk space.");
                if (cancelled()) throw new OperationCanceledException();
                Directory.CreateDirectory(stage);
                try {
                    var prefix = Path.GetFullPath(stage) + Path.DirectorySeparatorChar;
                    var buffer = new byte[131072];
                    int previous = -1;
                    foreach (var entry in zip.Entries) {
                        if (!entry.FullName.StartsWith(Folder + "/", StringComparison.Ordinal))
                            throw new InvalidDataException("Unexpected ZIP layout.");
                        string name = entry.FullName.Substring(Folder.Length + 1);
                        string file = Path.GetFullPath(Path.Combine(stage, name));
                        if (name.Contains(":") || !file.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException("Invalid path.");
                        Directory.CreateDirectory(Path.GetDirectoryName(file));
                        using (var source = entry.Open())
                        using (var output = new FileStream(file, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                            int n;
                            while ((n = source.Read(buffer, 0, buffer.Length)) > 0) {
                                if (cancelled()) throw new OperationCanceledException();
                                output.Write(buffer, 0, n);
                                written += n;
                                int percent = (int)(written * 100 / total);
                                if (percent != previous) { progress(percent); previous = percent; }
                            }
                            if (output.Length != entry.Length) throw new InvalidDataException("Incomplete file.");
                        }
                    }
                    if (written != total || !File.Exists(Path.Combine(stage, "WordCounter.exe")))
                        throw new InvalidDataException("Incomplete payload.");
                    if (cancelled()) throw new OperationCanceledException();
                    Directory.Move(stage, target);
                } finally {
                    if (Directory.Exists(stage)) Directory.Delete(stage, true);
                }
            }
        }
    }
}

public class Unpack : Form {
    TextBox folder = new TextBox();
    Label status = new Label();
    Button browse = new Button(), go = new Button(), cancel = new Button();
    ProgressBar bar = new ProgressBar();
    volatile bool stop;
    bool busy;
    static string T(string uk, string ru, string en) {
        switch (System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName) {
            case "uk": return uk;
            case "ru": return ru;
            default: return en;
        }
    }
    public Unpack() {
        Text = "WordCounter 1.6 RC7 Signal  ·  Portable Google";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Segoe UI", 10);
        ClientSize = new Size(580, 246);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        StartPosition = FormStartPosition.CenterScreen;
        MaximizeBox = false;
        var heading = new Label { Text="WordCounter   /   Google   ·   Windows x64",
            Font = new Font("Segoe UI", 13, FontStyle.Bold), AutoSize=true, Left=20, Top=17 };
        folder.SetBounds(22, 62, 408, 30);
        folder.Text = Application.StartupPath;
        browse.SetBounds(440, 60, 118, 31);
        browse.Text = T("Огляд…", "Обзор…", "Browse…");
        browse.Click += delegate {
            using (var dialog = new FolderBrowserDialog()) {
                dialog.SelectedPath = folder.Text;
                dialog.Description = T("Папка для розпакування","Куда распаковать","Select destination");
                if (dialog.ShowDialog(this) == DialogResult.OK) folder.Text = dialog.SelectedPath;
            }
        };
        status.SetBounds(22, 101, 536, 46);
        status.AutoEllipsis = true;
        folder.TextChanged += delegate { Preview(); };
        Preview();
        bar.SetBounds(22, 151, 536, 14);
        go.SetBounds(276, 188, 155, 36);
        go.Text = T("Розпакувати", "Распаковать", "Extract");
        go.Click += Run;
        cancel.SetBounds(440, 188, 118, 36);
        cancel.Text = T("Скасувати", "Отмена", "Cancel");
        cancel.Click += delegate { if (busy) stop=true; else Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) {
            if (busy) { stop=true; e.Cancel=true; }
        };
        Controls.AddRange(new Control[]{ heading, folder, browse, status, bar, go, cancel });
        AcceptButton = go;
        CancelButton = cancel;
    }
    void Preview() {
        status.Text = T("Нова папка", "Новая папка", "New folder") + "  ·  " + Payload.Size + " MB\n"
                      + folder.Text + @"\WordCounter";
    }
    async void Run(object sender, EventArgs e) {
        if (busy) return;
        string parent = folder.Text.Trim();
        busy = true; stop = false; go.Enabled = browse.Enabled = folder.Enabled = false;
        bar.Value = 0;
        try {
            await Task.Run(() => Portable.Extract(parent, () => stop,
                n => BeginInvoke(new Action(() => bar.Value = n))));
            MessageBox.Show(this, T("Готово. Запустіть ", "Готово. Запустите ", "Ready. Run ") +
                Path.Combine(Portable.Target(parent), "WordCounter.exe"), Text);
            busy = false;
            Close();
        } catch (OperationCanceledException) {
            status.Text = T("Скасовано", "Отменено", "Cancelled");
            bar.Value = 0;
        } catch (Exception ex) {
            MessageBox.Show(this, ex.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
        } finally {
            busy = false;
            go.Enabled = browse.Enabled = folder.Enabled = true;
        }
    }
    [STAThread]
    public static void Main() {
        Application.EnableVisualStyles();
        Application.Run(new Unpack());
    }
}
