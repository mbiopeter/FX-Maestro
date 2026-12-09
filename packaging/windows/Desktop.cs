using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.ServiceProcess;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Desktop : Form
{
    private const string ServiceName = "FXMaestro";
    private const string Dashboard = "http://127.0.0.1:18753/fx-maestro/";
    private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill, Visible = false };
    private readonly Label status = new Label { AutoSize = true };
    private readonly Button start = new Button { Text = "Start service", AutoSize = true };
    private readonly Timer timer = new Timer { Interval = 2000 };
    private readonly HttpClient client = new HttpClient(new HttpClientHandler { UseProxy = false })
    {
        Timeout = TimeSpan.FromSeconds(2)
    };
    private bool checking;
    private bool connected;

    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var window = new Desktop())
            Application.Run(window);
    }

    private Desktop()
    {
        Text = "FX-Maestro";
        Size = new Size(1440, 960);
        MinimumSize = new Size(720, 500);
        var bar = new FlowLayoutPanel { Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(8) };
        status.Text = "Opening FX-Maestro...";
        status.Margin = new Padding(6, 8, 6, 6);
        start.Enabled = false;
        bar.Controls.Add(start);
        bar.Controls.Add(status);
        Controls.Add(view);
        Controls.Add(bar);
        start.Click += StartService;
        Shown += InitializeDashboard;
        timer.Tick += async (sender, args) => await CheckService();
        FormClosed += (sender, args) => { timer.Dispose(); client.Dispose(); };
    }

    private async void InitializeDashboard(object sender, EventArgs args)
    {
        try
        {
            string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "FX-Maestro", "WebView2");
            var environment = await CoreWebView2Environment.CreateAsync(null, profile);
            await view.EnsureCoreWebView2Async(environment);
            view.CoreWebView2.NavigationCompleted += (source, result) =>
            {
                if (!result.IsSuccess)
                    connected = false;
            };
            timer.Start();
            await CheckService();
        }
        catch (Exception ex)
        {
            status.Text = "Unable to open the desktop dashboard. " + ex.Message;
        }
    }

    private async Task CheckService()
    {
        if (checking)
            return;
        checking = true;
        try
        {
            using (var service = new ServiceController(ServiceName))
            {
                var state = service.Status;
                start.Enabled = state == ServiceControllerStatus.Stopped;
                if (state == ServiceControllerStatus.Running)
                {
                    using (var response = await client.GetAsync(Dashboard + "_stcore/health"))
                    {
                        if (response.IsSuccessStatusCode && (await response.Content.ReadAsStringAsync()).Trim() == "ok")
                        {
                            if (!connected && !IsDisposed)
                                view.CoreWebView2.Navigate(Dashboard);
                            connected = true;
                            view.Visible = true;
                            status.Text = "Service running";
                            return;
                        }
                    }
                }
                status.Text = state == ServiceControllerStatus.Stopped
                    ? "Service stopped. Select Start service to run it."
                    : "Waiting for the trading dashboard. Check ProgramData\\FX-Maestro\\logs if this persists.";
            }
        }
        catch (HttpRequestException)
        {
            status.Text = "Waiting for the trading dashboard. Check ProgramData\\FX-Maestro\\logs if this persists.";
        }
        catch (TaskCanceledException)
        {
            status.Text = "Waiting for the trading dashboard.";
        }
        catch (InvalidOperationException)
        {
            status.Text = "Windows could not read the FX-Maestro service status.";
        }
        finally
        {
            checking = false;
        }
        connected = false;
        view.Visible = false;
    }

    private void StartService(object sender, EventArgs args)
    {
        try
        {
            using (var service = new ServiceController(ServiceName))
                service.Start();
        }
        catch (InvalidOperationException ex)
        {
            var error = ex.InnerException as Win32Exception;
            if (error == null || error.NativeErrorCode != 5)
            {
                MessageBox.Show(this, ex.Message, Text);
                return;
            }
            try
            {
                Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "sc.exe"), "start FXMaestro")
                {
                    Verb = "runas",
                    UseShellExecute = true,
                    WindowStyle = ProcessWindowStyle.Hidden
                }).Dispose();
            }
            catch (Win32Exception elevationError)
            {
                MessageBox.Show(this, elevationError.Message, Text);
            }
        }
    }
}
