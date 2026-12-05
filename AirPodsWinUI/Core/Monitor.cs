using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using Windows.Devices.Bluetooth.Advertisement;
using Windows.Storage.Streams;

namespace AirPodsDesktop.Core;

/// <summary>
/// BLE 被动扫描 + 协议解析 + 型号绑定。全部跑在后台线程，通过 StateChanged 抛给 UI。
/// </summary>
public sealed class Monitor : IDisposable
{
    public event Action<AirPodsState?>? StateChanged;
    public event Action<List<ushort>>? BoundModelsChanged;

    private const double LostAfter = 6.0;      // 秒：超过这么久没包就算「无广播」
    private const double ConfirmSeconds = 5.0; // 秒：即使内容没变也推一次心跳

    private readonly object _lock = new();
    private readonly HashSet<ushort> _bound;
    private readonly Dictionary<ushort, (int Count, DateTime First)> _cand = new();
    private readonly Dictionary<ulong, (short Rssi, DateTime At)> _peers = new();
    private readonly Dictionary<ushort, DateTime> _ignoredLog = new();

    private BluetoothLEAdvertisementWatcher? _watcher;
    private Timer? _timer;
    private AirPodsState? _latest;
    private DateTime _lastSeen = DateTime.MinValue;
    private DateTime _lastBoundSeen = DateTime.MinValue;
    private DateTime _lastPush = DateTime.MinValue;
    private string _lastSig = "";
    private int _packets;
    private DateTime _statsAt = DateTime.Now;
    private bool _disposed;

    public bool IsScanning { get; private set; }
    public string? LastError { get; private set; }
    public bool LinkAlive { get; set; } = true;
    public AirPodsState? Latest => _latest;

    public Monitor(IEnumerable<ushort> boundModels)
    {
        _bound = new HashSet<ushort>(boundModels);
    }

    public IReadOnlyCollection<ushort> BoundModels
    {
        get { lock (_lock) return _bound.ToArray(); }
    }

    public void Start()
    {
        _watcher = new BluetoothLEAdvertisementWatcher
        {
            ScanningMode = BluetoothLEScanningMode.Passive,
        };
        _watcher.Received += OnReceived;
        _watcher.Stopped += (_, e) =>
        {
            if (_disposed) return;
            AppConfig.Log($"扫描停止：{e.Error}");
            IsScanning = false;
            // 蓝牙被关闭/适配器重置时自动重开
            TimerRestart(3000);
        };
        try
        {
            _watcher.Start();
            IsScanning = true;
            AppConfig.Log("scan start（被动）");
        }
        catch (Exception ex)
        {
            LastError = $"扫描失败：{ex.Message}";
            AppConfig.Log($"scan error: {ex.Message}");
        }

        _timer = new Timer(OnTick, null, 500, 500);
    }

    private void TimerRestart(int ms)
    {
        var t = new Timer(_ => Restart(), null, ms, Timeout.Infinite);
        GC.KeepAlive(t);
    }

    public void Restart()
    {
        try
        {
            _watcher?.Stop();
            _watcher = null;
            lock (_lock)
            {
                _latest = null;
                _lastSig = "";
            }
            StateChanged?.Invoke(null);
            Start();
            AppConfig.Log("重新扫描");
        }
        catch (Exception ex)
        {
            AppConfig.Log($"重新扫描失败 {ex.Message}");
        }
    }

    private void OnReceived(BluetoothLEAdvertisementWatcher sender, BluetoothLEAdvertisementReceivedEventArgs args)
    {
        try
        {
            foreach (var md in args.Advertisement.ManufacturerData)
            {
                if (md.CompanyId != Protocol.AppleCompanyId) continue;

                var buffer = md.Data;
                var bytes = new byte[buffer.Length];
                using (var reader = DataReader.FromBuffer(buffer))
                {
                    reader.ReadBytes(bytes);
                }
                if (bytes.Length == 0 || bytes[0] != 0x07) continue;

                var st = Protocol.Parse(bytes);
                if (st is null) continue;

                st.Rssi = args.RawSignalStrengthInDBm;
                st.Address = Mac(args.BluetoothAddress);
                Handle(st);
            }
        }
        catch (Exception ex)
        {
            AppConfig.Log($"包处理异常 {ex.Message}");
        }
    }

