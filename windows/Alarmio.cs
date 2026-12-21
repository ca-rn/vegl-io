// Alarmio per Windows: apre la centrale in una finestra sua (motore di Edge), resta vicino all'orologio,
// si avvia con Windows e riapre la finestra se viene chiusa per sbaglio, così gli allarmi non si perdono.
// Si compila con il compilatore C# già presente in Windows (vedi windows\build.cmd): nessuna libreria da scaricare.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("Alarmio")]
[assembly: System.Reflection.AssemblyProduct("Alarmio")]
[assembly: System.Reflection.AssemblyDescription("Alarmio - centrale di ricezione allarmi")]
[assembly: System.Reflection.AssemblyCompany("CA-RN.COM")]
[assembly: System.Reflection.AssemblyCopyright("Copyright (c) 2026 CA-RN.COM")]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("1.0.0.0")]

namespace Alarmio
{
    static class Program
    {
        const string AppName = "Alarmio";
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        static readonly string DataDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), AppName);
        static readonly string InstallDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", AppName);
        static readonly string ConfigFile = Path.Combine(DataDir, "alarmio.ini");
        static readonly string ProfileDir = Path.Combine(DataDir, "Edge");

        static NotifyIcon tray;
        static Process edge;
        static string serverUrl = "";
        static bool keepOpen = true;
        static bool quitting;
        static DateTime lastStart = DateTime.MinValue;
        static int quickExits;
        static SynchronizationContext ui;

        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);

        [STAThread]
        static void Main(string[] args)
        {
            bool first;
            using (var mutex = new Mutex(true, "Local\\Alarmio.Desktop", out first))
            {
                if (Array.IndexOf(args, "--uninstall") >= 0)
                {
                    // dalle "App installate" di Windows
                    if (!first)
                    {
                        MessageBox.Show("Chiudi prima Alarmio (icona vicino all'orologio → Esci), poi ripeti la disinstallazione.",
                            AppName, MessageBoxButtons.OK, MessageBoxIcon.Information);
                        return;
                    }
                    Uninstall();
                    return;
                }
                var wake = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\Alarmio.Desktop.Show");
                if (!first) { wake.Set(); return; }      // già aperta: la porta in primo piano

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Directory.CreateDirectory(DataDir);
                LoadConfig();

                if (!IsInstalled() && Array.IndexOf(args, "--portable") < 0 && OfferInstall()) return;

                if (string.IsNullOrEmpty(serverUrl) && !AskServer()) return;

                ui = new WindowsFormsSynchronizationContext();
                SynchronizationContext.SetSynchronizationContext(ui);
                BuildTray();

                // un secondo avvio (icona sul desktop, menu Start) mostra la finestra già aperta
                var t = new Thread(() => { while (true) { wake.WaitOne(); ui.Post(_ => ShowApp(), null); } });
                t.IsBackground = true;
                t.Start();

                bool minimized = Array.IndexOf(args, "--minimized") >= 0;
                StartEdge(minimized ? ProcessWindowStyle.Minimized : ProcessWindowStyle.Normal, "/");
                Application.Run();
                GC.KeepAlive(mutex);
            }
        }

        // ------------------------------------------------------------ impostazioni
        static void LoadConfig()
        {
            if (!File.Exists(ConfigFile))
            {
                // l'indirizzo può arrivare da un file alarmio-url.txt accanto all'exe (comodo per distribuirla già pronta)
                string near = Path.Combine(Path.GetDirectoryName(Application.ExecutablePath), "alarmio-url.txt");
                if (File.Exists(near)) serverUrl = NormalizeUrl(File.ReadAllText(near));
                return;
            }
            foreach (string line in File.ReadAllLines(ConfigFile))
            {
                int i = line.IndexOf('=');
                if (i < 0) continue;
                string k = line.Substring(0, i).Trim(), v = line.Substring(i + 1).Trim();
                if (k == "url") serverUrl = NormalizeUrl(v);
                if (k == "keep_open") keepOpen = v != "0";
            }
        }

        static void SaveConfig()
        {
            File.WriteAllLines(ConfigFile, new[] { "url=" + serverUrl, "keep_open=" + (keepOpen ? "1" : "0") });
        }

        static string NormalizeUrl(string s)
        {
            s = (s ?? "").Trim().TrimEnd('/');
            if (s.Length == 0) return "";
            if (!s.StartsWith("http://", StringComparison.OrdinalIgnoreCase) && !s.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
                s = "https://" + s;
            Uri u;
            return Uri.TryCreate(s, UriKind.Absolute, out u) ? u.GetLeftPart(UriPartial.Authority) : "";
        }

        static bool AskServer()
        {
            string value = serverUrl.Length > 0 ? serverUrl : "https://";
            while (true)
            {
                if (!InputBox("Alarmio", "Indirizzo della centrale (quello che apri nel browser):", ref value)) return false;
                string url = NormalizeUrl(value);
                if (url.Length > 0) { serverUrl = url; SaveConfig(); return true; }
                MessageBox.Show("Indirizzo non valido. Esempio: https://allarmi.miodominio.it", AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        // ------------------------------------------------------------ finestra della centrale (motore di Edge)
        static string FindEdge()
        {
            foreach (var hive in new[] { Registry.CurrentUser, Registry.LocalMachine })
            {
                using (var k = hive.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"))
                {
                    if (k != null)
                    {
                        string p = k.GetValue("") as string;
                        if (!string.IsNullOrEmpty(p) && File.Exists(p)) return p;
                    }
                }
            }
            foreach (var env in new[] { "ProgramFiles(x86)", "ProgramFiles", "LocalAppData" })
            {
                string root = Environment.GetEnvironmentVariable(env);
                if (string.IsNullOrEmpty(root)) continue;
                string p = Path.Combine(root, @"Microsoft\Edge\Application\msedge.exe");
                if (File.Exists(p)) return p;
            }
            return null;
        }

        static void StartEdge(ProcessWindowStyle style, string path)
        {
            string exe = FindEdge();
            if (exe == null)
            {
                MessageBox.Show("Microsoft Edge non è installato: serve per mostrare la centrale.", AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                Quit();
                return;
            }
            var psi = new ProcessStartInfo(exe,
                "--app=\"" + serverUrl + path + "\" --user-data-dir=\"" + ProfileDir + "\" --no-first-run --no-default-browser-check " +
                "--window-size=1440,920 --disable-features=Translate --autoplay-policy=no-user-gesture-required");
            psi.UseShellExecute = false;
            psi.WindowStyle = style;
            try
            {
                var p = Process.Start(psi);
                if (path != "/") return;                  // il sinottico è una finestra in più, non la principale
                edge = p;
                lastStart = DateTime.Now;
                edge.EnableRaisingEvents = true;
                edge.Exited += (s, e) => ui.Post(_ => OnEdgeExit(), null);
            }
            catch (Exception ex)
            {
                MessageBox.Show("Non riesco ad aprire la centrale: " + ex.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        static void OnEdgeExit()
        {
            if (quitting) return;
            // uscita immediata = la finestra è passata a un Edge già aperto con lo stesso profilo: non insistere
            if ((DateTime.Now - lastStart).TotalSeconds < 5) { if (++quickExits >= 3) return; } else quickExits = 0;
            if (!keepOpen) { edge = null; return; }
            tray.ShowBalloonTip(4000, AppName, "La centrale resta attiva qui vicino all'orologio: gli allarmi continuano ad arrivare.", ToolTipIcon.Info);
            var timer = new System.Windows.Forms.Timer();
            timer.Interval = 1500;
            timer.Tick += (s, e) => { timer.Stop(); timer.Dispose(); if (!quitting) StartEdge(ProcessWindowStyle.Minimized, "/"); };
            timer.Start();
        }

        static void ShowApp()
        {
            if (edge != null && !edge.HasExited)
            {
                edge.Refresh();
                IntPtr h = edge.MainWindowHandle;
                if (h != IntPtr.Zero)
                {
                    ShowWindow(h, IsIconic(h) ? 9 : 5);  // SW_RESTORE / SW_SHOW
                    SetForegroundWindow(h);
                    return;
                }
            }
            StartEdge(ProcessWindowStyle.Normal, "/");
        }

        // ------------------------------------------------------------ icona vicino all'orologio
        static void BuildTray()
        {
            tray = new NotifyIcon();
            try { tray.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { tray.Icon = SystemIcons.Shield; }
            tray.Text = "Alarmio - centrale allarmi (c) CA-RN.COM";
            tray.Visible = true;
            tray.DoubleClick += (s, e) => ShowApp();

            var menu = new ContextMenuStrip();
            var open = new ToolStripMenuItem("Apri Alarmio", null, (s, e) => ShowApp());
            open.Font = new Font(open.Font, FontStyle.Bold);
            menu.Items.Add(open);
            menu.Items.Add("Sinottico (schermo intero)", null, (s, e) => StartEdge(ProcessWindowStyle.Maximized, "/sinottico"));
            menu.Items.Add(new ToolStripSeparator());

            var autostart = new ToolStripMenuItem("Avvia con Windows");
            autostart.Checked = IsAutostart();
            autostart.Click += (s, e) => { SetAutostart(!autostart.Checked); autostart.Checked = IsAutostart(); };
            menu.Items.Add(autostart);

            var keep = new ToolStripMenuItem("Riapri la finestra se viene chiusa");
            keep.Checked = keepOpen;
            keep.Click += (s, e) => { keepOpen = !keepOpen; keep.Checked = keepOpen; SaveConfig(); };
            menu.Items.Add(keep);

            menu.Items.Add("Cambia indirizzo della centrale…", null, (s, e) =>
            {
                if (AskServer()) { CloseEdge(); StartEdge(ProcessWindowStyle.Normal, "/"); }
            });
            if (IsInstalled()) menu.Items.Add("Disinstalla Alarmio…", null, (s, e) => Uninstall());
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Esci (gli allarmi non arrivano più qui)", null, (s, e) =>
            {
                if (MessageBox.Show("Chiudendo Alarmio questo PC non riceve più gli allarmi. Uscire?", AppName,
                        MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes) Quit();
            });
            tray.ContextMenuStrip = menu;
        }

        static void CloseEdge()
        {
            var p = edge;
            edge = null;
            if (p == null) return;
            try
            {
                if (!p.HasExited)
                {
                    p.CloseMainWindow();
                    if (!p.WaitForExit(4000)) p.Kill();
                }
            }
            catch { }
        }

        static void Quit()
        {
            quitting = true;
            CloseEdge();
            if (tray != null) tray.Visible = false;
            Application.Exit();
        }

        // ------------------------------------------------------------ avvio con Windows
        static bool IsAutostart()
        {
            using (var k = Registry.CurrentUser.OpenSubKey(RunKey)) return k != null && k.GetValue(AppName) != null;
        }

        static void SetAutostart(bool on)
        {
            using (var k = Registry.CurrentUser.CreateSubKey(RunKey))
            {
                if (on) k.SetValue(AppName, "\"" + Application.ExecutablePath + "\" --minimized");
                else k.DeleteValue(AppName, false);
            }
        }

        // ------------------------------------------------------------ installazione per l'utente (senza permessi di amministratore)
        static bool IsInstalled()
        {
            return string.Equals(Path.GetDirectoryName(Application.ExecutablePath).TrimEnd('\\'), InstallDir.TrimEnd('\\'),
                StringComparison.OrdinalIgnoreCase);
        }

        // true = installata e riavviata dalla nuova posizione: questo processo deve chiudersi
        static bool OfferInstall()
        {
            var r = MessageBox.Show(
                "Installare Alarmio su questo computer?\n\n" +
                "• icona nel menu Start e sul desktop\n• avvio automatico con Windows\n• nessun permesso di amministratore\n\n" +
                "Scegli No per usarla solo questa volta.", AppName, MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (r != DialogResult.Yes) return false;
            try
            {
                Directory.CreateDirectory(InstallDir);
                string target = Path.Combine(InstallDir, "Alarmio.exe");
                File.Copy(Application.ExecutablePath, target, true);
                string near = Path.Combine(Path.GetDirectoryName(Application.ExecutablePath), "alarmio-url.txt");
                if (File.Exists(near) && !File.Exists(ConfigFile)) File.Copy(near, Path.Combine(InstallDir, "alarmio-url.txt"), true);

                MakeShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Alarmio.lnk"), target);
                MakeShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Alarmio.lnk"), target);
                using (var k = Registry.CurrentUser.CreateSubKey(RunKey)) k.SetValue(AppName, "\"" + target + "\" --minimized");
                WriteUninstallEntry(target);

                Process.Start(target);
                return true;
            }
            catch (Exception ex)
            {
                MessageBox.Show("Installazione non riuscita: " + ex.Message + "\nAlarmio si apre lo stesso.", AppName,
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return false;
            }
        }

        static void MakeShortcut(string lnk, string target)
        {
            Type t = Type.GetTypeFromProgID("WScript.Shell");
            dynamic shell = Activator.CreateInstance(t);
            dynamic sc = shell.CreateShortcut(lnk);
            sc.TargetPath = target;
            sc.WorkingDirectory = Path.GetDirectoryName(target);
            sc.Description = "Alarmio - centrale di ricezione allarmi";
            sc.IconLocation = target + ",0";
            sc.Save();
        }

        const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Alarmio";

        static void WriteUninstallEntry(string target)
        {
            using (var k = Registry.CurrentUser.CreateSubKey(UninstallKey))
            {
                k.SetValue("DisplayName", "Alarmio");
                k.SetValue("DisplayVersion", "1.0.0");
                k.SetValue("Publisher", "CA-RN.COM");
                k.SetValue("DisplayIcon", target + ",0");
                k.SetValue("InstallLocation", InstallDir);
                k.SetValue("UninstallString", "\"" + target + "\" --uninstall");
                k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
        }

        static void Uninstall()
        {
            if (MessageBox.Show("Disinstallare Alarmio da questo computer?", AppName, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                return;
            quitting = true;
            CloseEdge();
            SetAutostart(false);
            try { File.Delete(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Alarmio.lnk")); } catch { }
            try { File.Delete(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Alarmio.lnk")); } catch { }
            try { Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false); } catch { }
            // l'exe in uso si cancella dopo la chiusura, con un comando che aspetta qualche secondo
            var psi = new ProcessStartInfo("cmd.exe", "/c ping 127.0.0.1 -n 4 >nul & rmdir /s /q \"" + InstallDir + "\" & rmdir /s /q \"" + DataDir + "\"");
            psi.WindowStyle = ProcessWindowStyle.Hidden;
            psi.CreateNoWindow = true;
            Process.Start(psi);
            if (tray != null) tray.Visible = false;
            Application.Exit();
        }

        // ------------------------------------------------------------ piccola finestra per scrivere l'indirizzo
        static bool InputBox(string title, string prompt, ref string value)
        {
            using (var f = new Form())
            {
                f.Text = title;
                f.FormBorderStyle = FormBorderStyle.FixedDialog;
                f.StartPosition = FormStartPosition.CenterScreen;
                f.MinimizeBox = f.MaximizeBox = false;
                f.ClientSize = new Size(460, 130);
                f.Font = new Font("Segoe UI", 10f);
                try { f.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
                var lbl = new Label { Text = prompt, Left = 14, Top = 14, Width = 430 };
                var box = new TextBox { Text = value, Left = 14, Top = 42, Width = 430 };
                var ok = new Button { Text = "OK", Left = 268, Top = 84, Width = 84, DialogResult = DialogResult.OK };
                var cancel = new Button { Text = "Annulla", Left = 360, Top = 84, Width = 84, DialogResult = DialogResult.Cancel };
                f.Controls.AddRange(new Control[] { lbl, box, ok, cancel });
                f.AcceptButton = ok;
                f.CancelButton = cancel;
                f.Shown += (s, e) => { box.Focus(); box.SelectionStart = box.Text.Length; };
                if (f.ShowDialog() != DialogResult.OK) return false;
                value = box.Text;
                return true;
            }
        }
    }
}
