using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Threading;

namespace AirPodsDesktop.Core;

/// <summary>
/// 托盘图标：WinUI 3 没有内置托盘，这里直接调 Shell_NotifyIcon（和系统原生程序同一套机制）。
/// 图标 + 菜单跑在独立线程的消息循环里，不占 UI 线程。
/// </summary>
public sealed class TrayIcon : IDisposable
{
    private const int WM_APP = 0x8000;
    private const int WM_TRAY = WM_APP + 1;
    private const int WM_LBUTTONUP = 0x0202;
    private const int WM_RBUTTONUP = 0x0205;
    private const int WM_COMMAND = 0x0111;

    private const uint NIM_ADD = 0, NIM_MODIFY = 1, NIM_DELETE = 2;
    private const uint NIF_MESSAGE = 1, NIF_ICON = 2, NIF_TIP = 4, NIF_INFO = 0x10;
    private const uint MF_STRING = 0, MF_CHECKED = 8, MF_SEPARATOR = 0x800;
    private const uint TPM_RETURNCMD = 0x0100, TPM_RIGHTBUTTON = 0x0002;

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct NOTIFYICONDATAW
    {
        public int cbSize;
        public IntPtr hWnd;
        public uint uID;
        public uint uFlags;
        public uint uCallbackMessage;
        public IntPtr hIcon;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string szTip;
        public uint dwState;
        public uint dwStateMask;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string szInfo;
        public uint uVersion;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string szInfoTitle;
        public uint dwInfoFlags;
        public Guid guidItem;
        public IntPtr hBalloonIcon;
    }

