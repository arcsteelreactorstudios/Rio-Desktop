// RioFlow Companion: RioFlow on another Windows computer, in a window of its own. The page comes from the PC that runs RioFlow, which made its own
// certificate. The first time, the user compares its safety code with the one RioFlow shows; from then on only that certificate is accepted.
// With the switch at the bottom the user lets RioFlow work on this computer too. It is off at every start; helper.py does the work, and ends with Stop.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Security;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: System.Reflection.AssemblyTitle("RioFlow Companion")]
[assembly: System.Reflection.AssemblyCompany("Arcsteel Reactor Studios")]
[assembly: System.Reflection.AssemblyVersion("1.5.1.0")]

class Companion : Form
{
    const int Port = 47615;
    static readonly string Home = Environment.GetEnvironmentVariable("RIO_COMPANION_HOME")
        ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Rio Companion");
    static readonly string Saved = Path.Combine(Home, "pc.txt");          // the address, then the SHA-256 of its certificate

    readonly Panel start = new Panel { Dock = DockStyle.Fill };
    readonly TextBox address = new TextBox { Width = 380, BorderStyle = BorderStyle.FixedSingle, AccessibleName = "Address" };
    readonly Label about = Words(""), code = Words("");
    readonly Button go = Press("Connect"), yes = Press("Yes, it's the same"), no = Press("No");
    readonly Panel bar = new Panel { Dock = DockStyle.Bottom, Height = 42, Visible = false, BackColor = Color.FromArgb(11, 13, 15) };
    readonly CheckBox allow = new CheckBox { Text = "Let RioFlow work on this computer", AutoSize = true, AutoCheck = false, Location = new Point(12, 11) };
    readonly Label doing = new Label { AutoSize = true, Location = new Point(300, 11), AccessibleName = "What RioFlow does here" };
    readonly Button stop = Press("Stop");
    readonly LinkLabel version = new LinkLabel { AutoSize = true, LinkBehavior = LinkBehavior.HoverUnderline, LinkColor = Color.FromArgb(182, 190, 195), AccessibleName = "Version" };
    readonly Button update = Press("Update");
    readonly Badge badge = new Badge();
    readonly HashSet<string> busy = new HashSet<string>();
    readonly Timer quiet = new Timer { Interval = 20000 };
    Process helper;
    bool sky;
    WebView2 web;
    Uri pc;
    string pin = "", offered = "";

    static Label Words(string text) { return new Label { Text = text, AutoSize = true, MaximumSize = new Size(380, 0), Margin = new Padding(3, 8, 3, 8) }; }
    static Button Press(string text) { return new Button { Text = text, AutoSize = true, FlatStyle = FlatStyle.Flat, Padding = new Padding(8, 3, 8, 3), Margin = new Padding(3, 8, 6, 3) }; }

