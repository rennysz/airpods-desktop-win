using System;
using System.Collections.Generic;
using Microsoft.UI;
using Microsoft.UI.Composition.SystemBackdrops;
using Microsoft.UI.Text;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using AirPodsDesktop.Controls;
using AirPodsDesktop.Core;
using Windows.Graphics;
using Windows.UI;

namespace AirPodsDesktop;

public sealed partial class MainWindow : Window
{
    public event Action? RescanRequested;
    public event Action<string, bool>? SettingChanged;

    public bool IsVisibleNow
    {
        get { try { return AppWindow.IsVisible; } catch { return true; } }
    }

    private readonly RingGauge _gaugeLeft = new("左耳");
    private readonly RingGauge _gaugeRight = new("右耳");
    private readonly RingGauge _gaugeCase = new("充电盒");
    private readonly Dictionary<string, (TextBlock Label, TextBlock Value)> _rows = new();
    private readonly Dictionary<string, SettingsRow> _switches = new();
    private bool _dark = true;

    public MainWindow()
    {
        InitializeComponent();
        Title = "AirPods Desktop";

        TrySetSize(444, 892);
        TryApplyBackdrop();

        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);
        AppTitleBar.Padding = new Thickness(16, 0, 140, 0);

        BuildGauges();
        BuildRows();
        BuildSettings();
        ApplyTheme(App.Instance?.IsDark ?? true);
        UpdateLayoutHeights();
    }

    private void TrySetSize(int w, int h)
    {
        try
        {
            AppWindow.Resize(new SizeInt32(w, h));
            AppWindow.SetIcon(System.IO.Path.Combine(AppContext.BaseDirectory, "Assets", "app.ico"));
        }
        catch { }
    }

    private void TryApplyBackdrop()
    {
        try
        {
            SystemBackdrop = new MicaBackdrop { Kind = MicaKind.BaseAlt };
        }
        catch
        {
            try { SystemBackdrop = new DesktopAcrylicBackdrop(); } catch { }
        }
    }

    private void BuildGauges()
    {
        for (int i = 0; i < 3; i++)
            GaugeRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

        var gauges = new[] { _gaugeLeft, _gaugeRight, _gaugeCase };
        for (int i = 0; i < gauges.Length; i++)
        {
            gauges[i].Margin = new Thickness(6, 0, 6, 0);
            Grid.SetColumn(gauges[i], i);
            GaugeRow.Children.Add(gauges[i]);
        }
    }

    private void BuildRows()
    {
        string[] keys = { "left", "right", "case", "updated" };
        string[] labels = { "左耳", "右耳", "充电盒", "上次更新" };

        for (int i = 0; i < keys.Length; i++)
        {
            if (i > 0) DetailRows.Children.Add(Divider());
            var grid = new Grid { Padding = new Thickness(16, 11, 16, 11) };
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            var label = new TextBlock { Text = labels[i], FontSize = 13 };
            var value = new TextBlock
            {
                Text = "—",
                FontSize = 13,
                HorizontalAlignment = HorizontalAlignment.Right,
                TextAlignment = TextAlignment.Right,
            };
            Grid.SetColumn(label, 0);
            Grid.SetColumn(value, 1);
            grid.Children.Add(label);
            grid.Children.Add(value);
            DetailRows.Children.Add(grid);
            _rows[keys[i]] = (label, value);
        }
    }

    private static Border Divider() => new()
    {
        Height = 1,
        Margin = new Thickness(16, 0, 16, 0),
        Background = (Brush)Application.Current.Resources["DividerStrokeColorDefaultBrush"],
    };

    private void BuildSettings()
    {
        AddSetting("auto_pause", "自动暂停", "摘下耳机暂停，戴回继续", 0);
        AddSetting("low_battery_notify", "低电量提醒", "电量低于 20% 时通知", 1);
        AddSetting("connect_popup", "连接弹窗", "耳机连上时右下角滑出状态卡片", 2);
        AddSetting("autostart", "开机自启", "登录 Windows 后自动在托盘运行", 3);
        AddSetting("dark", "深色模式", "跟随系统外观", 4);
    }

    private void AddSetting(string key, string title, string desc, int index)
    {
        if (index > 0) SettingsRows.Children.Add(Divider());
        var row = new SettingsRow(title, desc);
        row.Toggled += (_, on) => SettingChanged?.Invoke(key, on);
        SettingsRows.Children.Add(row);
        _switches[key] = row;
    }

    private void UpdateLayoutHeights()
    {
        // 让三块卡片在窄窗口里也不会被压扁
        RootGrid.MinWidth = 380;
    }

    public void ApplyTheme(bool dark)
    {
        _dark = dark;
        if (Content is FrameworkElement fe)
            fe.RequestedTheme = dark ? ElementTheme.Dark : ElementTheme.Light;
        RootGrid.Background = dark
            ? new SolidColorBrush(ColorHelper.FromArgb(0, 0, 0, 0))
            : new SolidColorBrush(ColorHelper.FromArgb(0, 0, 0, 0));
        _gaugeLeft.ApplyPalette(dark);
        _gaugeRight.ApplyPalette(dark);
        _gaugeCase.ApplyPalette(dark);
    }

    public void SetSettings(AppConfig cfg, bool autostart, bool dark)
    {
        _switches["auto_pause"].IsOn = cfg.AutoPause;
        _switches["low_battery_notify"].IsOn = cfg.LowBatteryNotify;
        _switches["connect_popup"].IsOn = cfg.ConnectPopup;
        _switches["autostart"].IsOn = autostart;
        _switches["dark"].IsOn = dark;
    }

    /// <summary>mode: live / gap / offline</summary>
    public void Render(AirPodsState? st, string mode, bool scanning, bool bound, string? boundNote = null)
    {
        if (st is null)
        {
            StatusDot.Fill = new SolidColorBrush(ColorHelper.FromArgb(0xFF, 0xF5, 0xA6, 0x23));
            StatusText.Text = scanning ? "未连接" : "扫描已停止";
            DeviceName.Text = "等待设备广播";
            DeviceSub.Text = scanning ? "打开盒盖或戴上耳机" : "点击「重新扫描」";
            _gaugeLeft.SetData(null, "");
            _gaugeRight.SetData(null, "");
            _gaugeCase.SetData(null, "");
            _rows["left"].Value.Text = "无广播";
            _rows["right"].Value.Text = "无广播";
            _rows["case"].Value.Text = "无广播";
            _rows["updated"].Value.Text = "—";
            FootText.Text = scanning ? "正在扫描附近设备…" : "扫描已停止 · 右键托盘图标可退出";
            return;
        }

        bool live = mode == "live";
        bool gap = mode == "gap";

        StatusDot.Fill = new SolidColorBrush(live
            ? ColorHelper.FromArgb(0xFF, 0x2E, 0xCC, 0x71)
            : ColorHelper.FromArgb(0xFF, 0xF5, 0xA6, 0x23));
        StatusText.Text = live ? "已连接" : (gap ? "已连接 · 上次数据" : "无广播");

        DeviceName.Text = st.ModelName;
        DeviceSub.Text = live
            ? $"{st.BroadcastSideText} · 信号 {st.Rssi} dBm · {st.Address}"
            : $"{st.Address} · 最后一包 {st.Updated:HH:mm:ss}";

        string gL, gR, gC;
        if (live)
        {
            gL = st.Left.Charging ? "充电中" : st.Left.InEar ? "佩戴中" : st.Left.Battery is null ? "未广播" : "";
            gR = st.Right.Charging ? "充电中" : st.Right.InEar ? "佩戴中" : st.Right.Battery is null ? "未广播" : "";
            gC = st.Case.Charging ? "充电中" : st.Case.Battery is null ? "未广播" : "";
        }
        else
        {
            gL = gR = gC = "上次数据";
        }

        _gaugeLeft.SetData(st.Left.Battery, gL, st.Left.Battery is <= 20);
        _gaugeRight.SetData(st.Right.Battery, gR, st.Right.Battery is <= 20);
        _gaugeCase.SetData(st.Case.Battery, gC, st.Case.Battery is <= 20);

        string leftTxt, rightTxt, caseTxt;
        if (live)
        {
            leftTxt = st.Left.InEar ? "佩戴中" : st.Left.InCase ? "在充电盒内" : "已取出";
            rightTxt = st.Right.InEar ? "佩戴中" : st.Right.InCase ? "在充电盒内" : "已取出";
            if (st.Case.BothInCase)
                caseTxt = "耳机均在盒内" + (st.Case.LidOpened ? " · 盖子打开" : " · 盖子关闭");
            else if (st.Left.InCase || st.Right.InCase)
                caseTxt = "一侧在盒内" + (st.Case.LidOpened ? " · 盖子打开" : "");
            else
                caseTxt = "耳机不在盒内";
        }
        else
        {
            leftTxt = rightTxt = caseTxt = gap ? "上次数据" : "无广播";
        }

        _rows["left"].Value.Text = leftTxt + (live && st.Left.Charging ? " · 充电中" : "");
        _rows["right"].Value.Text = rightTxt + (live && st.Right.Charging ? " · 充电中" : "");
        _rows["case"].Value.Text = caseTxt + (live && st.Case.Charging ? " · 充电中" : "");
        _rows["updated"].Value.Text = st.Updated.ToString("HH:mm:ss");

        FootText.Text = live
            ? (bound ? "已绑定该耳机 · 其它型号的广播会被忽略" : "未绑定 · 附近其它 AirPods 可能干扰读数")
            : gap
                ? "短暂收不到广播（蓝牙带宽被占用）· 耳机仍连着，稍后自动恢复"
                : "耳机不再广播（收进盒子或已断开）· 打开盒盖即可恢复";
    }

    private void OnRescanClick(object sender, RoutedEventArgs e) => RescanRequested?.Invoke();
}