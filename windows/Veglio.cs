// Vegl-IO per Windows: la centrale in una finestra sua (motore WebView2 di Windows, niente barre del browser),
// resta vicino all'orologio, si avvia con Windows e chiudendo la finestra continua a ricevere gli allarmi.
// Si compila con il compilatore C# già presente in Windows: vedi windows\build.cmd.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyTitle("Vegl-IO")]
[assembly: System.Reflection.AssemblyProduct("Vegl-IO")]
[assembly: System.Reflection.AssemblyDescription("Vegl-IO - centrale di ricezione allarmi")]
[assembly: System.Reflection.AssemblyCompany("CA-RN.COM")]
[assembly: System.Reflection.AssemblyCopyright("Copyright (c) 2026 CA-RN.COM")]
[assembly: System.Reflection.AssemblyVersion("1.1.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("1.1.0.0")]

namespace Veglio
{
    static class Program
    {
        public const string AppName = "Veglio";        // nome interno: cartelle, registro, collegamenti (non cambiarlo)
        public const string DisplayName = "Vegl-IO";
        public const string Version = "1.1.0";
        const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        public static readonly string DataDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), AppName);
        static readonly string InstallDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", AppName);
        static readonly string ConfigFile = Path.Combine(DataDir, "veglio.ini");
        static readonly string[] Payload = { "Veglio.exe", "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll" };
        public static readonly Color Night = Color.FromArgb(14, 21, 28);

        public static string ServerUrl = "";
        public static bool HideOnClose = true;
        public static string Bounds = "";
        public static NotifyIcon Tray;
        public static MainForm MainWindow;
        static CoreWebView2Environment env;
        static bool quitting;

        [STAThread]
        static void Main(string[] args)
        {
            bool first;
            using (var mutex = new Mutex(true, "Local\\Veglio.Desktop", out first))
            {
                if (Array.IndexOf(args, "--uninstall") >= 0)
                {
                    if (!first)
                    {
                        MessageBox.Show("Chiudi prima Vegl-IO (icona vicino all'orologio → Esci), poi ripeti la disinstallazione.",
                            DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Information);
                        return;
                    }
                    Uninstall();
                    return;
                }
                var wake = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\Veglio.Desktop.Show");
                if (!first) { wake.Set(); return; }      // già aperta: la porta in primo piano

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Directory.CreateDirectory(DataDir);
                LoadConfig();

                if (!IsInstalled() && Array.IndexOf(args, "--portable") < 0 && OfferInstall()) return;
                if (string.IsNullOrEmpty(ServerUrl) && !AskServer()) return;

                BuildTray();
                MainWindow = new MainForm();
                var ui = SynchronizationContext.Current ?? new WindowsFormsSynchronizationContext();
                var t = new Thread(() => { while (true) { wake.WaitOne(); ui.Post(_ => ShowMain(), null); } });
                t.IsBackground = true;
                t.Start();

                bool minimized = Array.IndexOf(args, "--minimized") >= 0;
                if (minimized) { MainWindow.WindowState = FormWindowState.Minimized; MainWindow.ShowInTaskbar = true; }
                MainWindow.Show();
                Application.Run();
                GC.KeepAlive(mutex);
            }
        }

        // ------------------------------------------------------------ motore WebView2 condiviso tra le finestre
        public static async Task<CoreWebView2Environment> Engine()
        {
            if (env != null) return env;
            var opt = new CoreWebView2EnvironmentOptions("--autoplay-policy=no-user-gesture-required --disable-features=Translate");
            opt.Language = "it-IT";
            env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(DataDir, "WebView2"), opt);
            return env;
        }

        public static string RuntimeVersion()
        {
            try { return CoreWebView2Environment.GetAvailableBrowserVersionString(); } catch { return null; }
        }

        public static void MissingRuntime()
        {
            if (MessageBox.Show("Per mostrare la centrale serve Microsoft Edge WebView2, già presente in Windows 10 e 11 aggiornati.\n\n" +
                    "Vuoi aprire la pagina di Microsoft per installarlo?", DisplayName, MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes)
                OpenExternal("https://go.microsoft.com/fwlink/p/?LinkId=2124703");
            Quit();
        }

        public static void OpenExternal(string url)
        {
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); } catch { }
        }

        // ------------------------------------------------------------ impostazioni
        static void LoadConfig()
        {
            if (!File.Exists(ConfigFile))
            {
                // l'indirizzo può arrivare da un file veglio-url.txt accanto all'exe (comodo per distribuirla già pronta)
                string near = Path.Combine(Path.GetDirectoryName(Application.ExecutablePath), "veglio-url.txt");
                if (File.Exists(near)) ServerUrl = NormalizeUrl(File.ReadAllText(near));
                return;
            }
            foreach (string line in File.ReadAllLines(ConfigFile))
            {
                int i = line.IndexOf('=');
                if (i < 0) continue;
                string k = line.Substring(0, i).Trim(), v = line.Substring(i + 1).Trim();
                if (k == "url") ServerUrl = NormalizeUrl(v);
                if (k == "hide_on_close" || k == "keep_open") HideOnClose = v != "0";
                if (k == "bounds") Bounds = v;
            }
        }

        public static void SaveConfig()
        {
            try
            {
                File.WriteAllLines(ConfigFile, new[] { "url=" + ServerUrl, "hide_on_close=" + (HideOnClose ? "1" : "0"), "bounds=" + Bounds });
            }
            catch { }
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

        public static bool AskServer()
        {
            string value = ServerUrl.Length > 0 ? ServerUrl : "https://";
            while (true)
            {
                if (!InputBox("Vegl-IO", "Indirizzo della centrale (quello che apri nel browser):", ref value)) return false;
                string url = NormalizeUrl(value);
                if (url.Length > 0) { ServerUrl = url; SaveConfig(); return true; }
                MessageBox.Show("Indirizzo non valido. Esempio: https://allarmi.miodominio.it", DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        public static bool SameServer(string url)
        {
            Uri u;
            return Uri.TryCreate(url, UriKind.Absolute, out u) && string.Equals(u.GetLeftPart(UriPartial.Authority), ServerUrl, StringComparison.OrdinalIgnoreCase);
        }

        // ------------------------------------------------------------ finestre
        public static void ShowMain()
        {
            if (MainWindow == null || MainWindow.IsDisposed) MainWindow = new MainForm();
            MainWindow.ShowInTaskbar = true;
            MainWindow.Show();
            if (MainWindow.WindowState == FormWindowState.Minimized) MainWindow.WindowState = FormWindowState.Normal;
            MainWindow.Activate();
        }

        public static void ShowSynoptic()
        {
            var f = new SynopticForm();
            f.Show();
        }

        // ------------------------------------------------------------ icona vicino all'orologio
        static void BuildTray()
        {
            Tray = new NotifyIcon();
            try { Tray.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { Tray.Icon = SystemIcons.Shield; }
            Tray.Text = "Vegl-IO - centrale allarmi";
            Tray.Visible = true;
            Tray.MouseClick += (s, e) => { if (e.Button == MouseButtons.Left) ShowMain(); };

            var menu = new ContextMenuStrip();
            var open = new ToolStripMenuItem("Apri Vegl-IO", null, (s, e) => ShowMain());
            open.Font = new Font(open.Font, FontStyle.Bold);
            menu.Items.Add(open);
            menu.Items.Add("Sinottico a schermo intero", null, (s, e) => ShowSynoptic());
            menu.Items.Add(new ToolStripSeparator());

            var autostart = new ToolStripMenuItem("Avvia con Windows");
            autostart.Checked = IsAutostart();
            autostart.Click += (s, e) => { SetAutostart(!autostart.Checked); autostart.Checked = IsAutostart(); };
            menu.Items.Add(autostart);

            var keep = new ToolStripMenuItem("Chiudendo la finestra resta attiva qui");
            keep.Checked = HideOnClose;
            keep.Click += (s, e) => { HideOnClose = !HideOnClose; keep.Checked = HideOnClose; SaveConfig(); };
            menu.Items.Add(keep);

            menu.Items.Add("Cambia indirizzo della centrale…", null, (s, e) =>
            {
                if (AskServer() && MainWindow != null && !MainWindow.IsDisposed) { MainWindow.GoHome(); ShowMain(); }
            });
            if (IsInstalled()) menu.Items.Add("Disinstalla Vegl-IO…", null, (s, e) => Uninstall());
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Esci (gli allarmi non arrivano più qui)", null, (s, e) =>
            {
                if (MessageBox.Show("Chiudendo Vegl-IO questo PC non riceve più gli allarmi. Uscire?", DisplayName,
                        MessageBoxButtons.YesNo, MessageBoxIcon.Warning) == DialogResult.Yes) Quit();
            });
            Tray.ContextMenuStrip = menu;
        }

        public static bool Quitting { get { return quitting; } }

        public static void Quit()
        {
            quitting = true;
            if (MainWindow != null && !MainWindow.IsDisposed) { MainWindow.SaveBounds(); MainWindow.Close(); }
            if (Tray != null) Tray.Visible = false;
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
                "Installare Vegl-IO su questo computer?\n\n" +
                "• icona nel menu Start e sul desktop\n• avvio automatico con Windows\n• nessun permesso di amministratore\n\n" +
                "Scegli No per usarla solo questa volta.", DisplayName, MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (r != DialogResult.Yes) return false;
            try
            {
                Directory.CreateDirectory(InstallDir);
                string here = Path.GetDirectoryName(Application.ExecutablePath);
                foreach (string f in Payload)
                    File.Copy(Path.Combine(here, f), Path.Combine(InstallDir, f), true);
                string target = Path.Combine(InstallDir, "Veglio.exe");
                string near = Path.Combine(here, "veglio-url.txt");
                if (File.Exists(near) && !File.Exists(ConfigFile)) File.Copy(near, Path.Combine(InstallDir, "veglio-url.txt"), true);

                MakeShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Veglio.lnk"), target);
                MakeShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Veglio.lnk"), target);
                using (var k = Registry.CurrentUser.CreateSubKey(RunKey)) k.SetValue(AppName, "\"" + target + "\" --minimized");
                WriteUninstallEntry(target);

                Process.Start(target);
                return true;
            }
            catch (Exception ex)
            {
                MessageBox.Show("Installazione non riuscita: " + ex.Message + "\nVegl-IO si apre lo stesso.", DisplayName,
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
            sc.Description = "Vegl-IO - centrale di ricezione allarmi";
            sc.IconLocation = target + ",0";
            sc.Save();
        }

        const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Veglio";

        static void WriteUninstallEntry(string target)
        {
            using (var k = Registry.CurrentUser.CreateSubKey(UninstallKey))
            {
                k.SetValue("DisplayName", "Vegl-IO");
                k.SetValue("DisplayVersion", Version);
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
            if (MessageBox.Show("Disinstallare Vegl-IO da questo computer?", DisplayName, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                return;
            quitting = true;
            if (MainWindow != null && !MainWindow.IsDisposed) MainWindow.Close();
            SetAutostart(false);
            try { File.Delete(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Veglio.lnk")); } catch { }
            try { File.Delete(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Veglio.lnk")); } catch { }
            try { Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false); } catch { }
            // i file in uso si cancellano dopo la chiusura, con un comando che aspetta qualche secondo
            var psi = new ProcessStartInfo("cmd.exe", "/c ping 127.0.0.1 -n 5 >nul & rmdir /s /q \"" + InstallDir + "\" & rmdir /s /q \"" + DataDir + "\"");
            psi.WindowStyle = ProcessWindowStyle.Hidden;
            psi.CreateNoWindow = true;
            Process.Start(psi);
            if (Tray != null) Tray.Visible = false;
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

    // ================================================================ finestra con la pagina della centrale
    class PageForm : Form
    {
        protected readonly WebView2 web = new WebView2();
        protected readonly string startPath;
        readonly System.Windows.Forms.Timer retry = new System.Windows.Forms.Timer();

        [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);

        public PageForm(string path)
        {
            startPath = path;
            Text = Program.DisplayName;
            BackColor = Program.Night;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
            web.Dock = DockStyle.Fill;
            web.DefaultBackgroundColor = Program.Night;
            Controls.Add(web);
            retry.Interval = 10000;
            retry.Tick += (s, e) => { retry.Stop(); GoHome(); };
            Load += async (s, e) => await Start();
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            int dark = 1;   // barra del titolo scura come la pagina (Windows 10 20H1 e successivi)
            try { DwmSetWindowAttribute(Handle, 20, ref dark, 4); } catch { }
        }

        async Task Start()
        {
            if (Program.RuntimeVersion() == null) { Program.MissingRuntime(); return; }
            try
            {
                await web.EnsureCoreWebView2Async(await Program.Engine());
            }
            catch (Exception ex)
            {
                MessageBox.Show("Non riesco ad avviare la finestra della centrale: " + ex.Message, Program.DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            var core = web.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = true;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.PermissionRequested += (s, e) =>
            {
                if (e.PermissionKind == CoreWebView2PermissionKind.Notifications && Program.SameServer(e.Uri))
                    e.State = CoreWebView2PermissionState.Allow;
            };
            core.NewWindowRequested += (s, e) =>
            {
                e.Handled = true;
                Uri u;
                if (Program.SameServer(e.Uri) && Uri.TryCreate(e.Uri, UriKind.Absolute, out u) && u.AbsolutePath.StartsWith("/sinottico"))
                    Program.ShowSynoptic();
                else Program.OpenExternal(e.Uri);
            };
            core.NavigationStarting += (s, e) =>
            {
                // tutto ciò che non è la centrale (mappe, telefono, siti) si apre fuori, nel programma giusto
                if (!e.Uri.StartsWith("data:") && !e.Uri.StartsWith("about:") && !Program.SameServer(e.Uri))
                {
                    e.Cancel = true;
                    Program.OpenExternal(e.Uri);
                }
            };
            core.NavigationCompleted += (s, e) =>
            {
                if (e.IsSuccess || e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
                web.NavigateToString(OfflinePage(e.WebErrorStatus.ToString()));
                retry.Start();
            };
            core.DocumentTitleChanged += (s, e) => OnTitle(core.DocumentTitle);
            Ready(core);
            GoHome();
        }

        protected virtual void Ready(CoreWebView2 core) { }
        protected virtual void OnTitle(string title) { }

        public void GoHome()
        {
            if (web.CoreWebView2 != null) web.CoreWebView2.Navigate(Program.ServerUrl + startPath);
        }

        static string OfflinePage(string why)
        {
            return "<!doctype html><html lang=it><meta charset=utf-8><body style=\"margin:0;height:100vh;display:grid;place-items:center;" +
                "background:#0e151c;color:#d1dae2;font:15px 'Segoe UI',sans-serif\"><div style=\"text-align:center;max-width:460px\">" +
                "<div style=\"font:600 26px Bahnschrift,'Segoe UI';color:#edf2f6;margin-bottom:8px\">Centrale non raggiungibile</div>" +
                "<p>Controlla la connessione a Internet. Vegl-IO riprova da solo ogni 10 secondi.</p>" +
                "<p style=\"color:#8796a5;font-size:13px\">" + Program.ServerUrl + " · " + why + "</p></div></body></html>";
        }
    }

    // ---------------------------------------------------------------- finestra principale
    class MainForm : PageForm
    {
        int lastAlarms = -1;
        bool toldHidden;

        [StructLayout(LayoutKind.Sequential)]
        struct FLASHWINFO { public uint cbSize; public IntPtr hwnd; public uint dwFlags; public uint uCount; public uint dwTimeout; }
        [DllImport("user32.dll")] static extern bool FlashWindowEx(ref FLASHWINFO pwfi);

        public MainForm() : base("/")
        {
            MinimumSize = new Size(380, 520);
            StartPosition = FormStartPosition.Manual;
            var area = Screen.PrimaryScreen.WorkingArea;
            Size = new Size(Math.Min(1440, area.Width - 40), Math.Min(920, area.Height - 40));
            Location = new Point(area.Left + (area.Width - Width) / 2, area.Top + (area.Height - Height) / 2);
            LoadBounds();
            KeyPreview = true;
        }

        void LoadBounds()
        {
            var p = (Program.Bounds ?? "").Split(',');
            int x, y, w, h;
            if (p.Length < 4 || !int.TryParse(p[0], out x) || !int.TryParse(p[1], out y) || !int.TryParse(p[2], out w) || !int.TryParse(p[3], out h)) return;
            var r = new Rectangle(x, y, w, h);
            foreach (var s in Screen.AllScreens)
                if (s.WorkingArea.IntersectsWith(r)) { Bounds = r; if (p.Length > 4 && p[4] == "max") WindowState = FormWindowState.Maximized; return; }
        }

        public void SaveBounds()
        {
            var r = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
            if (r.Width < 200) return;
            Program.Bounds = r.X + "," + r.Y + "," + r.Width + "," + r.Height + (WindowState == FormWindowState.Maximized ? ",max" : "");
            Program.SaveConfig();
        }

        protected override void Ready(CoreWebView2 core)
        {
            core.ContainsFullScreenElementChanged += (s, e) => SetFullScreen(core.ContainsFullScreenElement);
        }

        bool full; FormWindowState before;
        void SetFullScreen(bool on)
        {
            if (on == full) return;
            full = on;
            if (on) { before = WindowState; FormBorderStyle = FormBorderStyle.None; WindowState = FormWindowState.Normal; WindowState = FormWindowState.Maximized; }
            else { FormBorderStyle = FormBorderStyle.Sizable; WindowState = before; }
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            if (e.KeyCode == Keys.F11) { SetFullScreen(!full); e.Handled = true; }
            base.OnKeyDown(e);
        }

        // il titolo della pagina è "(3) Vegl-IO" quando ci sono 3 allarmi aperti
        protected override void OnTitle(string title)
        {
            var m = Regex.Match(title ?? "", @"^\((\d+)\)");
            int n = m.Success ? int.Parse(m.Groups[1].Value) : 0;
            Text = n > 0 ? "(" + n + ") " + Program.DisplayName + " - allarmi aperti" : Program.DisplayName;
            string tip = n > 0 ? "Vegl-IO - " + n + (n == 1 ? " allarme aperto" : " allarmi aperti") : "Vegl-IO - nessun allarme aperto";
            Program.Tray.Text = tip.Length > 63 ? tip.Substring(0, 63) : tip;
            if (lastAlarms >= 0 && n > lastAlarms)
            {
                if (!Visible || WindowState == FormWindowState.Minimized)
                {
                    // allarme nuovo con la finestra nascosta: la riporta davanti
                    Program.ShowMain();
                }
                else if (!ContainsFocus)
                {
                    var f = new FLASHWINFO { hwnd = Handle, dwFlags = 3 | 12, uCount = 0, dwTimeout = 0 };   // lampeggia finché non la guardi
                    f.cbSize = (uint)Marshal.SizeOf(f);
                    FlashWindowEx(ref f);
                }
            }
            lastAlarms = n;
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            SaveBounds();
            if (!Program.Quitting && Program.HideOnClose && e.CloseReason == CloseReason.UserClosing)
            {
                // la X nasconde soltanto: la centrale resta collegata e riapre la finestra al prossimo allarme
                e.Cancel = true;
                Hide();
                if (!toldHidden)
                {
                    toldHidden = true;
                    Program.Tray.ShowBalloonTip(4000, Program.DisplayName,
                        "Vegl-IO resta attiva qui vicino all'orologio: al prossimo allarme la finestra si riapre da sola.", ToolTipIcon.Info);
                }
                return;
            }
            base.OnFormClosing(e);
        }
    }

    // ---------------------------------------------------------------- sinottico a schermo intero
    class SynopticForm : PageForm
    {
        public SynopticForm() : base("/sinottico")
        {
            Text = "Sinottico - Vegl-IO";
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            var scr = Program.MainWindow != null && !Program.MainWindow.IsDisposed ? Screen.FromControl(Program.MainWindow) : Screen.PrimaryScreen;
            Bounds = scr.Bounds;
            KeyPreview = true;
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            if (e.KeyCode == Keys.Escape) { Close(); e.Handled = true; }
            base.OnKeyDown(e);
        }

        protected override void Ready(CoreWebView2 core)
        {
            // ESC chiude anche quando il tasto arriva alla pagina
            web.KeyDown += (s, e) => { if (e.KeyCode == Keys.Escape) Close(); };
        }
    }
}
