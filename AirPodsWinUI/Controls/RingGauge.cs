using System;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.Foundation;

namespace AirPodsDesktop.Controls;

/// <summary>
/// 电量环形进度：两条 Path（底环 + 进度弧）+ 居中文字，纯矢量绘制。
/// </summary>
public sealed class RingGauge : UserControl
{
    private readonly Path _track;
    private readonly Path _arc;
    private readonly TextBlock _value;
    private readonly TextBlock _sub;
    private readonly double _size = 88;
    private readonly double _stroke = 6;

    private static bool _dark = true;

    public RingGauge(string title)
    {
        IsTabStop = false;

        var track = new SolidColorBrush(ColorHelper.FromArgb(0xFF, 0x3A, 0x3A, 0x3A));
        var accent = new SolidColorBrush(ColorHelper.FromArgb(0xFF, 0x34, 0xD3, 0x99));

        _track = new Path
        {
            Stroke = track,
            StrokeThickness = _stroke,
            StrokeStartLineCap = PenLineCap.Round,
            StrokeEndLineCap = PenLineCap.Round,
        };
        _arc = new Path
        {
            Stroke = accent,
            StrokeThickness = _stroke,
            StrokeStartLineCap = PenLineCap.Round,
            StrokeEndLineCap = PenLineCap.Round,
        };

        _value = new TextBlock
        {
            Text = "—",
            FontSize = 19,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center,
        };
        _sub = new TextBlock
        {
            Text = "",
            FontSize = 11,
            HorizontalAlignment = HorizontalAlignment.Center,
            Opacity = 0.7,
        };

        var titleBlock = new TextBlock
        {
            Text = title,
            FontSize = 12,
            HorizontalAlignment = HorizontalAlignment.Center,
            Margin = new Thickness(0, 6, 0, 0),
        };

        var ring = new Grid { Width = _size, Height = _size };
        ring.Children.Add(_track);
        ring.Children.Add(_arc);
        ring.Children.Add(_value);

        var stack = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center };
        stack.Children.Add(ring);
        stack.Children.Add(titleBlock);
        stack.Children.Add(_sub);

        Content = stack;
        ApplyPalette(_dark);
        DrawTrack();
    }

    public static void SetTheme(bool dark) => _dark = dark;

    public void ApplyPalette(bool dark)
    {
        _dark = dark;
        ((SolidColorBrush)_track.Stroke).Color = dark
            ? ColorHelper.FromArgb(0xFF, 0x3A, 0x3A, 0x3A)
            : ColorHelper.FromArgb(0xFF, 0xE2, 0xE2, 0xE2);
        _value.Foreground = new SolidColorBrush(dark
            ? ColorHelper.FromArgb(0xFF, 0xF3, 0xF3, 0xF3)
            : ColorHelper.FromArgb(0xFF, 0x1A, 0x1A, 0x1A));
    }

    private void DrawTrack()
    {
        var c = _size / 2;
        var r = c - _stroke / 2;
        _track.Data = new EllipseGeometry { Center = new Point(c, c), RadiusX = r, RadiusY = r };
    }

    public void SetData(double? pct, string sub, bool low = false)
    {
        _sub.Text = sub;
        _value.Text = pct is null ? "—" : $"{pct:0}%";

        var brush = new SolidColorBrush(low
            ? ColorHelper.FromArgb(0xFF, 0xF5, 0x9E, 0x0B)
            : ColorHelper.FromArgb(0xFF, 0x34, 0xD3, 0x99));
        _arc.Stroke = brush;

        if (pct is null or <= 0)
        {
            _arc.Data = null;
            return;
        }

        double sweep = Math.Min(pct.Value, 100) / 100 * 360;
        if (sweep >= 359.5) sweep = 359.5;

        var c = _size / 2;
        var r = c - _stroke / 2;
        double startAngle = -90;
        double endAngle = startAngle + sweep;

        var start = new Point(c + r * Math.Cos(startAngle * Math.PI / 180),
                              c + r * Math.Sin(startAngle * Math.PI / 180));
        var end = new Point(c + r * Math.Cos(endAngle * Math.PI / 180),
                            c + r * Math.Sin(endAngle * Math.PI / 180));

        var fig = new PathFigure { StartPoint = start, IsClosed = false, IsFilled = false };
        fig.Segments.Add(new ArcSegment
        {
            Point = end,
            Size = new Size(r, r),
            SweepDirection = SweepDirection.Clockwise,
            IsLargeArc = sweep > 180,
        });
        var geo = new PathGeometry();
        geo.Figures.Add(fig);
        _arc.Data = geo;
    }
}