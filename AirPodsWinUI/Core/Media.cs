using System;
using System.Linq;
using System.Threading.Tasks;
using Windows.Devices.Enumeration;
using Windows.Media.Control;
using Windows.Media.Devices;

namespace AirPodsDesktop.Core;

/// <summary>
/// 媒体控制走系统自带的 SMTC（GSMTC），不再 spawn PowerShell，所以暂停是毫秒级。
/// </summary>
public static class Media
{
    private static GlobalSystemMediaTransportControlsSessionManager? _manager;

    private static async Task<GlobalSystemMediaTransportControlsSessionManager> ManagerAsync()
    {
        return _manager ??= await GlobalSystemMediaTransportControlsSessionManager.RequestAsync();
    }

    public static async Task<string> DescribeAsync()
    {
        try
        {
            var mgr = await ManagerAsync();
            var parts = mgr.GetSessions().Select(s =>
                $"{s.SourceAppUserModelId}:{s.GetPlaybackInfo().PlaybackStatus}");
            return parts.Any() ? string.Join(", ", parts) : "无会话";
        }
        catch (Exception ex)
        {
            return $"读取失败 {ex.Message}";
        }
    }

    /// <summary>暂停所有正在播放的会话；返回被我们暂停成功的会话数。</summary>
    public static async Task<int> PauseAsync(string hint)
    {
        int done = 0;
        try
        {
            var mgr = await ManagerAsync();
            var sessions = mgr.GetSessions();
            foreach (var s in Order(sessions, hint))
            {
                if (s.GetPlaybackInfo().PlaybackStatus != GlobalSystemMediaTransportControlsSessionPlaybackStatus.Playing)
                    continue;
                AppConfig.Log($"smtc pause -> {s.SourceAppUserModelId}");
                if (await s.TryPauseAsync()) done++;
            }
        }
        catch (Exception ex)
        {
            AppConfig.Log($"smtc pause 失败 {ex.Message}");
        }
        return done;
    }

    /// <summary>续播：只挑刚被暂停的那一类会话，避免把别的东西放起来。</summary>
    public static async Task<int> PlayAsync(string hint)
    {
        int done = 0;
        try
        {
            var mgr = await ManagerAsync();
            var sessions = mgr.GetSessions();
            foreach (var s in Order(sessions, hint))
            {
                if (s.GetPlaybackInfo().PlaybackStatus != GlobalSystemMediaTransportControlsSessionPlaybackStatus.Paused)
                    continue;
                AppConfig.Log($"smtc play -> {s.SourceAppUserModelId}");
                if (await s.TryPlayAsync()) done++;
            }
        }
        catch (Exception ex)
        {
            AppConfig.Log($"smtc play 失败 {ex.Message}");
        }
        return done;
    }

    private static System.Collections.Generic.IEnumerable<GlobalSystemMediaTransportControlsSession> Order(
        System.Collections.Generic.IReadOnlyList<GlobalSystemMediaTransportControlsSession> list, string hint)
    {
        if (string.IsNullOrEmpty(hint)) return list;
        return list.OrderByDescending(s =>
            s.SourceAppUserModelId.Contains(hint, StringComparison.OrdinalIgnoreCase) ? 1 : 0);
    }

    /// <summary>当前默认音频输出设备的名字（用来判断耳机是否还是我们在用的输出）。</summary>
    public static async Task<string?> DefaultOutputNameAsync()
    {
        try
        {
            var id = MediaDevice.GetDefaultAudioRenderId(AudioDeviceRole.Default);
            if (string.IsNullOrEmpty(id)) return null;
            var info = await DeviceInformation.CreateFromIdAsync(id);
            return info?.Name;
        }
        catch
        {
            return null;
        }
    }

    public static bool LooksLikeAirPods(string? name)
    {
        if (string.IsNullOrEmpty(name)) return false;
        var n = name.ToLowerInvariant();
        return n.Contains("airpod") || n.Contains("beats") || n.Contains("powerbeats");
    }
}
