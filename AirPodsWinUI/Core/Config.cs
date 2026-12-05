using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json;
using Microsoft.Win32;

namespace AirPodsDesktop.Core;

public sealed class AppConfig
{
    public const string RunKeyPath = @"Software\Microsoft\Windows\CurrentVersion\Run";
    public const string RunValueName = "AirPodsDesktop";

    public static string Dir { get; } = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "AirPodsDesktopWin");

    public static string ConfigPath => Path.Combine(Dir, "config.json");
    public static string LogPath => Path.Combine(Dir, "debug.log");

    public bool AutoPause { get; set; } = true;
    public bool LowBatteryNotify { get; set; } = true;
    public string? Dark { get; set; } = "dark";     // "dark" / "light" / null(跟随系统)
    public bool Autostart { get; set; }
    public bool WindowOnStart { get; set; } = true;
    public bool ConnectPopup { get; set; } = true;
    public List<ushort> BoundModels { get; set; } = new();

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };

    public static AppConfig Load()
    {
        try
        {
            if (File.Exists(ConfigPath))
            {
                var cfg = JsonSerializer.Deserialize<AppConfig>(File.ReadAllText(ConfigPath), JsonOpts);
                if (cfg is not null) return cfg;
            }
        }
        catch { /* 配置坏了就用默认值 */ }
        return new AppConfig();
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(Dir);
            File.WriteAllText(ConfigPath, JsonSerializer.Serialize(this, JsonOpts));
        }
        catch { /* 忽略 */ }
    }

    public static bool AutostartEnabled()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(RunKeyPath);
            return key?.GetValue(RunValueName) is string s && s.Length > 0;
        }
        catch { return false; }
    }

    public static void SetAutostart(bool on)
    {
        try
        {
            using var key = Registry.CurrentUser.CreateSubKey(RunKeyPath);
            if (on)
            {
                var exe = Environment.ProcessPath ?? "";
                key.SetValue(RunValueName, $"\"{exe}\" --tray");
            }
            else
            {
                key.DeleteValue(RunValueName, false);
            }
        }
        catch { /* 忽略 */ }
    }

    public static void Log(string msg, bool force = false)
    {
        try
        {
            Directory.CreateDirectory(Dir);
            var fi = new FileInfo(LogPath);
            if (fi.Exists && fi.Length > 512 * 1024)
            {
                var lines = File.ReadAllLines(LogPath);
                File.WriteAllLines(LogPath, lines[^Math.Min(500, lines.Length)..]);
            }
            File.AppendAllText(LogPath, $"{DateTime.Now:MM-dd HH:mm:ss} {msg}{Environment.NewLine}");
        }
        catch { /* 忽略 */ }
    }
}