    private static string Mac(ulong addr) =>
        string.Join(":", Enumerable.Range(0, 6).Select(i => ((addr >> (8 * (5 - i))) & 0xFF).ToString("X2")));

    private void Handle(AirPodsState st)
    {
        var now = DateTime.Now;
        Interlocked.Increment(ref _packets);

        lock (_lock)
        {
            // ---- 型号门：只认自己的耳机
            bool known = _bound.Contains(st.ModelId);
            bool hasBound = _bound.Count > 0;
            double quietBound = (now - _lastBoundSeen).TotalSeconds;

            if (!known)
            {
                if (hasBound && quietBound <= 10.0)
                {
                    if (!_ignoredLog.TryGetValue(st.ModelId, out var last) || (now - last).TotalSeconds > 300)
                    {
                        _ignoredLog[st.ModelId] = now;
                        AppConfig.Log($"忽略其它型号 0x{st.ModelId:X4} {st.ModelName} rssi={st.Rssi}");
                    }
                    return;
                }

                // 新型号先显示，持续 8 包 / 15 秒才写进绑定表
                if (_cand.TryGetValue(st.ModelId, out var c)) c = (c.Count + 1, c.First);
                else c = (1, now);
                _cand[st.ModelId] = c;

                bool steady = !hasBound || (c.Count >= 8 && (now - c.First).TotalSeconds >= 15);
                if (steady)
                {
                    _bound.Add(st.ModelId);
                    _lastBoundSeen = now;
                    AppConfig.Log($"绑定型号 0x{st.ModelId:X4} {st.ModelName}");
                    var snapshot = _bound.ToList();
                    BoundModelsChanged?.Invoke(snapshot);
                }
            }
            else
            {
                _lastBoundSeen = now;
            }

            // ---- 信号门：附近多台 AirPods 时只认信号最强的一台（10dB 迟滞）
            foreach (var key in _peers.Where(kv => (now - kv.Value.At).TotalSeconds > 10).Select(kv => kv.Key).ToList())
                _peers.Remove(key);
            _peers[ParseMac(st.Address)] = (st.Rssi, now);

            double quietAny = (now - _lastSeen).TotalSeconds;
            var best = _peers.OrderByDescending(kv => kv.Value.Rssi).First();
            if (best.Key != ParseMac(st.Address) && st.Rssi + 10 < best.Value.Rssi && quietAny <= 10.0)
            {
                return;
            }

            _latest = st;
            _lastSeen = now;

            var sig = $"{st.ModelId}|{st.Address}|{st.Left.Battery}|{st.Right.Battery}|{st.Case.Battery}|" +
                      $"{st.Left.InEar}|{st.Right.InEar}|{st.Left.Charging}|{st.Right.Charging}|" +
                      $"{st.Case.LidOpened}|{st.Case.BothInCase}";
            bool push = sig != _lastSig || (now - _lastPush).TotalSeconds >= ConfirmSeconds;
            if (!push) return;

            _lastSig = sig;
            _lastPush = now;
        }

        StateChanged?.Invoke(st);
    }

    private static ulong ParseMac(string mac)
    {
        ulong v = 0;
        foreach (var part in mac.Split(':'))
            v = (v << 8) | Convert.ToByte(part, 16);
        return v;
    }

    private void OnTick(object? _)
    {
        if (_disposed) return;
        try
        {
            var now = DateTime.Now;
            bool lost = false;
            lock (_lock)
            {
                if (_latest is not null && (now - _lastSeen).TotalSeconds > LostAfter)
                {
                    _latest = null;
                    _lastSig = "";
                    lost = true;
                }
            }
            if (lost)
            {
                AppConfig.Log("adv lost（超过 6 秒没有新广播）");
                StateChanged?.Invoke(null);
            }

            if ((now - _statsAt).TotalSeconds >= 60)
            {
                int n = Interlocked.Exchange(ref _packets, 0);
                _statsAt = now;
                var l = _latest;
                AppConfig.Log($"扫描统计：60 秒 {n} 个包，当前{(l is null ? "无广播" : "在线")} " +
                           $"{(l is null ? "-" : l.Address)} rssi={l?.Rssi}");
            }
        }
        catch (Exception ex)
        {
            AppConfig.Log($"tick 异常 {ex.Message}");
        }
    }

    public void Dispose()
    {
        _disposed = true;
        try { _watcher?.Stop(); } catch { }
        _timer?.Dispose();
    }
}