    Companion()
    {
        Text = "RioFlow Companion";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(1180, 780);
        MinimumSize = new Size(420, 480);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(20, 23, 26);
        ForeColor = Color.FromArgb(238, 241, 242);
        Font = new Font("Segoe UI", 10);
        address.BackColor = Color.FromArgb(38, 43, 48);
        address.ForeColor = ForeColor;
        code.Font = new Font("Consolas", 16);
        code.AccessibleName = "Safety code";
        FlowLayoutPanel box = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, WrapContents = false };
        FlowLayoutPanel buttons = new FlowLayoutPanel { AutoSize = true };
        buttons.Controls.AddRange(new Control[] { go, yes, no });
        Label title = Words("RioFlow Companion");
        title.Font = new Font("Segoe UI Semibold", 18);
        box.Controls.AddRange(new Control[] { title, Words("The address of the PC that runs RioFlow. On that PC, open RioFlow's settings, then Advanced, and press “Connect a computer”."), address, about, code, buttons, Words("Companion " + Mine) });
        start.Controls.Add(box);
        EventHandler middle = delegate { box.Location = new Point(Math.Max(12, (start.Width - box.Width) / 2), Math.Max(12, (start.Height - box.Height) / 3)); };
        start.Resize += middle;
        box.SizeChanged += middle;
        Controls.Add(start);
        stop.Margin = new Padding(0);
        stop.Visible = false;
        update.Margin = new Padding(0);
        update.Visible = false;
        bar.Controls.AddRange(new Control[] { allow, doing, version, update, stop });
        bar.Layout += delegate
        {
            doing.Left = allow.Right + 16;
            stop.Location = new Point(bar.Width - stop.Width - 10, (bar.Height - stop.Height) / 2);
            update.Location = new Point((stop.Visible ? stop.Left : bar.Width) - update.Width - 10, stop.Top);
            version.Left = (update.Visible ? update.Left : stop.Visible ? stop.Left : bar.Width) - version.Width - 12;
            if (version.Left < doing.Right + 8) version.Left = bar.Width;             // no room in a narrow window
            allow.Top = doing.Top = version.Top = (bar.Height - allow.Height) / 2;
        };
        Controls.Add(bar);
        allow.Click += async delegate { if (helper == null) await Allow(); else End("Off"); };
        stop.Click += delegate { End("Stopped"); };
        badge.Stop.Click += delegate { End("Stopped"); };
        quiet.Tick += delegate { quiet.Stop(); badge.Hide(); };
        FormClosing += delegate { End(""); };
        FormClosed += delegate(object s, FormClosedEventArgs e) { if (e.CloseReason != CloseReason.WindowsShutDown) Install(); };
        Say("");
        version.Click += delegate { LookForUpdate(); };
        update.Click += delegate
        {
            if (Another()) { MessageBox.Show(this, "Another Companion window is open. Close that one first.", "Update"); return; }
            if (busy.Count > 0 && MessageBox.Show(this, "RioFlow is working on this computer. Updating stops that.", "Update now?", MessageBoxButtons.OKCancel, MessageBoxIcon.Warning) != DialogResult.OK) return;
            reopen = true;
            Close();
        };
        Shown += delegate { LookForUpdate(); };
        again.Tick += delegate { LookForUpdate(); };
        again.Start();
        AcceptButton = go;
        go.Click += async delegate { await Connect(); };
        yes.Click += async delegate { pin = offered; Save(); await Open(); };
        no.Click += delegate { Ask("Not connected. Make a new code on the PC and check the address. On a network you don't trust, someone else may be answering."); };
        KeyPreview = true;
        KeyDown += delegate(object s, KeyEventArgs e) { if (e.KeyCode == Keys.F5 && web != null && web.CoreWebView2 != null) web.CoreWebView2.Reload(); };
        Ask("");
        try
        {
            string[] lines = File.ReadAllLines(Saved);
            address.Text = lines[0];
            pin = lines[1];
        }
        catch (Exception) { }                                       // the first start
        Shown += async delegate { if (pin != "") await Connect(); };
    }

    void Save()
    {
        Directory.CreateDirectory(Home);
        File.WriteAllLines(Saved, new[] { pc.GetLeftPart(UriPartial.Authority), pin });
    }

    /// The form for the address, with a message.
    void Ask(string message)
    {
        if (web != null) web.Visible = false;
        End("");                                                     // another PC may be next
        bar.Visible = false;
        start.Visible = true;
        start.BringToFront();
        about.Text = message;
        code.Visible = yes.Visible = no.Visible = false;
        go.Visible = go.Enabled = address.Enabled = true;
        go.Text = "Connect";
    }

    static Uri Read(string text)
    {
        text = text.Trim();
        Uri uri;
        if (!Uri.TryCreate(text.Contains("://") ? text : "https://" + text, UriKind.Absolute, out uri) || uri.Scheme != "https" || uri.Host == "") return null;
        return new UriBuilder("https", uri.Host, uri.Port == 443 ? Port : uri.Port).Uri;
    }

    async Task Connect()
    {
        Uri asked = Read(address.Text);
        if (asked == null) { Ask("That isn't an address. It looks like https://192.168.1.20:47615"); return; }
        pc = asked;
        go.Enabled = address.Enabled = false;
        about.Text = "Connecting…";
        try { offered = await Fingerprint(pc); }
        catch (Exception)
        {
            Ask("The PC doesn't answer. Check that it is on and awake with RioFlow running, and that this computer is on the same network. Away from home, Tailscale must be on here and on the PC.");
            return;
        }
        if (offered == pin) { await Open(); return; }
        Ask((pin == "" ? "" : "This is another PC, or RioFlow was reinstalled there. ")
            + "RioFlow shows a safety code under “Connect a computer” on the PC. Is it the same as this one? If it isn't, or you can't see one, choose No.");
        code.Text = Group(offered);
        code.Visible = yes.Visible = no.Visible = true;
        go.Visible = address.Enabled = false;
        no.Focus();
    }

    static string Group(string hash) { return hash.Substring(0, 4) + " " + hash.Substring(4, 4) + " " + hash.Substring(8, 4) + " " + hash.Substring(12, 4) + " " + hash.Substring(16, 4); }

    static string Sha256(byte[] der)
    {
        using (SHA256 sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(der)).Replace("-", "").ToLowerInvariant();
    }

    /// The certificate the PC answers with. Nothing is sent to it.
    static async Task<string> Fingerprint(Uri at)
    {
        using (TcpClient tcp = new TcpClient())
        {
            Task open = tcp.ConnectAsync(at.Host, at.Port);
            if (await Task.WhenAny(open, Task.Delay(8000)) != open) throw new TimeoutException();
            await open;
            string found = "";
            using (SslStream tls = new SslStream(tcp.GetStream(), false, (s, cert, chain, errors) => { found = Sha256(cert.GetRawCertData()); return true; }))
            {
                Task hello = tls.AuthenticateAsClientAsync(at.Host, null, SslProtocols.Tls12, false);
                if (await Task.WhenAny(hello, Task.Delay(8000)) != hello) throw new TimeoutException();
                await hello;
            }
            return found;
        }
    }

    async Task Open()
    {
        about.Text = "Opening RioFlow…";
        code.Visible = yes.Visible = no.Visible = false;
        try
        {
            if (web == null)
            {
                WebView2 view = new WebView2 { Dock = DockStyle.Fill, Visible = false, DefaultBackgroundColor = BackColor };
                Controls.Add(view);
                await view.EnsureCoreWebView2Async(await CoreWebView2Environment.CreateAsync(null, Path.Combine(Home, "web")));
                await view.CoreWebView2.AddScriptToExecuteOnDocumentCreatedAsync("window.RioCompanion = '" + Mine + "'");   // the page can say which version this is
                web = view;
                CoreWebView2 core = web.CoreWebView2;
                core.Settings.AreDevToolsEnabled = false;
                core.ServerCertificateErrorDetected += delegate(object s, CoreWebView2ServerCertificateErrorDetectedEventArgs e)
                {
                    bool ours = Ours(e.RequestUri) && Sha256(e.ServerCertificate.ToX509Certificate2().RawData) == pin;
                    e.Action = ours ? CoreWebView2ServerCertificateErrorAction.AlwaysAllow : CoreWebView2ServerCertificateErrorAction.Cancel;
                };
                core.NavigationStarting += delegate(object s, CoreWebView2NavigationStartingEventArgs e) { if (!Ours(e.Uri)) { e.Cancel = true; Outside(e.Uri); } };
                core.NewWindowRequested += delegate(object s, CoreWebView2NewWindowRequestedEventArgs e) { if (!Ours(e.Uri)) { e.Handled = true; Outside(e.Uri); } };
                core.PermissionRequested += delegate(object s, CoreWebView2PermissionRequestedEventArgs e) { if (!Ours(e.Uri)) e.State = CoreWebView2PermissionState.Deny; };
                core.NavigationCompleted += delegate(object s, CoreWebView2NavigationCompletedEventArgs e)
                {
                    if (e.IsSuccess) { start.Visible = false; bar.Visible = web.Visible = true; web.BringToFront(); web.Focus(); }
                    else if (e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled) Ask("RioFlow's page didn't open (" + e.WebErrorStatus + "). Try again.");
                };
            }
            await web.CoreWebView2.ClearServerCertificateErrorActionsAsync();     // an earlier PC's certificate isn't trusted any more
            web.CoreWebView2.Navigate(pc.AbsoluteUri);
        }
        catch (WebView2RuntimeNotFoundException) { Ask("This computer needs Microsoft Edge WebView2. Windows 11 has it. On Windows 10, get the Evergreen version from Microsoft's website, then try again."); }
        catch (Exception e) { Ask("RioFlow's window couldn't open: " + e.Message); }
    }

    // ------------------------------------------------------------------ updates
    const string Releases = "https://github.com/arcsteelreactorstudios/RioFlow/releases";
    const string Key =                                               // also in desktop/updates.py, which explains the file
        "ae2920da30a06a0c76af3ea65a61b46f2185e3153cae582646b7195271e5cf5bf84612c50419493fce06dae7deb98e775d2128418f4f27b0421c9ded9eec32ed"
        + "165250a29dab851eaddd9f8b89c2313d49339a351a89564e90f3ae69ebc98fd05139943bb923e5a516c5c6ef1f28e38c778b200772ef58ff91f0288b1b2f2830"
        + "669191402bfa6993e85ab74f145ed31170c5b56cd1478593ebe841a835067bdfac5e340b4317e4d6f62d7afd6ddafed4dc06b3106ed6dbc0a93679158fc39a39"
        + "86fb26fa23d31cc28667306770ce7c8d36f7b9b199cbb5ea27beea305e45f178c336ed5f4a11f0885fcc01aec536a42a6cce37fef46d577de271982f6c576284"
        + "59c6179a221388d8f4b6befd2e49fed28b5e298695a059f885f2c20ed11da2b6c5e0ed4d60a2731de5da001a7693559d1ed30ca5bef21badf15f66e248b5f1bb"
        + "cc285f31f19908bc2572298f70af9b4063093c83830f190b3a12e16b4f0d6ab7d9bbdfe0787a3bda9e7acb9461d1dab1537519eab3a38bf9b421b4bc3a2be01b";
    readonly Timer again = new Timer { Interval = 6 * 3600 * 1000 };
    static readonly string Mine = System.Reflection.Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
    string setup = "", setupHash = "";
    bool reopen, looking;

    void Say(string news) { version.Text = "Companion " + Mine + news; }

    /// Get a newer version, if there is one. It is installed with the Update button, or when the window is closed.
    async void LookForUpdate()
    {
        if (looking) return;
        looking = true;
        Say(" · looking for updates…");
        try
        {
            string[] got = await Task.Run((Func<string[]>)Fetch);
            if (got != null)
            {
                setup = got[0];
                setupHash = got[1];
                update.Text = "Update to " + got[2];
                update.Visible = true;
            }
            Say(got == null ? " · up to date" : "");
        }
        catch (Exception) { Say(" · couldn't look for updates"); }    // next time, or with a click on it
        looking = false;
    }

    static byte[] Bytes(string hex)
    {
        byte[] b = new byte[hex.Length / 2];
        for (int i = 0; i < b.Length; i++) b[i] = Convert.ToByte(hex.Substring(2 * i, 2), 16);
        return b;
    }

    /// The setup of a newer version, its SHA-256 and its number, or null when this is the newest.
    static string[] Fetch()
    {
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
        string folder = Path.Combine(Home, "updates");
        byte[] about = Download(Releases + "/latest/download/update.signed", 20000);
        int line = Array.IndexOf(about, (byte)10);
        byte[] text = new byte[about.Length - line - 1];
        Array.Copy(about, line + 1, text, 0, text.Length);
        using (RSACryptoServiceProvider rsa = new RSACryptoServiceProvider())
        {
            rsa.PersistKeyInCsp = false;
            rsa.ImportParameters(new RSAParameters { Modulus = Bytes(Key), Exponent = new byte[] { 1, 0, 1 } });
            if (!rsa.VerifyData(text, "SHA256", Convert.FromBase64String(Encoding.ASCII.GetString(about, 0, line)))) throw new InvalidDataException();
        }
        Dictionary<string, object> all = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(Encoding.UTF8.GetString(text));
        Dictionary<string, object> mine = (Dictionary<string, object>)all["companion"];
        string tag = (string)all["tag"], file = (string)mine["file"], hash = (string)mine["sha256"], path = Path.Combine(folder, Path.GetFileName(file));
        if (new Version((string)mine["version"]) <= new Version(Mine))
        {
            if (Directory.Exists(folder)) Directory.Delete(folder, true);
            return null;
        }
        if (!Regex.IsMatch(tag, @"^v[\d.]+$") || !Regex.IsMatch(file, @"^[\w.-]+\.exe$")) throw new InvalidDataException();
        if (!File.Exists(path) || Sha256(File.ReadAllBytes(path)) != hash)
        {
            byte[] data = Download(Releases + "/download/" + tag + "/" + file, (int)mine["size"]);
            if (Sha256(data) != hash) throw new InvalidDataException();
            Directory.CreateDirectory(folder);
            File.WriteAllBytes(path, data);
        }
        return new[] { path, hash, (string)mine["version"] };
    }

    static byte[] Download(string url, int most)
    {
        HttpWebRequest ask = (HttpWebRequest)WebRequest.Create(url);
        ask.UserAgent = "RioFlow";
        ask.Timeout = ask.ReadWriteTimeout = 60000;
        using (WebResponse answer = ask.GetResponse())
        using (Stream from = answer.GetResponseStream())
        using (MemoryStream to = new MemoryStream())
        {
            byte[] piece = new byte[1 << 16];
            for (int n; (n = from.Read(piece, 0, piece.Length)) > 0; )
            {
                to.Write(piece, 0, n);
                if (to.Length > most) throw new InvalidDataException();
            }
            return to.ToArray();
        }
    }

    static bool Another() { return Process.GetProcessesByName(Process.GetCurrentProcess().ProcessName).Length > 1; }

    void Install()
    {
        try
        {
            if (setup == "" || Another()) return;
            if (Sha256(File.ReadAllBytes(setup)) != setupHash) throw new InvalidDataException("The downloaded file changed. Open Companion again to download it again.");
            Process.Start(new ProcessStartInfo(setup, "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS=!desktopicon" + (reopen ? " /REOPEN=1" : "")) { UseShellExecute = false });
        }
        catch (Exception e) { if (reopen) MessageBox.Show(e.Message, "RioFlow Companion wasn't updated", MessageBoxButtons.OK, MessageBoxIcon.Warning); }     // the old version stays; it is tried again next time
    }

    // ------------------------------------------------------------------ RioFlow works on this computer
    [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr window, int id, uint keys, uint key);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr window, int id);

    async Task Allow()
    {
        string key = "";
        if (Ours(web.Source.AbsoluteUri))                            // the page's sign-in on this computer
            key = new JavaScriptSerializer().Deserialize<string>(await web.CoreWebView2.ExecuteScriptAsync("localStorage.getItem('rio_key')")) ?? "";
        if (!Regex.IsMatch(key, @"^[\w-]{16,200}$")) { doing.Text = "Sign in to RioFlow in this window first."; return; }
        if (MessageBox.Show(this, "RioFlow on " + pc.Host + " can then, in the chats and automations you choose this computer for:\n\n"
            + "•  read, change and delete files you can open\n•  run commands and programs\n•  with Sky Wave: see this screen, click and type\n\n"
            + "It asks first as set in RioFlow; with “Auto-approve” on, it doesn't ask before files and commands. Changes here can't be taken back with Rewind.\n\n"
            + "It is on until you press Stop, press Ctrl+Alt+X or close this window.",
            "Let RioFlow work on this computer?", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        if (helper != null) return;
        Process p = new Process();
        p.StartInfo = new ProcessStartInfo(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "helper", "RioFlow Helper.exe"))
        { UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true, RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8 };
        p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e)
        {
            try { BeginInvoke((Action)delegate { if (p == helper) Heard(e.Data); }); }
            catch (InvalidOperationException) { }                    // the window is closed
        };
        try { p.Start(); }
        catch (Exception e) { doing.Text = "It couldn't start: " + e.Message; return; }
        helper = p;
        byte[] first = Encoding.ASCII.GetBytes(new JavaScriptSerializer().Serialize(new Dictionary<string, object> {
            { "host", pc.Host }, { "port", pc.Port }, { "pin", pin }, { "key", key }, { "window", Process.GetCurrentProcess().Id } }) + "\n");
        p.StandardInput.BaseStream.Write(first, 0, first.Length);
        p.StandardInput.BaseStream.Flush();
        p.BeginOutputReadLine();
        allow.Checked = stop.Visible = true;
        doing.Text = "Connecting…";
        RegisterHotKey(Handle, 1, 0x4003, 'X');                      // Ctrl+Alt, once per press
    }

    /// A line from the helper, or null when it has ended.
    void Heard(string line)
    {
        if (line == null) { End("It ended unexpectedly. Switch it on again."); return; }
        Dictionary<string, object> said;
        try { said = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(line); }
        catch (ArgumentException) { return; }
        object v;
        if (said.TryGetValue("state", out v))
        {
            string state = (string)v;
            if (state == "refused") { End("RioFlow refused. Only the owner's sign-in can do this, and RioFlow on the PC must be up to date."); return; }
            doing.Text = state == "on" ? "On. Choose this computer in a chat or automation." : state == "certificate" ? "Another PC answers at this address." : "The PC doesn't answer. Trying again…";
        }
        if (said.TryGetValue("click", out v))
        {
            var at = (System.Collections.IList)v;
            badge.MakeWay(new Point(Convert.ToInt32(at[0]), Convert.ToInt32(at[1])));
        }
        if (said.TryGetValue("sky", out v)) sky = (bool)v;
        if (said.TryGetValue("busy", out v)) busy.Add((string)v);
        if (said.TryGetValue("idle", out v)) busy.Remove((string)v);
        if (sky || busy.Count > 0)
        {
            quiet.Stop();
            badge.Say(sky ? "RioFlow controls this PC" : "RioFlow is working");
        }
        else if (badge.Visible) quiet.Start();
    }

    /// Off, at once: the helper ends every command it started when its input closes.
    void End(string why)
    {
        if (helper == null) return;
        Process p = helper;
        helper = null;
        UnregisterHotKey(Handle, 1);
        busy.Clear();
        sky = false;
        quiet.Stop();
        badge.Hide();
        allow.Checked = stop.Visible = false;
        doing.Text = why;
        try { p.StandardInput.Close(); } catch (Exception) { }
        try { if (!p.WaitForExit(3000)) p.Kill(); } catch (Exception) { }
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x0312) End("Stopped");                         // Ctrl+Alt+X
        base.WndProc(ref m);
    }

    bool Ours(string url)
    {
        Uri uri;
        return Uri.TryCreate(url, UriKind.Absolute, out uri) && uri.Scheme == "https" && uri.Host == pc.Host && uri.Port == pc.Port;
    }

    /// Links to websites open in the usual browser.
    static void Outside(string url)
    {
        Uri uri;
        if (Uri.TryCreate(url, UriKind.Absolute, out uri) && (uri.Scheme == "https" || uri.Scheme == "http")) Process.Start(uri.AbsoluteUri);
    }

    /// On top of everything while RioFlow uses this computer, also when the window is minimized: small, in a lower corner,
    /// away from the buttons of other windows. It can be dragged, and steps aside when RioFlow has to click under it.
    class Badge : Form
    {
        public readonly Button Stop = Press("Stop");
        readonly Label text = new Label { AutoSize = true, Margin = new Padding(8, 6, 4, 0), Cursor = Cursors.SizeAll };
        Point grip;
        bool placed;
        readonly FlowLayoutPanel row = new FlowLayoutPanel { AutoSize = true, WrapContents = false };

        public Badge()
        {
            Text = "RioFlow is using this computer";
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            TopMost = true;
            StartPosition = FormStartPosition.Manual;
            BackColor = Color.FromArgb(196, 84, 32);
            ForeColor = Color.White;
            Font = new Font("Segoe UI Semibold", 8.5f);
            Stop.Margin = new Padding(2);
            Stop.Padding = new Padding(4, 0, 4, 0);
            row.Controls.AddRange(new Control[] { text, Stop });
            Controls.Add(row);
            foreach (Control c in new Control[] { this, row, text })
            {
                c.MouseDown += delegate(object s, MouseEventArgs e) { grip = new Point(Cursor.Position.X - Left, Cursor.Position.Y - Top); };
                c.MouseMove += delegate(object s, MouseEventArgs e)
                {
                    if (e.Button != MouseButtons.Left) return;
                    Location = new Point(Cursor.Position.X - grip.X, Cursor.Position.Y - grip.Y);
                    placed = true;                                   // it stays where the user put it
                };
            }
        }

        void Corner(bool right)
        {
            Rectangle area = Screen.PrimaryScreen.WorkingArea;
            Location = new Point(right ? area.Right - Width - 8 : area.Left + 8, area.Bottom - Height - 8);
        }

        public void MakeWay(Point click)
        {
            if (!Visible || !Rectangle.Inflate(Bounds, 12, 12).Contains(click)) return;
            Rectangle area = Screen.PrimaryScreen.WorkingArea;
            Corner(click.X < area.Left + area.Width / 2);
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        public void Say(string what)
        {
            text.Text = what;
            ClientSize = row.PreferredSize;
            if (Visible) return;
            if (!placed || !Array.Exists(Screen.AllScreens, delegate(Screen s) { return s.WorkingArea.IntersectsWith(Bounds); })) Corner(false);
            Show();
        }
    }

    [STAThread]
    static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Companion());
    }
}
