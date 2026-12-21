using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

internal sealed class StartupScreen : Control
{
    private static readonly Dictionary<string, object> Tokens = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(
        File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "design_tokens.json")));
    private static readonly string[] Stages = { "Market data", "Signal analysis", "Risk checks", "Trade monitoring" };
    private readonly Image logo = Image.FromFile(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "fx-maestro.png"));
    private string title;
    private string detail;

    internal StartupScreen()
    {
        AccessibleName = "FX-Maestro startup";
        DoubleBuffered = true;
        ResizeRedraw = true;
        ApplyAppearance();
        SystemEvents.UserPreferenceChanged += AppearanceChanged;
    }

    private static Color ThemeColor(string token)
    {
        bool light = false;
        using (var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"))
            light = key != null && Convert.ToInt32(key.GetValue("AppsUseLightTheme", 0)) == 1;
        var palettes = (Dictionary<string, object>)Tokens["palettes"];
        var palette = (Dictionary<string, object>)palettes[light ? "light" : "dark"];
        if (SystemInformation.HighContrast)
            return token == "ink" || token == "muted" || token == "line" ? SystemColors.WindowText : SystemColors.Window;
        return ColorTranslator.FromHtml((string)palette[token]);
    }

    private void AppearanceChanged(object sender, UserPreferenceChangedEventArgs args)
    {
        if (IsHandleCreated && !IsDisposed)
            BeginInvoke((Action)ApplyAppearance);
    }

    private void ApplyAppearance()
    {
        BackColor = ThemeColor("bg");
        ForeColor = ThemeColor("ink");
        Invalidate();
    }

    internal void ShowMessage(string message, string description)
    {
        title = message;
        detail = description;
        AccessibleDescription = message + ". " + description;
        Invalidate();
    }

    internal void ShowAnimation()
    {
        title = detail = null;
        AccessibleDescription = "Opening FX-Maestro. Illustrated trading workflow.";
        Invalidate();
    }

    protected override void OnPaint(PaintEventArgs args)
    {
        base.OnPaint(args);
        var graphics = args.Graphics;
        int width = Math.Min(720, ClientSize.Width - 40);
        int left = (ClientSize.Width - width) / 2;
        int top = Math.Max(16, (ClientSize.Height - 320) / 2);
        if (width <= 0) return;
        graphics.DrawImage(logo, left, top, 48, 48);
        DrawText(graphics, "FX-MAESTRO", new Rectangle(left + 60, top, width - 60, 48), 19, ThemeColor("ink"), true);
        var panel = new Rectangle(left, top + 68, width, 142);
        using (var fill = new SolidBrush(ThemeColor("panel")))
        using (var header = new SolidBrush(ThemeColor("header")))
        using (var border = new Pen(ThemeColor("line")))
        {
            graphics.FillRectangle(fill, panel);
            graphics.FillRectangle(header, new Rectangle(panel.Left, panel.Top, panel.Width, 46));
            graphics.DrawRectangle(border, panel);
            graphics.DrawLine(border, panel.Left, panel.Top + 46, panel.Right, panel.Top + 46);
            DrawText(graphics, (title ?? "Opening FX-Maestro").ToUpperInvariant(),
                new Rectangle(left + 14, panel.Top + 5, width - 28, 36), 12, ThemeColor("ink"), true);
            DrawText(graphics, detail ?? "Illustrated trading workflow. Waiting for the dashboard to become available.",
                new Rectangle(left + 14, panel.Top + 58, width - 28, 70), 11, ThemeColor("muted"), false);
            int columns = width >= 600 ? 4 : 2;
            for (int index = 0; index < Stages.Length; index++)
            {
                int cardWidth = (width - (columns - 1) * 10) / columns;
                var card = new Rectangle(left + (index % columns) * (cardWidth + 10),
                    panel.Bottom + 16 + (index / columns) * 66, cardWidth, 56);
                using (var cardFill = new SolidBrush(ThemeColor("card")))
                    graphics.FillRectangle(cardFill, card);
                graphics.DrawRectangle(border, card);
                DrawText(graphics, Stages[index], new Rectangle(card.Left + 12, card.Top + 8, card.Width - 24, 40),
                    10, ThemeColor("muted"), false);
            }
        }
    }

    private static void DrawText(Graphics graphics, string text, Rectangle area, float size, Color color, bool bold)
    {
        string family = FontFamily.GenericMonospace.Name;
        foreach (string candidate in ((string)Tokens["font"]).Split(','))
        {
            string name = candidate.Trim().Trim('"');
            if (Array.Exists(FontFamily.Families, installed => installed.Name == name)) { family = name; break; }
        }
        using (var font = new Font(family, size, bold ? FontStyle.Bold : FontStyle.Regular))
            TextRenderer.DrawText(graphics, text, font, area, color,
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter | TextFormatFlags.WordBreak);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            SystemEvents.UserPreferenceChanged -= AppearanceChanged;
            logo.Dispose();
        }
        base.Dispose(disposing);
    }
}
