using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.Win32;
using AirPodsDesktop.Core;

namespace AirPodsDesktop;

public partial class App : Application
{
    public static App Instance { get; private set; } = null!;

    public AppConfig Cfg { get; private set; } = new();
    public MainWindow? Main { get; private set; }
    public bool IsDark => Cfg.Dark switch
    {
        "dark" => true,
        "light" => false,
        _ => SystemDark(),
    };

    private Core.Monitor? _monitor;
    private TrayIcon? _tray;
    private ConnectPopup? _popup;
    private DispatcherQueue _dq = null!;
    private readonly DispatcherTimer _timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private Mutex? _mutex;
    private bool _isFirst = true;

    private AirPodsState? _lastGood;
    private DateTime _lastStateAt = DateTime.MinValue;
    private int? _earCount;
    private int? _wearPending;
    private int _wearPendingCount;
    private bool _pausedByWear;
    private DateTime _pausedAt;
    private bool _silenceChecking;
    private bool _seenFirst;
    private bool _linkAlive = true;
    private DateTime _lastPopupAt = DateTime.MinValue;
    private string _lastSig = "";
    private string _playerHint = "";
    private readonly HashSet<string> _notified = new();

    public App()
    {
        Instance = this;
        InitializeComponent();
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        _mutex = new Mutex(true, "AirPodsDesktop.WinUI.Single", out _isFirst);
        if (!_isFirst)
        {
            // 已经有实例在跑：什么都不做，直接退出
            Exit();
            return;
        }

        _dq = DispatcherQueue.GetForCurrentThread();
        Cfg = AppConfig.Load();
        Cfg.Autostart = AppConfig.AutostartEnabled();

        // 应用级主题：窗口那层系统底色也跟着变，避免无边框窗口露出 2px 白边
        try { RequestedTheme = IsDark ? ApplicationTheme.Dark : ApplicationTheme.Light; } catch { }
        AppConfig.Log("==== 启动（WinUI 3）====");

        BuildWindow();
        BuildTray();

        _monitor = new Core.Monitor(Cfg.BoundModels);
        _monitor.StateChanged += st => _dq.TryEnqueue(() => OnState(st));
        _monitor.BoundModelsChanged += list => _dq.TryEnqueue(() =>
        {
            Cfg.BoundModels = list;
            Cfg.Save();
        });
        _monitor.Start();

        _timer.Tick += (_, _) => OnTick();
        _timer.Start();

        if (!Cfg.WindowOnStart) Main!.AppWindow.Hide();

        var argv = Environment.GetCommandLineArgs();
        if (argv.Any(a => a == "--selftest")) _ = SelfTestAsync();
        if (argv.Any(a => a == "--popup-test")) _ = PopupTestAsync();
    }

    private async Task SelfTestAsync()
    {
        try
        {
            await Task.Delay(2500);
            AppConfig.Log($"自检·会话：{await Media.DescribeAsync()}");
            var name = await Media.DefaultOutputNameAsync();
            AppConfig.Log($"自检·默认输出：{name ?? "无"}");
            int p = await Media.PauseAsync("");
            AppConfig.Log($"自检·暂停 -> {p} 个会话");
            await Task.Delay(1500);
            int r = await Media.PlayAsync("");
            AppConfig.Log($"自检·续播 -> {r} 个会话");
        }
        catch (Exception ex)
        {
            AppConfig.Log($"自检失败 {ex}");
        }
    }

    private async Task PopupTestAsync()
    {
        await Task.Delay(1500);
        var demo = _lastGood ?? DemoState();
        _popup?.ShowFor(demo, IsDark);
    }

    // 自检用假数据，方便在没有耳机广播时验证弹窗外观
    private static AirPodsState DemoState()
    {
        var st = new AirPodsState { ModelId = 0x2024, ModelName = "AirPods Pro (第 2 代 USB-C)", Rssi = -58 };
        st.Left.Battery = 60; st.Left.InEar = true;
        st.Right.Battery = 60; st.Right.InEar = true;
        st.Case.Battery = 85;
        return st;
    }

    private static bool SystemDark()
    {
        try
        {
            using var k = Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
            return k?.GetValue("AppsUseLightTheme") is int v && v == 0;
        }
        catch { return true; }
    }

    // ---------------------------------------------------------------- 窗口 / 托盘
    private void BuildWindow()
    {
        Main = new MainWindow();
        Main.RescanRequested += () => _monitor?.Restart();
        Main.SettingChanged += OnSettingChanged;
        Main.SetSettings(Cfg, Cfg.Autostart, IsDark);
        Main.AppWindow.Closing += (s, e) =>
        {
            // 关闭按钮只收进托盘
            e.Cancel = true;
            Main!.AppWindow.Hide();
        };
        Main.Activate();
    }

