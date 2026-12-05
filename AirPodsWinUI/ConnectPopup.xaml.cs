using System;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using AirPodsDesktop.Core;
using Windows.Graphics;

namespace AirPodsDesktop;

/// <summary>耳机连上时右下角滑出的小卡片（iOS 风格），4 秒自动收起。</summary>
public sealed partial class ConnectPopup : Window
{
    private readonly DispatcherTimer _hideTimer = new() { Interval = TimeSpan.FromSeconds(4.2) };

    public ConnectPopup()
    {
        InitializeComponent();
        if (Content is FrameworkElement initialRoot)
            initialRoot.RequestedTheme = (App.Instance?.IsDark ?? true) ? ElementTheme.Dark : ElementTheme.Light;
        ApplyCard(App.Instance?.IsDark ?? true);
        _hideTimer.Tick += (_, _) => HidePopup();

        try
        {
            if (AppWindow.Presenter is OverlappedPresenter presenter)
            {
                presenter.SetBorderAndTitleBar(false, false);
                presenter.IsResizable = false;
                presenter.IsMaximizable = false;
                presenter.IsMinimizable = false;
            }
            AppWindow.IsShownInSwitchers = false;
        }
        catch { }

        try { Card.CornerRadius = new CornerRadius(0); } catch { }
        AppWindow.Resize(new SizeInt32(320, 128));
        PlaceBottomRight();
        RoundCorners();
    }

    private void PlaceBottomRight()
    {
        try
        {
            var area = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Primary);
            var work = area.WorkArea;
            AppWindow.Move(new PointInt32(work.X + work.Width - 320 - 24, work.Y + work.Height - 128 - 24));
        }
        catch { }
    }

    public void ShowFor(AirPodsState st, bool dark)
    {
        TitleText.Text = st.ModelName;
        SubText.Text = st.Case.BothInCase ? "耳机在充电盒内" : "已连接";
        BatLeft.Text = $"左 {Fmt(st.Left.Battery)}";
        BatRight.Text = $"右 {Fmt(st.Right.Battery)}";
        BatCase.Text = $"盒 {Fmt(st.Case.Battery)}";

        var root = Content as FrameworkElement;
        if (root is not null)
            root.RequestedTheme = dark ? ElementTheme.Dark : ElementTheme.Light;
        ApplyCard(dark);

        PlaceBottomRight();
        ShowTopmostNoActivate();

        // 激活时系统会按整机主题重刷一次，激活后再设一遍才稳
        if (root is not null)
        {
            root.RequestedTheme = dark ? ElementTheme.Dark : ElementTheme.Light;
            root.Opacity = 1;
            var anim = new DoubleAnimation { From = 0, To = 1, Duration = TimeSpan.FromMilliseconds(160) };
            Storyboard.SetTarget(anim, root);
            Storyboard.SetTargetProperty(anim, "Opacity");
            var sb = new Storyboard();
            sb.Children.Add(anim);
            sb.Begin();
        }

        _hideTimer.Stop();
        _hideTimer.Start();
    }

    private static string Fmt(double? v) => v is null ? "—" : $"{v:0}%";

    /// <summary>像系统通知那样浮在最上层，但不抢焦点（不打断打字/看视频）。</summary>
    private void ShowTopmostNoActivate()
    {
        try
        {
            var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
            long style = GetWindowLongPtr(hwnd, GWL_STYLE).ToInt64();
            style &= ~(WS_CAPTION | WS_THICKFRAME | WS_BORDER | WS_DLGFRAME);
            SetWindowLongPtr(hwnd, GWL_STYLE, new IntPtr(style));
            long ex = GetWindowLongPtr(hwnd, GWL_EXSTYLE).ToInt64();
            ex |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW;
            SetWindowLongPtr(hwnd, GWL_EXSTYLE, new IntPtr(ex));
            ShowWindow(hwnd, SW_SHOWNOACTIVATE);
            SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED);
            RoundCorners(); // 显示后 DWM 会重置窗框样式，再补一次
        }
        catch { try { Activate(); } catch { } }
    }

    private const int GWL_EXSTYLE = -20;
    private const int GWL_STYLE = -16;
    private const long WS_CAPTION = 0x00C00000, WS_THICKFRAME = 0x00040000, WS_BORDER = 0x00800000, WS_DLGFRAME = 0x00400000;
    private const long WS_EX_TOOLWINDOW = 0x00000080;
    private const long WS_EX_NOACTIVATE = 0x08000000;
    private const uint SWP_NOSIZE = 0x0001, SWP_NOMOVE = 0x0002, SWP_NOACTIVATE = 0x0010, SWP_SHOWWINDOW = 0x0040, SWP_FRAMECHANGED = 0x0020;
    private const int SW_SHOWNOACTIVATE = 4;
    private static readonly IntPtr HWND_TOPMOST = new(-1);

    [System.Runtime.InteropServices.DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")]
    private static extern IntPtr GetWindowLongPtr(IntPtr hWnd, int nIndex);

    [System.Runtime.InteropServices.DllImport("user32.dll", EntryPoint = "SetWindowLongPtrW")]
    private static extern IntPtr SetWindowLongPtr(IntPtr hWnd, int nIndex, IntPtr dwNewLong);

    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter,
        int X, int Y, int cx, int cy, uint uFlags);

    // 主题资源在窗口激活后偶发不重算，这里直接给卡片上色，保证深色一致
    private void ApplyCard(bool dark)
    {
        var bg = dark
            ? Windows.UI.Color.FromArgb(0xFF, 0x2B, 0x2B, 0x2B)
            : Windows.UI.Color.FromArgb(0xFF, 0xF7, 0xF7, 0xF7);
        var line = dark
            ? Windows.UI.Color.FromArgb(0xFF, 0x3A, 0x3A, 0x3A)
            : Windows.UI.Color.FromArgb(0xFF, 0xE2, 0xE2, 0xE2);
        Card.Background = new SolidColorBrush(bg);
        Card.BorderBrush = new SolidColorBrush(line);
        Root.Background = new SolidColorBrush(bg);
    }

    // 让窗口本身带圆角（Win11），否则小卡片会是直角方块
    private void RoundCorners()
    {
        try
        {
            var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
            int dark = 1;
            DwmSetWindowAttribute(hwnd, 20, ref dark, sizeof(int)); // 深色窗框，避免浅色描边
            int pref = 2; // DWMWCP_ROUND
            DwmSetWindowAttribute(hwnd, 33, ref pref, sizeof(int));
            int lineColor = unchecked((int)0x00353535); // COLORREF，深灰描边（0xFFFFFFFE 在本机被忽略）
            DwmSetWindowAttribute(hwnd, 34, ref lineColor, sizeof(int));
            // 把整个窗口当成客户区，消掉系统画的那 1px 边框
            var m = new MARGINS { cxLeftWidth = -1, cxRightWidth = -1, cyTopHeight = -1, cyBottomHeight = -1 };
            DwmExtendFrameIntoClientArea(hwnd, ref m);
        }
        catch { }
    }

    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int value, int size);

    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
    private struct MARGINS { public int cxLeftWidth, cxRightWidth, cyTopHeight, cyBottomHeight; }

    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    private static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd, ref MARGINS margins);

    public void HidePopup()
    {
        _hideTimer.Stop();
        try { AppWindow.Hide(); } catch { }
    }
}