    private delegate IntPtr WndProcDelegate(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateWindowExW(uint exStyle, string cls, string name, uint style,
        int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr inst, IntPtr param);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr DefWindowProcW(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern IntPtr SetWindowLongPtrW(IntPtr hWnd, int index, IntPtr newProc);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern bool DestroyWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern int GetMessageW(out MSG msg, IntPtr hWnd, uint min, uint max);

    [DllImport("user32.dll")]
    private static extern bool TranslateMessage(ref MSG msg);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr DispatchMessageW(ref MSG msg);

    [DllImport("user32.dll")]
    private static extern bool PostMessageW(IntPtr hWnd, uint msg, IntPtr w, IntPtr l);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    private static extern bool GetCursorPos(out POINT p);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr CreatePopupMenu();

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern bool AppendMenuW(IntPtr menu, uint flags, IntPtr id, string text);

    [DllImport("user32.dll")]
    private static extern int TrackPopupMenu(IntPtr menu, uint flags, int x, int y, int reserved,
        IntPtr hWnd, IntPtr rect);

    [DllImport("user32.dll")]
    private static extern bool DestroyMenu(IntPtr menu);

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern bool Shell_NotifyIconW(uint message, ref NOTIFYICONDATAW data);

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern uint ExtractIconExW(string file, int index, out IntPtr large, out IntPtr small, uint count);

    [DllImport("user32.dll")]
    private static extern bool DestroyIcon(IntPtr icon);

    [StructLayout(LayoutKind.Sequential)]
    private struct MSG
    {
        public IntPtr hwnd;
        public uint message;
        public IntPtr wParam;
        public IntPtr lParam;
        public uint time;
        public POINT pt;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct POINT { public int x; public int y; }

    private IntPtr _hwnd;
    private IntPtr _icon;
    private WndProcDelegate? _proc;
    private Thread? _thread;
    private string _tip = "AirPods";
    private bool _disposed;

    /// <summary>左键点击（显示主窗口）。</summary>
    public event Action? Activate;

    /// <summary>菜单命令：show / autopause / lowbat / popup / rescan / btsettings / exit。</summary>
    public event Action<string>? Command;

    /// <summary>右键时由外部提供菜单项（文字、是否打勾、命令 key）。</summary>
    public Func<IReadOnlyList<(string Key, string Label, bool Checked)>>? MenuProvider { get; set; }

    public void Show()
    {
        _thread = new Thread(Run) { IsBackground = true, Name = "tray" };
        _thread.SetApartmentState(ApartmentState.STA);
        _thread.Start();
    }

    private void Run()
    {
        const int GWLP_WNDPROC = -4;
        // 用普通的隐藏窗口（不是 message-only），否则 TrackPopupMenu 弹不出菜单
        _hwnd = CreateWindowExW(0, "STATIC", "AirPodsDesktopTray", 0, 0, 0, 0, 0,
            IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);

        _proc = WndProc;
        SetWindowLongPtrW(_hwnd, GWLP_WNDPROC, Marshal.GetFunctionPointerForDelegate(_proc));

        var exe = Environment.ProcessPath ?? "";
        ExtractIconExW(exe, 0, out _icon, out _, 1);

        var data = new NOTIFYICONDATAW
        {
            cbSize = Marshal.SizeOf<NOTIFYICONDATAW>(),
            hWnd = _hwnd,
            uID = 1,
            uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP,
            uCallbackMessage = WM_TRAY,
            hIcon = _icon,
            szTip = _tip,
        };
        bool ok = Shell_NotifyIconW(NIM_ADD, ref data);
        AppConfig.Log($"托盘图标：{(ok ? "已添加" : "添加失败 err=" + Marshal.GetLastWin32Error())}");
        _data = data;

        while (!_disposed && GetMessageW(out var msg, IntPtr.Zero, 0, 0) > 0)
        {
            TranslateMessage(ref msg);
            DispatchMessageW(ref msg);
        }
    }

    private NOTIFYICONDATAW _data;

    private IntPtr WndProc(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam)
    {
        if (msg == WM_TRAY)
        {
            int mouse = (int)(lParam.ToInt64() & 0xFFFF);
            if (mouse == WM_LBUTTONUP) Activate?.Invoke();
            else if (mouse == WM_RBUTTONUP) ShowMenu();
        }
        else if (msg == WM_COMMAND)
        {
            // 用 TPM_RETURNCMD 时不会走到这里，保留兜底
        }
        return DefWindowProcW(hWnd, msg, wParam, lParam);
    }

    private void ShowMenu()
    {
        var menu = CreatePopupMenu();
        var items = MenuProvider?.Invoke() ?? new List<(string, string, bool)>();
        int id = 1;
        var map = new Dictionary<int, string>();
        foreach (var (key, label, check) in items)
        {
            if (key == "-")
            {
                AppendMenuW(menu, MF_SEPARATOR, IntPtr.Zero, "");
                continue;
            }
            AppendMenuW(menu, MF_STRING | (check ? MF_CHECKED : 0), new IntPtr(id), label);
            map[id] = key;
            id++;
        }

        GetCursorPos(out var pt);
        SetForegroundWindow(_hwnd);
        int picked = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, _hwnd, IntPtr.Zero);
        PostMessageW(_hwnd, 0x0000, IntPtr.Zero, IntPtr.Zero);
        DestroyMenu(menu);

        if (picked > 0 && map.TryGetValue(picked, out var cmd))
            Command?.Invoke(cmd);
    }

    public void SetTooltip(string tip)
    {
        if (_disposed || _hwnd == IntPtr.Zero) return;
        _tip = tip.Length > 120 ? tip[..120] : tip;
        _data.szTip = _tip;
        _data.uFlags = NIF_TIP | NIF_ICON | NIF_MESSAGE;
        Shell_NotifyIconW(NIM_MODIFY, ref _data);
    }

    public void ShowBalloon(string title, string text)
    {
        if (_disposed || _hwnd == IntPtr.Zero) return;
        var data = _data;
        data.uFlags = NIF_INFO | NIF_ICON | NIF_MESSAGE;
        data.szInfoTitle = title;
        data.szInfo = text;
        data.dwInfoFlags = 0x1; // NIIF_INFO
        Shell_NotifyIconW(NIM_MODIFY, ref data);
    }

    public void Dispose()
    {
        _disposed = true;
        try
        {
            if (_hwnd != IntPtr.Zero)
            {
                _data.uFlags = 0;
                Shell_NotifyIconW(NIM_DELETE, ref _data);
                PostMessageW(_hwnd, 0x0012 /*WM_QUIT*/, IntPtr.Zero, IntPtr.Zero);
                DestroyWindow(_hwnd);
            }
            if (_icon != IntPtr.Zero) DestroyIcon(_icon);
        }
        catch { }
    }
}
