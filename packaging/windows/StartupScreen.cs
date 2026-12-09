using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Windows.Forms;

internal sealed class StartupScreen : Control
{
    private static readonly Color Ink = Color.FromArgb(234, 243, 255);
    private static readonly Color Muted = Color.FromArgb(161, 181, 201);
    private static readonly Color Mint = Color.FromArgb(101, 230, 189);
    private static readonly Color Rose = Color.FromArgb(243, 132, 157);
    private static readonly string[] Stages = { "Market data", "Signal analysis", "Risk checks", "Trade monitoring" };
    private static readonly int[] Prices = { 38, 45, 42, 55, 63, 51, 58, 72, 68, 83, 77, 90, 86, 98 };
    private readonly Stopwatch clock = Stopwatch.StartNew();
    private readonly Timer frames = new Timer { Interval = 33 };
    private readonly Image logo = Image.FromFile(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "fx-maestro.png"));
    private string title;
    private string detail;

    internal StartupScreen()
    {
        AccessibleName = "FX-Maestro startup";
        BackColor = Color.FromArgb(9, 17, 31);
        DoubleBuffered = true;
        ResizeRedraw = true;
        frames.Tick += (sender, args) => Invalidate();
        VisibleChanged += (sender, args) => UpdateAnimation();
    }

    internal void ShowMessage(string message, string description)
    {
        title = message;
        detail = description;
        UpdateAnimation();
    }

    internal void ShowAnimation()
    {
        if (title == null && frames.Enabled)
            return;
        title = detail = null;
        UpdateAnimation();
    }

    private void UpdateAnimation()
    {
        frames.Enabled = Visible && title == null && SystemInformation.IsMenuAnimationEnabled;
        Invalidate();
    }

    protected override void OnPaint(PaintEventArgs args)
    {
        base.OnPaint(args);
        var graphics = args.Graphics;
        graphics.SmoothingMode = SmoothingMode.AntiAlias;
        graphics.InterpolationMode = InterpolationMode.HighQualityBicubic;

        int width = Math.Min(620, ClientSize.Width - 54);
        int top = Math.Max(12, (ClientSize.Height - 400) / 2);
        int left = (ClientSize.Width - width) / 2;
        if (width <= 0)
            return;

        graphics.DrawImage(logo, (ClientSize.Width - 60) / 2, top, 60, 60);
        DrawText(graphics, title ?? "Opening FX-Maestro", new Rectangle(left, top + 70, width, 37), 22, Ink, true);
        DrawText(graphics, detail ?? "Illustrated trading workflow",
            new Rectangle(left, top + 112, width, 48), 11, Muted, false);

        var chart = new Rectangle(left, top + 172, width, 155);
        using (var background = new SolidBrush(Color.FromArgb(15, 27, 46)))
        using (var grid = new Pen(Color.FromArgb(36, 54, 75)))
        {
            graphics.FillRectangle(background, chart);
            for (int row = 1; row < 5; row++)
                graphics.DrawLine(grid, chart.Left, chart.Top + row * 31, chart.Right, chart.Top + row * 31);
        }

        double seconds = frames.Enabled ? clock.Elapsed.TotalSeconds : 2.0;
        float spacing = (width - 32f) / Prices.Length;
        int active = Math.Min(Prices.Length - 1, (int)(seconds % 8 * 2.4));
        for (int index = 1; index < Prices.Length; index++)
        {
            float x = chart.Left + 14 + index * spacing;
            int open = chart.Bottom - 16 - Prices[index - 1];
            int close = chart.Bottom - 16 - Prices[index];
            Color color = Prices[index] >= Prices[index - 1] ? Mint : Rose;
            color = Color.FromArgb(index <= active ? 255 : 48, color);
            using (var wick = new Pen(color, 2))
            using (var body = new SolidBrush(color))
            {
                graphics.DrawLine(wick, x, Math.Min(open, close) - 11, x, Math.Max(open, close) + 10);
                graphics.FillRectangle(body, x - spacing / 5, Math.Min(open, close),
                    spacing * .4f, Math.Max(3, Math.Abs(open - close)));
            }
        }

        int stage = (int)(seconds / 2) % Stages.Length;
        for (int index = 0; index < Stages.Length; index++)
        {
            var label = new Rectangle(left + index * width / Stages.Length, chart.Bottom + 18, width / Stages.Length, 32);
            DrawText(graphics, Stages[index], label, 10, index == stage ? Mint : Muted, index == stage);
        }
    }

    private static void DrawText(Graphics graphics, string text, Rectangle area, float size, Color color, bool bold)
    {
        using (var font = new Font("Segoe UI", size, bold ? FontStyle.Bold : FontStyle.Regular))
        {
            TextRenderer.DrawText(graphics, text, font, area, color,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.WordBreak);
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            frames.Dispose();
            logo.Dispose();
        }
        base.Dispose(disposing);
    }
}