    private void BuildTray()
    {
        _popup = new ConnectPopup();
        _tray = new TrayIcon
        {
            MenuProvider = () => new List<(string, string, bool)>
            {
                ("show", "显示窗口", false),
                ("autopause", "自动暂停", Cfg.AutoPause),
                ("lowbat", "低电量提醒", Cfg.LowBatteryNotify),
                ("popup", "连接弹窗", Cfg.ConnectPopup),
                ("-", "", false),
                ("rescan", "重新扫描", false),
                ("btsettings", "蓝牙设置", false),
                ("-", "", false),
                ("exit", "退出", false),
            },
        };
        _tray.Activate += () => _dq.TryEnqueue(ShowWindow);
        _tray.Command += cmd => _dq.TryEnqueue(() => OnTrayCommand(cmd));
        _tray.Show();
    }

    private void ShowWindow()
    {
        if (Main is null) return;
        try
        {
            Main.AppWindow.Show();
            Main.Activate();
            RefreshUI(true);
        }
        catch { }
    }

    private void OnTrayCommand(string cmd)
    {
        switch (cmd)
        {
            case "show": ShowWindow(); break;
            case "autopause": OnSettingChanged("auto_pause", !Cfg.AutoPause); break;
            case "lowbat": OnSettingChanged("low_battery_notify", !Cfg.LowBatteryNotify); break;
            case "popup": OnSettingChanged("connect_popup", !Cfg.ConnectPopup); break;
            case "rescan": _monitor?.Restart(); break;
            case "btsettings":
                try { System.Diagnostics.Process.Start("ms-settings:bluetooth"); } catch { }
                break;
            case "exit":
                AppConfig.Log("退出");
                _tray?.Dispose();
                _monitor?.Dispose();
                Exit();
                break;
        }
    }

    private void OnSettingChanged(string key, bool value)
    {
        switch (key)
        {
            case "auto_pause": Cfg.AutoPause = value; break;
            case "low_battery_notify": Cfg.LowBatteryNotify = value; break;
            case "connect_popup": Cfg.ConnectPopup = value; break;
            case "autostart":
                Cfg.Autostart = value;
                AppConfig.SetAutostart(value);
                break;
            case "dark":
                Cfg.Dark = value ? "dark" : "light";
                break;
        }
        Cfg.Save();
        if (key == "dark")
        {
            Main?.ApplyTheme(IsDark);
            _lastSig = "";
        }
        Main?.SetSettings(Cfg, Cfg.Autostart, IsDark);
        RefreshUI(force: true);
    }

    // ---------------------------------------------------------------- 状态机
    private void OnState(AirPodsState? st)
    {
        if (st is null)
        {
            // 广播消失：不当作摘下。先把挂起的状态落地，再等 4 秒确认。
            if (_wearPending is not null) ApplyWear(_wearPending.Value, true, "广播消失");
            _ = RunSilenceCheckAsync();
            return;
        }

        double gap = _lastStateAt == DateTime.MinValue ? 1e9 : (DateTime.Now - _lastStateAt).TotalSeconds;
        bool first = _lastGood is null;

        _lastStateAt = DateTime.Now;
        _lastGood = st;
        _linkAlive = true;
        _playerHint = "";

        if (st.Case.BothInCase && _earCount is > 0)
            ApplyWear(0, true, "双耳在盒");
        else
            ApplyWear(Protocol.EarCount(st));

        CheckLowBattery(st);

        if (first)
            _seenFirst = true;
        else
            MaybePopup(st, gap);

        RefreshUI();
    }

    private void ApplyWear(int count, bool force = false, string reason = "")
    {
        if (_earCount is null)
        {
            _earCount = count;
            _wearPending = null;
            return;
        }
        if (count == _earCount)
        {
            _wearPending = null;
            _wearPendingCount = 0;
            return;
        }
        if (!force)
        {
            if (_wearPending != count)
            {
                _wearPending = count;
                _wearPendingCount = 1;
                return;
            }
            if (++_wearPendingCount < 2) return;
        }

        int prev = _earCount.Value;
        AppConfig.Log($"ear {prev} -> {count}（{reason}）");
        _earCount = count;
        _wearPending = null;
        _wearPendingCount = 0;

        if (prev > 0 && count == 0) _ = AutoPauseAsync(reason);
        else if (prev == 0 && count > 0) _ = AutoResumeAsync();
    }

