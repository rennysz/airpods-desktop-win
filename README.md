# AirPods Desktop for Windows

**Read your AirPods' battery, wear state and case status on Windows — plus auto-pause when you take them out.**
A native desktop app, not a web page. Two editions: **WinUI 3** (recommended) and **Python/Qt** (lighter on RAM).

[English](#english) · [中文](#中文)

![Main window](docs/screenshot-main.png)

---

## English

### What it does

AirPods only expose their state through Apple's Continuity *Proximity Pairing* BLE advertisement — iPhone gets a nice popup, Windows gets nothing. This app listens to that advertisement passively and turns it into a Windows-native UI.

| Feature | Detail |
| --- | --- |
| Battery | Left / right / case, ring gauges, charging state, low-battery notification below 20% |
| Wear state | In ear / out of ear / in case, per side |
| Auto-pause | Take one out → playback pauses; put it back → resumes. Uses Windows SMTC, works with most players |
| Connect toast | iOS-style card slides in at the bottom-right when the earbuds connect, auto-dismisses in 4 s, never steals focus |
| Tray | Lives in the notification area, tooltip shows all three battery levels, right-click for quick toggles |
| Autostart | Optional `HKCU\...\Run` entry, no shortcut, removed cleanly when toggled off |
| Dark / light | Follows system appearance, or force dark |
| Model binding | Remembers your earbuds' model ID and ignores other people's AirPods nearby |
| Single instance | Launching again just brings up the existing window |

### Two editions

| | WinUI 3 | Python / Qt |
| --- | --- | --- |
| Look | Native Fluent, Mica backdrop, WinUI controls | Custom-painted dark Fluent-ish UI |
| Package | `AirPodsDesktop-WinUI-win64.zip` · 96 MB | `AirPodsDesktop-Python-win64.zip` · 39 MB |
| Runtime | Self-contained .NET 8 + Windows App SDK 1.8, nothing to install | Self-contained Python + Qt, nothing to install |
| Idle CPU (one core) | ~1.6 % | ~0.9 % |
| Idle RAM | ~155 MB | ~100 MB (sum of both processes) |
| Config | `%APPDATA%\AirPodsDesktopWin` | `%APPDATA%\AirPodsDesktopPy` |

Both editions are independent: separate config folders, separate autostart entries, separate single-instance mutexes. They can be installed side by side — just don't run both at once, or a single "take out" will pause playback twice.

### Quick start

1. Pair the AirPods with Windows once (**Settings → Bluetooth & devices**), as an audio device.
2. Download the zip of the edition you want, extract it anywhere, run `AirPodsDesktop.exe`.
   The whole folder is the app — `AirPodsDesktop.exe` needs its `_internal` folder next to it.
3. First launch: SmartScreen may warn about an unknown publisher (the binaries are not code-signed). Choose **More info → Run anyway**.
4. Put the earbuds in your ears, or open the case lid. That's when AirPods start advertising battery data.

The tray icon appears immediately. Double-click it for the window, right-click for the menu.

### How it works

**Reading state.** Apple's BLE advertisement carries manufacturer ID `0x004C`, type `0x07`, 27 bytes fixed:

| Bytes | Meaning |
| --- | --- |
| 3–4 | Model ID (little endian) |
| 5 | Status bits: bit1 this side in ear, bit2 both in case, bit3 other side in ear, bit5 broadcasting side |
| 6 | Battery of this side / other side, 4 bits each (0–10, above 10 means unavailable) |
| 7 | Case battery (low nibble) + charging flags (bits 4/5/6) |
| 8 | Lid open/close counter (low 3 bits) and "lid closed" bit |
| 9 | Color |

Both earbuds advertise independently, each with a **random BLE address that changes on every connection**, so the address is useless as an identity. The only stable identifier is the model ID.

**Not pausing by accident.** Losing the advertisement is *not* the same as taking the earbuds out. When audio is playing, the radio is busy and gaps of 6–60 seconds are normal. The app only decides "taken out" when it has hard evidence:

- the in-ear bit in the packet flips to 0, or
- the advertisement is gone **and** Windows' default audio output has already switched away from the AirPods (i.e. they really went into the case or out of range).

A plain gap only changes the UI to *connected · last known data*. Playback is left alone. And only a pause this app performed will be resumed, and only within 15 minutes.

**Model binding.** Your model ID is stored in the config on first sight. After that, other model IDs are ignored outright. A *new* model is only adopted after 10 s of silence from your own earbuds plus 8 consecutive packets over 15 s, so a stranger walking past doesn't get permanently bound. With several Apple devices around, the strongest signal wins, with a 10 dB hysteresis to stop flapping.

**Being a good citizen.** Passive BLE scan (`SCAN_REQ` is never sent), UI redrawn only when the content signature changes, window hidden → no UI work at all, log rolls over at 512 KB.

### Why there is no noise-control switch

Transparency / Adaptive / ANC are driven by Apple's private **AAP protocol over classic Bluetooth L2CAP**, not by the BLE advertisement. Windows user-mode Winsock no longer supports L2CAP `SOCK_SEQPACKET`:

```
socket(AF_BTH, SOCK_SEQPACKET, BTHPROTO_L2CAP) -> OSError 10044 (address family not supported)
socket(AF_BTH, SOCK_STREAM,    BTHPROTO_L2CAP) -> connect: unknown Bluetooth protocol
```

Sending AAP packets requires a kernel-mode filter driver. Tools that do switch noise modes on Windows all ship one. This project deliberately stays "extract and run, no drivers, no system changes", so it only exposes what the advertisement contains. To change modes, use your iPhone or squeeze the stem.

### Build from source

**WinUI 3 edition** — needs the .NET 8 SDK only (no Visual Studio required):

```powershell
cd AirPodsWinUI
dotnet publish -c Release -r win-x64 --self-contained true `
  -p:WindowsAppSDKSelfContained=true -p:PublishReadyToRun=true -o publish
```

**Python edition** — needs Python 3.13 with PySide6, bleak, pycaw, psutil, pyinstaller:

```powershell
cd AirPodsDesktop
python -m PyInstaller AirPodsDesktop.spec --noconfirm
```

### Repository layout

```
AirPodsWinUI/        WinUI 3 edition (C#, .NET 8, Windows App SDK 1.8)
  Core/              BLE monitor, protocol parser, config, SMTC media control, tray
  Controls/          ring gauge, settings row
AirPodsDesktop/      Python edition (PySide6), plus its own README with deep troubleshooting
docs/                screenshots used by this README
ref_*.h, ref_*.cpp   reference protocol headers from Apple's open source releases
```

Config and logs are written to `%APPDATA%\<edition>\config.json` and `debug.log` — the log always records state transitions and media-session results, so it is the first place to look when auto-pause misbehaves.

### Limitations

- Only what the advertisement carries: **no** ANC / transparency, firmware version, or spatial-audio state.
- The case has no radio of its own. When the earbuds are in your ears, the lid bits in the packet are stale, so the app never claims "lid open" — it says *earbuds not in case* instead. Case battery only appears while the lid is open and an earbud is charging inside.
- Closing the lid stops the advertisement entirely; after a few seconds the UI switches to *no broadcast* instead of freezing the last values.
- Auto-pause depends on the player registering a Windows media session. Players that don't fall back to a media key (which is a toggle, not an absolute pause).
- If someone nearby uses the *same model*, the advertisement layer cannot tell them apart — Apple itself relies on cloud pairing for that. Put your earbuds in the case for 5 s, or hit **Rescan**.

### Credits

Inspired by [SpriteOvO/AirPodsDesktop](https://github.com/SpriteOvO/AirPodsDesktop). Protocol layout cross-checked against Apple's open-source Continuity headers (see `ref_*.h`). Not affiliated with Apple; AirPods is a trademark of Apple Inc.

### License

[MIT](LICENSE) © 2026 Rennys Zhuo

---

## 中文

### 这是什么

AirPods 的电量、佩戴、盒盖这些状态，只存在于 Apple「连续互通」的 BLE 广播里 —— iPhone 能弹出漂亮的卡片，Windows 什么都看不到。这个程序被动监听那条广播，把它变成 Windows 原生界面。

**不是网页，是能常驻托盘的桌面程序。** 两个版本：**WinUI 3**（推荐）和 **Python / Qt**（更省内存）。

![连接弹窗](docs/screenshot-popup.png)

### 功能

| 功能 | 说明 |
| --- | --- |
| 电量 | 左耳 / 右耳 / 充电盒环形进度，充电状态，低于 20% 系统通知 |
| 佩戴状态 | 左耳、右耳分别显示在耳 / 已取出 / 在盒内 |
| 自动暂停 | 摘下任意一只暂停，戴回继续（走 Windows SMTC，兼容大多数播放器） |
| 连接弹窗 | 耳机连上时右下角滑出 iOS 风格卡片，4 秒自动收起，不抢焦点 |
| 托盘 | 常驻通知区，悬停显示三路电量，右键直接切开关 |
| 开机自启 | 写 `HKCU\...\Run`，不开快捷方式，关掉即删干净 |
| 深色 / 浅色 | 跟随系统，也可手动锁定深色 |
| 型号绑定 | 记住自己耳机的型号，忽略旁边别人的 AirPods |
| 单实例 | 重复双击只是唤起已有窗口 |

### 两个版本怎么选

| | WinUI 3 | Python / Qt |
| --- | --- | --- |
| 观感 | 原生 Fluent、Mica 背景、标准 WinUI 控件 | 自绘的深色 Fluent 风格 |
| 包体 | 96 MB | 39 MB |
| 运行环境 | 自带 .NET 8 + Windows App SDK 1.8，无需安装 | 自带 Python + Qt，无需安装 |
| 后台 CPU（单核） | 约 1.6% | 约 0.9% |
| 后台内存 | 约 155 MB | 约 100 MB（两个进程合计） |
| 配置目录 | `%APPDATA%\AirPodsDesktopWin` | `%APPDATA%\AirPodsDesktopPy` |

两版完全独立：配置目录、自启注册表项、单实例互斥量都不共用，可以同时装着。但**别同时运行** —— 摘一次耳机会被暂停两次。

### 快速开始

1. 先在 Windows「设置 → 蓝牙和其他设备」里把 AirPods 配对成音频设备（只需一次）。
2. 下载想要的版本，解压到任意目录，双击 `AirPodsDesktop.exe`。整个文件夹就是程序本体，`AirPodsDesktop.exe` 不能单独拎出来。
3. 首次运行 SmartScreen 可能提示「未知发布者」，点「更多信息 → 仍要运行」（本地打包，没有代码签名）。
4. 戴上耳机，或者打开盒盖 —— AirPods 只在这时广播电量包。

托盘图标出现即在工作：双击开窗，右键有菜单。

### 关键实现

**读状态。** Apple 广播的厂商 ID 是 `0x004C`，包类型 `0x07`，固定 27 字节：

- 字节 3–4：型号 ID（小端）
- 字节 5：状态位（bit1 本侧在耳、bit2 双耳在盒、bit3 对侧在耳、bit5 广播侧）
- 字节 6：本侧 / 对侧电量，各 4 bit（0–10，超过 10 视为不可用）
- 字节 7：盒电（低 4 bit）+ 三路充电标志（bit4/5/6）
- 字节 8：盒盖计数（低 3 bit）与「盖子关闭」位
- 字节 9：颜色

左右耳分别广播，而且**蓝牙地址每次连接都会变**，所以地址不能当身份，唯一稳定的是型号 ID。

**不会误暂停。** 收不到广播 ≠ 摘下耳机。放音乐时蓝牙带宽被音频占用，6～60 秒的空档是常态。程序只在两种硬证据下才判定摘下：

- 包里的耳内检测位变成 0；
- 或者广播断了**并且** Windows 的默认音频输出已经从耳机切走（真的收进盒子或走远了）。

纯粹的空档只把界面切成「已连接 · 上次数据」，不动播放。而且只有本程序暂停的才会续播，超过 15 分钟就不再自动续播。

**型号绑定。** 首次识别即记录型号；之后别人的型号一律丢弃。新型号要等你自己的耳机安静 10 秒以上、且连续 8 包 / 15 秒才正式绑定，避免把路人的设备永久认下来。附近多台 Apple 设备时取信号最强的一台，并用 10 dB 迟滞防抖。

**克制地占资源。** 被动扫描（从不发 `SCAN_REQ`）、按内容签名重绘界面、窗口收起后不做任何界面计算、日志 512 KB 滚动。

### 为什么没有降噪 / 通透 / 自适应

这三个模式走 Apple 私有 **AAP 协议 + 经典蓝牙 L2CAP**，跟 BLE 广播不是一条路。Windows 用户态 Winsock 已经不支持 L2CAP 的 `SOCK_SEQPACKET`：

```
socket(AF_BTH, SOCK_SEQPACKET, BTHPROTO_L2CAP) -> OSError 10044（该地址族不支持此套接字类型）
socket(AF_BTH, SOCK_STREAM,    BTHPROTO_L2CAP) -> connect: unknown Bluetooth protocol
```

要发 AAP 包必须装内核过滤驱动，Windows 上能切降噪的工具都是这么干的。本项目坚持「解压即用、不装驱动、不动系统」，所以只做广播能给的功能。想切模式，用 iPhone 控制中心，或者捏一下耳机柄。

### 从源码构建

**WinUI 3 版** —— 只需要 .NET 8 SDK，不用装 Visual Studio：

```powershell
cd AirPodsWinUI
dotnet publish -c Release -r win-x64 --self-contained true `
  -p:WindowsAppSDKSelfContained=true -p:PublishReadyToRun=true -o publish
```

**Python 版** —— 需要 Python 3.13，以及 PySide6、bleak、pycaw、psutil、pyinstaller：

```powershell
cd AirPodsDesktop
python -m PyInstaller AirPodsDesktop.spec --noconfirm
```

### 目录结构

```
AirPodsWinUI/        WinUI 3 版（C# / .NET 8 / Windows App SDK 1.8）
  Core/              BLE 监听、协议解析、配置、SMTC 媒体控制、托盘
  Controls/          环形电量、设置行
AirPodsDesktop/      Python 版（PySide6），附带一份更详细的排障 README
docs/                本文用到的截图
ref_*.h, ref_*.cpp   Apple 开源代码里的协议参考头文件
```

配置与日志在 `%APPDATA%\<版本目录>\config.json`、`debug.log`。日志会记录每次状态跃迁和媒体会话结果，自动暂停出问题时先看它。

### 已知限制

- 只有广播里有的信息：**没有**降噪 / 通透、固件版本、空间音频状态。
- 充电盒自己没有蓝牙。耳机戴在耳朵上时，包里的盒盖位是旧值，所以界面不声称「盖子打开」，而是写「耳机不在盒内」；盒子电量也只在「盒盖开着且有耳机在里面充电」时才广播。
- 合上盒盖后耳机停止广播，几秒后界面切到「无广播」，不会继续挂着过期数据。
- 自动暂停依赖播放器向 Windows 注册媒体会话；没注册的播放器会退化成发送媒体键（那是「切换」语义）。
- 旁边有人用**同款同型号**时，广播层面无法区分（苹果自己也靠云端配对）。把耳机放回盒子 5 秒再戴上，或点「重新扫描」。

### 致谢

受 [SpriteOvO/AirPodsDesktop](https://github.com/SpriteOvO/AirPodsDesktop) 启发。协议字段参照 Apple 开源的 Continuity 头文件（见 `ref_*.h`）。与 Apple 无隶属关系，AirPods 是 Apple Inc. 的商标。

### 许可证

[MIT](LICENSE) © 2026 Rennys Zhuo