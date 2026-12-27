// RioFlow Companion: RioFlow on another Windows computer, in a window of its own. The page comes from the PC that runs RioFlow, which made its own
// certificate. The first time, the user compares its safety code with the one RioFlow shows; from then on only that certificate is accepted.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Security;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: System.Reflection.AssemblyTitle("RioFlow Companion")]
[assembly: System.Reflection.AssemblyCompany("Arcsteel Reactor Studios")]
[assembly: System.Reflection.AssemblyVersion("1.1.0.0")]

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
        BackColor = Color.FromArgb(27, 28, 30);
        ForeColor = Color.FromArgb(236, 236, 236);
        Font = new Font("Segoe UI", 10);
        address.BackColor = Color.FromArgb(43, 44, 47);
        address.ForeColor = ForeColor;
        code.Font = new Font("Consolas", 16);
        code.AccessibleName = "Safety code";
        FlowLayoutPanel box = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, WrapContents = false };
        FlowLayoutPanel buttons = new FlowLayoutPanel { AutoSize = true };
        buttons.Controls.AddRange(new Control[] { go, yes, no });
        Label title = Words("RioFlow Companion");
        title.Font = new Font("Segoe UI Semibold", 18);
        box.Controls.AddRange(new Control[] { title, Words("The address of the PC that runs RioFlow. On that PC, open RioFlow's settings, then Advanced, and press “Connect a computer”."), address, about, code, buttons });
        start.Controls.Add(box);
        EventHandler middle = delegate { box.Location = new Point(Math.Max(12, (start.Width - box.Width) / 2), Math.Max(12, (start.Height - box.Height) / 3)); };
        start.Resize += middle;
        box.SizeChanged += middle;
        Controls.Add(start);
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
                    if (e.IsSuccess) { start.Visible = false; web.Visible = true; web.BringToFront(); web.Focus(); }
                    else if (e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled) Ask("RioFlow's page didn't open (" + e.WebErrorStatus + "). Try again.");
                };
            }
            await web.CoreWebView2.ClearServerCertificateErrorActionsAsync();     // an earlier PC's certificate isn't trusted any more
            web.CoreWebView2.Navigate(pc.AbsoluteUri);
        }
        catch (WebView2RuntimeNotFoundException) { Ask("This computer needs Microsoft Edge WebView2. Windows 11 has it. On Windows 10, get the Evergreen version from Microsoft's website, then try again."); }
        catch (Exception e) { Ask("RioFlow's window couldn't open: " + e.Message); }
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

    [STAThread]
    static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new Companion());
    }
}