    private async Task AutoPauseAsync(string reason)
    {
        if (!Cfg.AutoPause)
        {
            AppConfig.Log("auto_pause 关闭，不动播放");
            return;
        }
        _pausedByWear = true;
        _pausedAt = DateTime.Now;
        AppConfig.Log($"auto_pause -> pause（{reason}）；会话：{await Media.DescribeAsync()}");
        int n = await Media.PauseAsync(_playerHint);
        AppConfig.Log(n > 0
            ? $"auto_pause 完成，暂停了 {n} 个会话"
            : "auto_pause：没有正在播放的会话（播放器未注册 SMTC 时无法控制）");
    }

    private async Task AutoResumeAsync()
    {
        if (!_pausedByWear) return;
        if ((DateTime.Now - _pausedAt).TotalMinutes > 15)
        {
            AppConfig.Log("暂停已超过 15 分钟，不自动续播");
            _pausedByWear = false;
            return;
        }
        int n = await Media.PlayAsync(_playerHint);
        AppConfig.Log($"auto_resume -> play，续播 {n} 个会话");
        _pausedByWear = false;
    }

    private async Task RunSilenceCheckAsync()
    {
        if (_silenceChecking) return;
        _silenceChecking = true;
        try
        {
            await Task.Delay(4000);
            if (_lastGood is not null && (DateTime.Now - _lastStateAt).TotalSeconds < 6)
                return;   // 包回来了，说明只是扫描空档

            var name = await Media.DefaultOutputNameAsync();
            bool alive = Media.LooksLikeAirPods(name);
            _linkAlive = alive;
            AppConfig.Log($"静默检查：默认输出 = {name ?? "无"} -> " +
                          (alive ? "仍是耳机，判定为扫描空档，不暂停" : "已切走"));

            if (!alive && _earCount is > 0)
                ApplyWear(0, true, "断连");

            RefreshUI(force: true);
        }
        finally
        {
            _silenceChecking = false;
        }
    }

    private void MaybePopup(AirPodsState st, double gap)
    {
        if (_popup is null || !Cfg.ConnectPopup) return;
        if (!_seenFirst) return;
        if (gap < 90) return;
        if ((DateTime.Now - _lastPopupAt).TotalSeconds < 30) return;

        _lastPopupAt = DateTime.Now;
        AppConfig.Log($"连接浮层：断开 {gap:0} 秒后重新连上");
        _popup.ShowFor(st, IsDark);
    }

    private void CheckLowBattery(AirPodsState st)
    {
        if (!Cfg.LowBatteryNotify) return;
        Check("left", "左耳", st.Left.Battery);
        Check("right", "右耳", st.Right.Battery);
        Check("case", "充电盒", st.Case.Battery);
    }

    private void Check(string key, string label, double? bat)
    {
        if (bat is null)
        {
            _notified.Remove(key);
            return;
        }
        if (bat <= 20 && _notified.Add(key))
        {
            AppConfig.Log($"低电量提醒：{label} {bat:0}%");
            _tray?.ShowBalloon("AirPods 电量偏低", $"{label} 剩余 {bat:0}%");
        }
    }

    // ---------------------------------------------------------------- 刷新
    private void OnTick()
    {
        if (_lastGood is not null && (DateTime.Now - _lastStateAt).TotalSeconds > 60)
        {
            _lastGood = null;
            _earCount = null;
        }
        if (Main is null) return;
        // 收进托盘时不刷新界面，省掉每秒一次的无谓布局计算
        if (!Main.IsVisibleNow) return;
        RefreshUI();
    }

    private string CurrentMode()
    {
        if (_lastGood is null) return "offline";
        if ((DateTime.Now - _lastStateAt).TotalSeconds < 5) return "live";
        return _linkAlive ? "gap" : "offline";
    }

    private void RefreshUI(bool force = false)
    {
        if (Main is null) return;

        var st = _lastGood;
        var mode = CurrentMode();
        bool live = mode == "live";

        var sig = $"{mode}|{st?.ModelId}|{st?.Address}|{st?.Left.Battery}|{st?.Right.Battery}|" +
                  $"{st?.Case.Battery}|{st?.Left.InEar}|{st?.Right.InEar}|{st?.Case.BothInCase}|" +
                  $"{st?.Case.LidOpened}|{st?.Left.Charging}|{st?.Right.Charging}|{IsDark}|" +
                  $"{_monitor?.IsScanning}|{Cfg.BoundModels.Count}";
        if (!force && sig == _lastSig) return;
        _lastSig = sig;

        Main.Render(st, mode, _monitor?.IsScanning ?? false, Cfg.BoundModels.Count > 0);

        if (st is not null)
        {
            string B(double? v) => v is null ? "—" : $"{v:0}%";
            _tray?.SetTooltip($"{st.ModelName}\n左 {B(st.Left.Battery)}   右 {B(st.Right.Battery)}   盒 {B(st.Case.Battery)}");
        }
        else
        {
            _tray?.SetTooltip("AirPods Desktop\n未连接");
        }
    }
}