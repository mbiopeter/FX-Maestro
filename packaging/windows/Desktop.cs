using System;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.ServiceProcess;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Desktop : Form
{
    private const string ServiceName = "FXMaestro";
    private const string Dashboard = "http://127.0.0.1:18753/fx-maestro/";
    private const int UseImmersiveDarkMode = 20;
    private const int LegacyUseImmersiveDarkMode = 19;
    private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill, Visible = false };
    private readonly StartupScreen startup = new StartupScreen { Dock = DockStyle.Fill };
    private readonly Timer timer = new Timer { Interval = 1200 };
    private readonly HttpClient client = new HttpClient(new HttpClientHandler { UseProxy = false })
    {
        Timeout = TimeSpan.FromSeconds(2)
    };
    private bool checking;
    private bool navigating;
    private bool pageLoaded;
    private DateTime navigationStarted;

    [DllImport("dwmapi.dll", ExactSpelling = true)]
    private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    protected override void OnHandleCreated(EventArgs args)
    {
        base.OnHandleCreated(args);
        int followWindowsTheme = 1;
        if (DwmSetWindowAttribute(Handle, UseImmersiveDarkMode, ref followWindowsTheme, sizeof(int)) != 0)
            DwmSetWindowAttribute(Handle, LegacyUseImmersiveDarkMode, ref followWindowsTheme, sizeof(int));
    }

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
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Size = new Size(1440, 960);
        MinimumSize = new Size(720, 500);
        Controls.Add(view);
        Controls.Add(startup);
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
            if (IsDisposed)
                return;
            await view.EnsureCoreWebView2Async(environment);
            if (IsDisposed)
                return;
            view.CoreWebView2.NavigationCompleted += (source, result) =>
            {
                if (!navigating)
                    return;
                navigating = false;
                pageLoaded = result.IsSuccess;
            };
            timer.Start();
            await CheckService();
        }
        catch (Exception ex)
        {
            if (!IsDisposed)
                startup.ShowMessage("Unable to open the dashboard", ex.Message);
        }
    }

    private async Task CheckService()
    {
        if (checking || IsDisposed)
            return;
        checking = true;
        try
        {
            using (var service = new ServiceController(ServiceName))
            {
                if (service.Status == ServiceControllerStatus.Stopped)
                {
                    ShowStartup();
                    startup.ShowMessage("Trading service is stopped",
                        "Open Windows Services and start FX-Maestro Trading Service.");
                    return;
                }
                startup.ShowAnimation();
                if (service.Status != ServiceControllerStatus.Running)
                {
                    ShowStartup();
                    return;
                }
            }

            using (var response = await client.GetAsync(Dashboard + "_stcore/health"))
            {
                string health = await response.Content.ReadAsStringAsync();
                if (!IsDisposed && response.IsSuccessStatusCode && health.Trim() == "ok")
                {
                    await OpenDashboard();
                    return;
                }
            }
            ShowStartup();
        }
        catch (HttpRequestException)
        {
            ShowStartup();
        }
        catch (TaskCanceledException)
        {
            ShowStartup();
        }
        catch (InvalidOperationException)
        {
            if (IsDisposed)
                return;
            ShowStartup();
            startup.ShowMessage("Windows service unavailable",
                "Check FX-Maestro Trading Service in Windows Services.");
        }
        finally
        {
            checking = false;
        }
    }

    private async Task OpenDashboard()
    {
        if (view.Visible || navigating)
            return;
        if (!pageLoaded)
        {
            navigating = true;
            navigationStarted = DateTime.UtcNow;
            view.CoreWebView2.Navigate(Dashboard);
            return;
        }

        string ready = await view.CoreWebView2.ExecuteScriptAsync(
            "Boolean(document.querySelector('.terminal-brand, [data-testid=stException]'))");
        if (!IsDisposed && (ready == "true" || DateTime.UtcNow - navigationStarted > TimeSpan.FromSeconds(30)))
        {
            view.Visible = true;
            startup.Visible = false;
        }
    }

    private void ShowStartup()
    {
        if (IsDisposed)
            return;
        bool cancelNavigation = navigating;
        navigating = false;
        pageLoaded = false;
        if (cancelNavigation)
            view.CoreWebView2.Stop();
        view.Visible = false;
        startup.Visible = true;
    }
}
