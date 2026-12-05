# -*- coding: utf-8 -*-
"""
AirPods Desktop for Windows
--------------------------------
参考 AirPodsDesktop (SpriteOvO) 的 Apple 连续互通协议实现：
  - 扫描 BLE 广播中的 Apple 厂商数据（0x004C / 0x07 Proximity Pairing）
  - 解析型号、左右耳/充电盒电量、充电状态、佩戴状态、盒盖状态
  - 托盘常驻 + Fluent 风格窗口 + 摘下自动暂停
依赖：PySide6-Essentials、bleak
"""
import asyncio
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from bleak import BleakScanner
from PySide6.QtCore import (QEasingCurve, QObject, QPoint, QPointF, QPropertyAnimation,
                            QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QIcon, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QMenu, QPushButton, QSizePolicy, QStackedWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

APP_NAME = "AirPods Desktop（Python 版）"
APP_ID = "AirPodsDesktopPy"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_ID)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
BASE_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
SMTC_SCRIPT_CANDIDATES = (
    os.path.join(BASE_DIR, "smtc.ps1"),
    os.path.join(BASE_DIR, "_internal", "smtc.ps1"),
)
DEBUG = os.environ.get("APD_DEBUG") == "1"
DEBUG_LOG = os.path.join(CONFIG_DIR, "debug.log")


_log_writes = 0


def dlog(msg, force=False):
    global _log_writes
    if not DEBUG and not force:
        return
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%m-%d %H:%M:%S ") + str(msg) + "\n")
        _log_writes += 1
        # 每 200 条看一眼大小，超过 512KB 只留最后 500 行，避免日志无限长
        if _log_writes % 200 == 0 and os.path.getsize(DEBUG_LOG) > 512 * 1024:
            with open(DEBUG_LOG, encoding="utf-8", errors="replace") as f:
                tail = f.readlines()[-500:]
            with open(DEBUG_LOG, "w", encoding="utf-8") as f:
                f.writelines(tail)
    except Exception:
        pass

APPLE_VENDOR_ID = 0x004C

MODELS = {
    0x2002: "AirPods (第 1 代)", 0x200F: "AirPods (第 2 代)", 0x2013: "AirPods (第 3 代)",
    0x2019: "AirPods 4", 0x201B: "AirPods 4 (主动降噪)", 0x2030: "AirPods 5", 0x2036: "AirPods 5",
    0x200E: "AirPods Pro", 0x2014: "AirPods Pro (第 2 代)", 0x2024: "AirPods Pro (第 2 代 USB-C)",
    0x2027: "AirPods Pro (第 3 代)", 0x200A: "AirPods Max", 0x201F: "AirPods Max (USB-C)",
    0x202D: "AirPods Max (USB-C)", 0x2003: "Powerbeats 3", 0x2005: "Beats X",
    0x2006: "Beats Solo3", 0x2012: "Beats Fit Pro",
}
SINGLE_BATTERY_MODELS = {0x200A, 0x201F, 0x202D, 0x2003}
NO_EAR_DETECTION_MODELS = {0x2003, 0x2005, 0x2006}

# ------------------------------------------------------------------ 配置
DEFAULT_CFG = {
    "auto_pause": True,
    "low_battery_notify": True,
    "dark": None,            # None 跟随系统
    "autostart": False,
    "window_on_start": True,
    "connect_popup": True,
    "bound_models": [],      # 认过的耳机型号（防止被旁边别人的 AirPods 顶掉）
}


def load_config():
    cfg = dict(DEFAULT_CFG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def system_prefers_dark():
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        return v == 0
    except Exception:
        return True


# ------------------------------------------------------------------ 开机自启
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "AirPodsDesktopPy"


def launch_command():
    """自启命令行：打包后指向 exe，源码运行时指向 pythonw + app.py。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    interp = pyw if os.path.exists(pyw) else sys.executable
    return f'"{interp}" "{os.path.join(BASE_DIR, "app.py")}"'


def autostart_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            v, _ = winreg.QueryValueEx(k, RUN_VALUE)
            return bool(v)
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled):
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            if enabled:
                winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(k, RUN_VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError as e:
        dlog(f"autostart 设置失败 {e!r}")
        return False


# ------------------------------------------------------------------ 协议
@dataclass
class PodState:
    battery: Optional[int] = None
    charging: bool = False
    in_ear: bool = False
    in_case: bool = False


@dataclass
class CaseState:
    battery: Optional[int] = None
    charging: bool = False
    both_in_case: bool = False
    lid_opened: bool = False


@dataclass
class AirPodsState:
    model_id: int = 0
    model_name: str = "AirPods"
    color: int = 0
    left: PodState = field(default_factory=PodState)
    right: PodState = field(default_factory=PodState)
    case: CaseState = field(default_factory=CaseState)
    rssi: int = 0
    address: str = ""
    updated: float = 0.0
    broadcast_side: str = "right"


def parse_advertisement(payload: bytes) -> Optional[AirPodsState]:
    """Apple Proximity Pairing 包，固定 27 字节，字段顺序与 AirPodsDesktop 一致。"""
    if not payload or len(payload) != 27:
        return None
    if payload[0] != 0x07 or payload[1] != 0x19:
        return None

    model_id = payload[3] | (payload[4] << 8)
    flags = payload[5]
    curr_in_ear = bool(flags & (1 << 1))
    both_in_case = bool(flags & (1 << 2))
    anot_in_ear = bool(flags & (1 << 3))
    from_left = bool(flags & (1 << 5))

    bat = payload[6]
    curr_raw = bat & 0x0F
    anot_raw = (bat >> 4) & 0x0F

    bat2 = payload[7]
    case_raw = bat2 & 0x0F
    curr_charging = bool(bat2 & (1 << 4))
    anot_charging = bool(bat2 & (1 << 5))
    case_charging = bool(bat2 & (1 << 6))

    lid_byte = payload[8]
    lid_closed = bool(lid_byte & (1 << 3))
    color = payload[9]

    def pct(v):
        return v * 10 if v <= 10 else None

    left_bat = pct(curr_raw if from_left else anot_raw)
    right_bat = pct(anot_raw if from_left else curr_raw)
    case_bat = pct(case_raw)

    left_charging = curr_charging if from_left else anot_charging
    right_charging = anot_charging if from_left else curr_charging
    left_in_ear = (not left_charging) and (curr_in_ear if from_left else anot_in_ear)
    right_in_ear = (not right_charging) and (anot_in_ear if from_left else curr_in_ear)

    st = AirPodsState(
        model_id=model_id, model_name=MODELS.get(model_id, "AirPods"), color=color,
        left=PodState(left_bat, left_charging, left_in_ear),
        right=PodState(right_bat, right_charging, right_in_ear),
        case=CaseState(case_bat, case_charging, both_in_case, not lid_closed),
        broadcast_side="left" if from_left else "right",
        updated=time.time(),
    )
    st.left.in_case = both_in_case or (left_charging and not left_in_ear)
    st.right.in_case = both_in_case or (right_charging and not right_in_ear)

    if model_id in SINGLE_BATTERY_MODELS:
        head = st.left if st.broadcast_side == "left" else st.right
        if head.battery is None:
            head = st.right if st.broadcast_side == "left" else st.left
        st.left = PodState(head.battery, head.charging, head.in_ear, False)
        st.right = PodState(head.battery, head.charging, head.in_ear, False)
        st.case.battery = None
        st.case.charging = False
    if model_id in NO_EAR_DETECTION_MODELS:
        st.left.in_ear = st.right.in_ear = False
        st.case.both_in_case = False
        st.case.lid_opened = False
    return st


# ------------------------------------------------------------------ 扫描
class Monitor(threading.Thread):
    # 蓝牙适配器被 A2DP 抢带宽时，耳机戴着也会出现几秒到几十秒的广播空档
    # （实测间隔约 30 秒一波），所以「收不到包」不等于「摘下来了」。
    # 这里只负责把界面切成“无广播”，暂停与否交给 App 结合音频输出设备判断。
    LOST_AFTER = float(os.environ.get("APD_LOST_AFTER", "6"))
    # 被动扫描：不主动发 SCAN_REQ，收包量实测基本一样（20 秒 16 vs 17 包），
    # 但省掉了每包一次的射频握手机器，长时间挂后台更省电。
    SCAN_MODE = os.environ.get("APD_SCAN_MODE", "passive")
    # 型号绑定：耳机广播里没有名字、地址还是随机变化的，唯一稳定的标识就是型号 ID。
    # 认过的型号存进配置，之后只接受这些型号的包，别人的 AirPods 顶不进来。
    BIND = os.environ.get("APD_BIND", "1") != "0"

    def __init__(self, on_state, on_bind=None, bound_models=None):
        super().__init__(daemon=True)
        self.on_state = on_state
        self.on_bind = on_bind
        self.bound_models = set(int(x) for x in (bound_models or []))
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._lock = threading.Lock()
        self._latest: Optional[AirPodsState] = None
        self._last_seen = 0.0
        self._scanning = False
        self._error: Optional[str] = None
        self._last_sig = None
        self._last_log_sig = None
        self._last_push = 0.0
        self._adv_count = 0
        self._stats_t0 = time.time()
        # 10 秒内的“信号源”表：随机地址 -> (rssi, 最后出现时间)
        # 附近如果同时有别人的 AirPods，靠 RSSI 迟滞只认信号最强的那个，避免来回跳
        self._peers = {}
        self._ignored_log = {}
        self._cand = {}          # 待确认的新型号：model -> [包数, 首次时间]
        self._last_bound_seen = 0.0

    def stop(self):
        self._stop.set()

    def restart_scan(self):
        self._restart.set()

    def is_scanning(self):
        return self._scanning

    def last_error(self):
        return self._error

    def _on_adv(self, device, adv):
        md = (adv.manufacturer_data or {}).get(APPLE_VENDOR_ID)
        if not md:
            return
        raw = bytes(md)
        if DEBUG and raw[:1] == b"\x07":
            dlog(f"apple 0x07 {device.address} rssi={getattr(adv, 'rssi', '?')} {raw.hex()}")
        st = parse_advertisement(raw)
        if not st:
            return
        st.rssi = adv.rssi
        st.address = device.address
        now = time.time()
        # 型号门：只认「自己的」型号。别人的 AirPods 也会发一模一样的包，
        # 但它们型号不同；只有我们自己的耳机安静了 10 秒以上，才允许认新型号
        # （比如第一次使用，或者耳机放回盒子后改由盒子广播）。
        if self.BIND:
            with self._lock:
                known = st.model_id in self.bound_models
                # 用「已绑定型号」最后一次出现的时间算安静时长，
                # 否则临时显示的别人的耳机会把它自己当成“自己的耳机还在”
                quiet = now - self._last_bound_seen
                has_bound = bool(self.bound_models)
                if known:
                    self._last_bound_seen = now
            if not known:
                if has_bound and quiet <= 10.0:
                    # 邻居的耳机也在一直广播，日志只留每 5 分钟一条，别刷屏
                    if now - self._ignored_log.get(st.model_id, 0) > 300:
                        self._ignored_log[st.model_id] = now
                        dlog(f"忽略其它型号 {st.model_id:#06x} {MODELS.get(st.model_id, 'AirPods')} "
                             f"rssi={adv.rssi}", force=True)
                    return
                # 新型号：先按它显示，但要持续出现（8 包 / 15 秒）才写进绑定表，
                # 免得把路过的人家的耳机永久记下来
                c = self._cand.get(st.model_id)
                if c is None:
                    c = self._cand[st.model_id] = [1, now]
                else:
                    c[0] += 1
                steady = (not has_bound) or (c[0] >= 8 and now - c[1] >= 15.0)
                if steady:
                    with self._lock:
                        self.bound_models.add(st.model_id)
                        self._last_bound_seen = now
                    dlog(f"绑定型号 {st.model_id:#06x} {MODELS.get(st.model_id, 'AirPods')}", force=True)
                    if self.on_bind:
                        try:
                            self.on_bind(sorted(self.bound_models))
                        except Exception:
                            pass
        with self._lock:
            self._adv_count += 1
            keep = {}
            for a, (r, t) in self._peers.items():
                if now - t <= 10.0:
                    keep[a] = (r, t)
            keep[device.address] = (adv.rssi if adv.rssi is not None else -127, now)
            self._peers = keep
            # 附近有多台 Apple 设备时，只认信号最好的那台；当前这台的信号
            # 若在最好信号 10dB 以内就继续用它（迟滞，防止两台来回抢）
            mine = keep.get(device.address, (None, None))[0]
            best = max(keep.items(), key=lambda kv: kv[1][0])
            older = now - self._last_seen
            if (best[0] != device.address and mine is not None
                    and best[1][0] - mine > 10 and older <= 10.0):
                dlog(f"忽略较弱信号源 {device.address} rssi={mine}", force=False)
                return
        push = False
        with self._lock:
            self._latest = st
            self._last_seen = st.updated
            sig = (st.address, st.model_id, st.left.battery, st.right.battery, st.case.battery,
                   st.left.in_ear, st.right.in_ear, st.left.charging, st.right.charging,
                   st.case.lid_opened, st.case.both_in_case)
            if sig != self._last_sig or st.updated - self._last_push >= 5.0:
                self._last_sig = sig
                self._last_push = st.updated
                push = True
        if push:
            if sig != self._last_log_sig:
                self._last_log_sig = sig
                dlog(f"state L-in={st.left.in_ear} R-in={st.right.in_ear} "
                     f"bothCase={st.case.both_in_case} lid={st.case.lid_opened} "
                     f"bat={st.left.battery}/{st.right.battery}/{st.case.battery}", force=True)
            self.on_state(st)

    async def _scan_loop(self):
        while not self._stop.is_set():
            try:
                self._scanning = True
                self._error = None
                dlog("scan start")
                scanner = BleakScanner(detection_callback=self._on_adv, scanning_mode=self.SCAN_MODE)
                await scanner.start()
                while not self._stop.is_set() and not self._restart.is_set():
                    await asyncio.sleep(1.0)
                    with self._lock:
                        if self._latest and (time.time() - self._last_seen > self.LOST_AFTER):
                            self._latest = None
                            self._last_sig = None
                            dlog("adv lost（超过 %.0f 秒没有新广播）" % self.LOST_AFTER, force=True)
                            self.on_state(None)
                    # 每分钟留一行体检日志：证明扫描还活着，也方便看包量与信号
                    if time.time() - self._stats_t0 >= 60.0:
                        with self._lock:
                            n = self._adv_count
                            self._adv_count = 0
                            self._stats_t0 = time.time()
                            live = self._latest is not None
                            addr = self._latest.address if self._latest else "-"
                            rssi = self._latest.rssi if self._latest else None
                        dlog(f"扫描统计：60 秒 {n} 个包，当前{'在线' if live else '无广播'} "
                             f"{addr} rssi={rssi}", force=True)
                self._restart.clear()
                await scanner.stop()
            except Exception as e:  # noqa: BLE001
                self._error = f"扫描失败：{e}"
                dlog(f"scan error: {e!r}")
                self._scanning = False
                self.on_state(None)
                await asyncio.sleep(3)
            finally:
                self._scanning = False

    def run(self):
        try:
            asyncio.run(self._scan_loop())
        except Exception as e:  # noqa: BLE001
            self._error = str(e)


# ------------------------------------------------------------------ 外部能力
def audio_hint():
    try:
        import audio_probe
        return audio_probe.hint_for_player()
    except Exception as e:  # noqa: BLE001
        dlog(f"audio_probe 不可用：{e!r}", force=True)
        return ""


def media_action(action: str, hint: str = "") -> bool:
    """执行播放/暂停。返回 True 表示确实让播放器进入了目标状态。"""
    script = next((p for p in SMTC_SCRIPT_CANDIDATES if os.path.exists(p)), None)
    if script:
        try:
            args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", script, action]
            if hint:
                args += ["-Hint", hint]
            r = subprocess.run(args, capture_output=True, text=True, timeout=15,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out = (r.stdout or "").strip()
            dlog(f"smtc {action} -> {out or '(空)'} rc={r.returncode} "
                 f"err={(r.stderr or '').strip()[:200]}", force=True)
            if out == "none":
                # 有播放器但没注册系统媒体会话（部分本地播放器就是这样），
                # 这里不乱发媒体键，免得把别的程序切起来
                dlog("没有可用的系统媒体会话，本次不动作", force=True)
                return False
            if out:
                parts = out.split("|")
                result = parts[2] if len(parts) > 2 else ""
                after = parts[1] if len(parts) > 1 else ""
                if result == "True":
                    return True
                if result == "skip":          # 本来就是这个状态，没动它
                    return False
                # 明说没成功（result=False）且状态确实没变，才用媒体键兜底
                if action == "pause" and after == "Playing":
                    dlog("smtc pause 无效，退回媒体键", force=True)
                elif action == "play" and after in ("Paused", "Stopped"):
                    dlog("smtc play 无效，退回媒体键", force=True)
                else:
                    return False
        except Exception as e:  # noqa: BLE001
            dlog(f"smtc {action} 失败 {e!r}", force=True)
    vk = 0xB3
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
    return True


def battery_color(v):
    if v is None:
        return QColor("#9a9a9a")
    if v <= 20:
        return QColor("#e05c5c")
    if v <= 45:
        return QColor("#d9a13b")
    return QColor("#3cb371")


def set_dark_titlebar(win, dark):
    try:
        hwnd = int(win.winId())
        val = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


# ------------------------------------------------------------------ 控件
class RingGauge(QWidget):
    def __init__(self, label="", parent=None):
        super().__init__(parent)
        self.label = label
        self.value: Optional[int] = None
        self.sub = ""
        self.setFixedSize(96, 114)

    def set_data(self, value, sub=""):
        self.value = value
        self.sub = sub
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = self.property("dark") or False
        track = QColor("#3d3d3d") if dark else QColor("#e8e8e8")
        text = QColor("#f3f3f3") if dark else QColor("#1a1a1a")
        muted = QColor("#9a9a9a") if dark else QColor("#8d8d8d")

        d = 72
        rect = QRectF((self.width() - d) / 2, 6, d, d)
        pen = QPen(track, 7, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, 0, 360 * 16)
        if self.value is not None and self.value > 0:
            pen.setColor(battery_color(self.value))
            p.setPen(pen)
            p.drawArc(rect, 90 * 16, -int(360 * 16 * self.value / 100))

        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(17)
        f.setBold(True)
        p.setFont(f)
        p.setPen(text)
        txt = f"{self.value}%" if self.value is not None else "—"
        p.drawText(QRectF(rect.x(), rect.y() + 4, rect.width(), rect.height() - 12),
                   Qt.AlignCenter, txt)

        f2 = QFont("Microsoft YaHei UI")
        f2.setPixelSize(11)
        p.setFont(f2)
        p.setPen(QColor("#8a8a8a") if dark else QColor("#5f5f5f"))
        p.drawText(QRectF(0, rect.bottom() + 3, self.width(), 15), Qt.AlignCenter, self.label)

        f3 = QFont("Microsoft YaHei UI")
        f3.setPixelSize(10)
        p.setFont(f3)
        p.setPen(QColor("#9a9a9a") if dark else QColor("#767676"))
        p.drawText(QRectF(0, rect.bottom() + 19, self.width(), 15), Qt.AlignCenter, self.sub)


class ToggleSwitch(QWidget):
    toggled = Signal(bool)

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self._checked = checked
        self.setFixedSize(40, 20)
        self.setCursor(Qt.PointingHandCursor)
        self._dark = True

    def set_dark(self, dark):
        self._dark = dark
        self.update()

    def isChecked(self):
        return self._checked

    def setChecked(self, v):
        if self._checked != v:
            self._checked = v
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._checked:
            bg = QColor("#0067c0") if not self._dark else QColor("#4cc2ff")
        else:
            bg = QColor("#d6d6d6") if not self._dark else QColor("#3d3d3d")
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(0, 0, 40, 20), 10, 10)
        x = 22 if self._checked else 2
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, 2, 16, 16))


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")


# ------------------------------------------------------------------ 连接弹窗
class PopupBattery(QWidget):
    """弹窗里的一格电量：电池图标 + 百分比 + 名称。"""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self._title = title
        self._pct = None
        self._sub = ""
        self.setFixedSize(104, 74)

    def set_data(self, pct, sub=""):
        self._pct = pct
        self._sub = sub
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        # 电池外形
        bw, bh = 44.0, 20.0
        bx = (w - bw) / 2 - 2
        by = 2.0
        col = battery_color(self._pct)
        outline = QColor(255, 255, 255, 70) if self._pct is None else col
        p.setPen(QPen(outline, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 5, 5)
        p.setPen(Qt.NoPen)
        p.setBrush(outline)
        p.drawRoundedRect(QRectF(bx + bw + 1.5, by + 6, 2.6, 8), 1.2, 1.2)
        if self._pct:
            fill_w = (bw - 5) * min(self._pct, 100) / 100.0
            p.setBrush(col)
            p.drawRoundedRect(QRectF(bx + 2.5, by + 2.5, max(fill_w, 2.0), bh - 5), 3, 3)
        # 百分比
        f = QFont(self.font())
        f.setPointSize(15)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        txt = "—" if self._pct is None else f"{self._pct}%"
        p.drawText(QRectF(0, 26, w, 24), Qt.AlignCenter, txt)
        # 名称
        f2 = QFont(self.font())
        f2.setPointSize(9)
        p.setFont(f2)
        p.setPen(QColor(255, 255, 255, 150))
        p.drawText(QRectF(0, 50, w, 20), Qt.AlignCenter, self._sub or self._title)


class ConnectPopup(QWidget):
    """仿 iOS 的连接浮层：无边框圆角卡片，右下角滑入，几秒后自动收起。"""

    W, H = 384, 196
    SHOW_MS = 4200

    def __init__(self, app):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(6, 4, 8, 0)
        top.setSpacing(10)
        self.icon = QLabel()
        self.icon.setFixedSize(46, 46)
        try:
            self.icon.setPixmap(self.app.make_icon().pixmap(QSize(46, 46)))
        except Exception:
            pass
        top.addWidget(self.icon, 0, Qt.AlignTop)

        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = QLabel("AirPods")
        self.title.setStyleSheet("color:#ffffff;font-size:15px;font-weight:600;background:transparent;")
        self.sub = QLabel("已连接")
        self.sub.setTextFormat(Qt.RichText)
        self.sub.setStyleSheet("color:rgba(255,255,255,150);font-size:11px;background:transparent;")
        text.addWidget(self.title)
        text.addWidget(self.sub)
        top.addLayout(text, 1)
        root.addLayout(top)

        row = QHBoxLayout()
        row.setContentsMargins(4, 8, 4, 0)
        row.setSpacing(2)
        self.b_left = PopupBattery("左耳")
        self.b_right = PopupBattery("右耳")
        self.b_case = PopupBattery("充电盒")
        for b in (self.b_left, self.b_right, self.b_case):
            row.addWidget(b, 1)
        root.addLayout(row)
        root.addStretch(1)

        self.foot = QLabel("点击打开完整界面")
        self.foot.setAlignment(Qt.AlignRight)
        self.foot.setStyleSheet("color:rgba(255,255,255,95);font-size:10px;background:transparent;")
        root.addWidget(self.foot)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide_animated)
        self._anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._anim.setDuration(180)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(6, 4, self.width() - 12, self.height() - 12), 26, 26)
        p.fillPath(path, QColor(28, 28, 30, 242))
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        p.drawPath(path)

    def update_state(self, st):
        self.title.setText(st.model_name)
        bits = []
        if st.left.in_ear and st.right.in_ear:
            bits.append("双耳佩戴中")
        elif st.left.in_ear or st.right.in_ear:
            bits.append("单耳佩戴中")
        elif st.case.both_in_case:
            bits.append("耳机均在盒内")
        else:
            bits.append("已连接")
        self.sub.setText('<span style="color:#37c07a">●</span> ' + " · ".join(bits))
        self.b_left.set_data(st.left.battery, "充电中" if st.left.charging else "左耳")
        self.b_right.set_data(st.right.battery, "充电中" if st.right.charging else "右耳")
        self.b_case.set_data(st.case.battery, "充电中" if st.case.charging else "充电盒")

    def show_for(self, st):
        self.update_state(st)
        scr = QApplication.primaryScreen()
        if scr is None:
            return
        area = scr.availableGeometry()
        x = area.right() - self.width() - 18
        end_y = area.bottom() - self.height() - 18
        self.move(x, end_y + 26)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.start()
        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(240)
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._slide.setStartValue(QPoint(x, end_y + 26))
        self._slide.setEndValue(QPoint(x, end_y))
        self._slide.start()
        self._hide_timer.start(self.SHOW_MS)

    def hide_animated(self):
        self._anim.stop()
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(0.0)
        self._anim.finished.connect(self._on_faded)
        self._anim.start()

    def _on_faded(self):
        try:
            self._anim.finished.disconnect(self._on_faded)
        except Exception:
            pass
        if self.windowOpacity() <= 0.05:
            self.hide()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.hide_animated()
            if self.app.win:
                self.app.win.show_window()


# ------------------------------------------------------------------ 主窗口
class Bridge(QObject):
    stateChanged = Signal(object)


class MainWindow(QWidget):
    W, H = 420, 716
    STALE_AFTER = 5.0      # 超过这个秒数没有新广播，就不再声称是“盖子打开”

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._last_state = None
        self._last_sig = None
        self.setWindowTitle(APP_NAME)
        self.setFixedSize(self.W, self.H)
        self.setObjectName("root")
        self._build()
        try:
            self.setWindowIcon(self.app.make_icon())
        except Exception:
            pass

    # ---- 构建
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(12)

        # 头部
        head = QHBoxLayout()
        head.setSpacing(6)
        col = QVBoxLayout()
        col.setSpacing(2)
        title = QLabel("AirPods")
        title.setObjectName("title")
        sub = QLabel("AirPods Desktop · Windows 版")
        sub.setObjectName("sub")
        col.addWidget(title)
        col.addWidget(sub)
        head.addLayout(col)
        head.addStretch(1)
        self.status_dot = QLabel("●")
        self.status_dot.setObjectName("dot")
        self.status_text = QLabel("扫描中")
        self.status_text.setObjectName("sub")
        head.addWidget(self.status_dot)
        head.addWidget(self.status_text)
        root.addLayout(head)

        # 卡片 A：设备 / 电量
        self.cardA = Card()
        la = QVBoxLayout(self.cardA)
        la.setContentsMargins(16, 14, 16, 14)
        la.setSpacing(6)

        self.stackA = QStackedWidget()
        # 已连接页
        page1 = QWidget()
        v1 = QVBoxLayout(page1)
        v1.setContentsMargins(0, 0, 0, 0)
        v1.setSpacing(4)
        top1 = QHBoxLayout()
        colA = QVBoxLayout()
        colA.setSpacing(2)
        self.dev_name = QLabel("AirPods")
        self.dev_name.setObjectName("devname")
        self.dev_sub = QLabel("")
        self.dev_sub.setObjectName("sub")
        colA.addWidget(self.dev_name)
        colA.addWidget(self.dev_sub)
        top1.addLayout(colA)
        top1.addStretch(1)
        rescan = QPushButton("重新扫描")
        rescan.setObjectName("ghost")
        rescan.setCursor(Qt.PointingHandCursor)
        rescan.clicked.connect(lambda: self.app.restart_scan())
        top1.addWidget(rescan, 0, Qt.AlignTop)
        v1.addLayout(top1)

        gauges = QHBoxLayout()
        gauges.setSpacing(0)
        self.g_left = RingGauge("左耳")
        self.g_right = RingGauge("右耳")
        self.g_case = RingGauge("充电盒")
        for g in (self.g_left, self.g_right, self.g_case):
            gauges.addWidget(g, 1)
        v1.addLayout(gauges)
        self.stackA.addWidget(page1)

        # 空状态页
        page2 = QWidget()
        v2 = QVBoxLayout(page2)
        v2.setContentsMargins(0, 4, 0, 0)
        v2.setSpacing(10)
        t2 = QLabel("还没有检测到 AirPods")
        t2.setObjectName("devname")
        h2 = QLabel("把耳机放回充电盒并打开盖子；\n或先在本机「蓝牙和其他设备」里配对一次。")
        h2.setObjectName("sub")
        h2.setWordWrap(True)
        v2.addWidget(t2)
        v2.addWidget(h2)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        b1 = QPushButton("打开蓝牙设置")
        b1.setObjectName("primary")
        b1.setCursor(Qt.PointingHandCursor)
        b1.clicked.connect(lambda: self.app.open_bluetooth_settings())
        b2 = QPushButton("重新扫描")
        b2.setObjectName("ghost")
        b2.setCursor(Qt.PointingHandCursor)
        b2.clicked.connect(lambda: self.app.restart_scan())
        btn_row.addWidget(b1)
        btn_row.addWidget(b2)
        btn_row.addStretch(1)
        v2.addLayout(btn_row)
        self.empty_hint = QLabel("")
        self.empty_hint.setObjectName("hint")
        self.empty_hint.setWordWrap(True)
        v2.addWidget(self.empty_hint)
        v2.addStretch(1)
        self.stackA.addWidget(page2)
        la.addWidget(self.stackA)
        root.addWidget(self.cardA)

        # 卡片 B：状态
        self.cardB = Card()
        lb = QVBoxLayout(self.cardB)
        lb.setContentsMargins(16, 14, 16, 14)
        lb.setSpacing(0)
        self.rows = []
        for i in range(4):
            row = QHBoxLayout()
            row.setContentsMargins(0, 7, 0, 7)
            k = QLabel("")
            k.setObjectName("sub")
            v = QLabel("")
            v.setObjectName("value")
            row.addWidget(k)
            row.addStretch(1)
            row.addWidget(v)
            lb.addLayout(row)
            if i < 3:
                line = QFrame()
                line.setObjectName("line")
                line.setFixedHeight(1)
                lb.addWidget(line)
            self.rows.append((k, v))
        root.addWidget(self.cardB)

        # 卡片 C：开关
        self.cardC = Card()
        lc = QVBoxLayout(self.cardC)
        lc.setContentsMargins(16, 10, 16, 10)
        lc.setSpacing(0)
        self.switches = []
        items = [("自动暂停", "摘下耳机暂停，戴回继续"),
                 ("低电量提醒", "电量低于 20% 时通知"),
                 ("连接弹窗", "耳机连上时右下角弹出状态卡片"),
                 ("开机自启", "登录 Windows 后自动在托盘运行"),
                 ("深色模式", "跟随系统外观")]
        for i, (t, d) in enumerate(items):
            row = QHBoxLayout()
            row.setContentsMargins(0, 6, 0, 6)
            colc = QVBoxLayout()
            colc.setSpacing(1)
            lt = QLabel(t)
            lt.setObjectName("value")
            ld = QLabel(d)
            ld.setObjectName("hint")
            colc.addWidget(lt)
            colc.addWidget(ld)
            row.addLayout(colc)
            row.addStretch(1)
            sw = ToggleSwitch()
            sw.toggled.connect(lambda v, idx=i: self.app.on_switch(idx, v))
            row.addWidget(sw)
            lc.addLayout(row)
            self.switches.append(sw)
        root.addWidget(self.cardC)
        root.addStretch(1)

        self.foot = QLabel("")
        self.foot.setObjectName("hint")
        root.addWidget(self.foot)

        self.frame_widgets = [self.cardA, self.cardB, self.cardC]

    # ---- 主题
    def apply_theme(self):
        dark = self.app.is_dark()
        self.setProperty("dark", dark)
        for w in self.frame_widgets:
            w.setProperty("dark", dark)
        for g in (self.g_left, self.g_right, self.g_case):
            g.setProperty("dark", dark)
        for s in self.switches:
            s.set_dark(dark)
        pal = self.app.palette()
        self.setStyleSheet(f"""
            #root {{ background: {pal['bg']}; }}
            QWidget {{ color: {pal['text']}; font-family: "Microsoft YaHei UI"; font-size: 12px; }}
            QFrame#card {{ background: {pal['card']}; border: 1px solid {pal['border']}; border-radius: 10px; }}
            QLabel#title {{ font-size: 22px; font-weight: 600; }}
            QLabel#sub {{ color: {pal['sub']}; font-size: 10.5px; }}
            QLabel#hint {{ color: {pal['muted']}; font-size: 9.5px; }}
            QLabel#devname {{ font-size: 15px; font-weight: 600; }}
            QLabel#value {{ font-size: 11.5px; }}
            QLabel#dot {{ color: {pal['green']}; font-size: 12px; }}
            QFrame#line {{ background: {pal['border']}; border: 0; }}
            QPushButton#primary {{ background: {pal['accent']}; color: {pal['accent_text']};
                border: none; border-radius: 6px; padding: 6px 14px; font-size: 11px; }}
            QPushButton#primary:hover {{ background: {pal['accent_hover']}; }}
            QPushButton#ghost {{ background: {pal['card']}; color: {pal['text']};
                border: 1px solid {pal['border']}; border-radius: 6px; padding: 6px 12px; font-size: 11px; }}
            QPushButton#ghost:hover {{ background: {pal['hover']}; }}
            QMenu {{ background: {pal['card']}; color: {pal['text']};
                border: 1px solid {pal['border']}; padding: 4px; }}
            QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; }}
            QMenu::item:selected {{ background: {pal['hover']}; }}
        """)
        set_dark_titlebar(self, dark)
        self.update()

    # ---- 刷新
    def _sig(self):
        """用于判断“界面有没有真的需要重画”。"""
        st = self.app.state
        if st is None:
            age = 0 if self.app.link_alive else 999
            base = ("none", bool(self.app.link_alive), self.app.monitor.is_scanning(), age)
        else:
            age = time.time() - st.updated
            # 数据还新鲜时不计时，避免每秒都重画；进入“上次数据”后才按 5 秒刷新一次时钟
            bucket = int(age // 5) if age > 3 else 0
            base = (st.updated, st.address, st.rssi, st.broadcast_side,
                    st.left.battery, st.right.battery, st.case.battery,
                    st.left.charging, st.right.charging, st.case.charging,
                    st.left.in_ear, st.right.in_ear, st.case.both_in_case, st.case.lid_opened, bucket)
        cfg = (bool(self.app.cfg.get("auto_pause")), bool(self.app.cfg.get("low_battery_notify")),
               bool(self.app.cfg.get("connect_popup", True)), bool(getattr(self.app, "autostart", False)),
               self.app.is_dark())
        return (base, cfg)

    def refresh(self, force=False):
        # 内容没变就不重绘：后台每秒一次的定时器不再白跑一遍布局和重绘
        sig = self._sig()
        if not force and sig == self._last_sig:
            return
        self._last_sig = sig

        st = self.app.state
        scanning = self.app.monitor.is_scanning()
        if st is not None:
            self._last_state = st
        shown = st if st is not None else self._last_state
        if st is None:
            mode = "offline"
        elif time.time() - st.updated > self.STALE_AFTER:
            mode = "stale"
        else:
            mode = "live"

        # 广播空档但耳机还在当输出设备：这只是一次扫描抖动，别吓人
        gap_mode = (mode != "live" and shown is not None and getattr(self.app, "link_alive", False))

        if mode == "offline" and shown is None:
            self.status_text.setText("扫描中" if scanning else "未发现设备")
            self.status_dot.setStyleSheet("color: %s;" % ("#d9a13b" if scanning else "#9a9a9a"))
        elif gap_mode:
            self.status_text.setText("已连接")
            self.status_dot.setStyleSheet("color: #37c07a;")
        else:
            self.status_text.setText({"live": "已连接", "stale": "无广播", "offline": "无广播"}[mode])
            self.status_dot.setStyleSheet("color: %s;" % ("#37c07a" if mode == "live" else "#d9a13b"))

        if shown is None:
            self.stackA.setCurrentIndex(1)
            self.cardB.setVisible(False)
            self.empty_hint.setText(self.app.monitor.last_error() or
                                    "提示：AirPods 在盒盖打开、且没有连接手机时才会广播电量。")
            for k, v in self.rows:
                k.setText("")
                v.setText("")
            self.rows[0][0].setText("状态")
            self.rows[0][1].setText("等待设备广播")
            self.foot.setText("正在扫描附近设备…" if scanning else "扫描已停止 · 右键托盘图标可退出")
        else:
            st = shown
            live = mode == "live"
            self.stackA.setCurrentIndex(0)
            self.cardB.setVisible(True)
            self.dev_name.setText(st.model_name)
            side = "左耳广播" if st.broadcast_side == "left" else "右耳广播"
            if live:
                self.dev_sub.setText(f"{side} · 信号 {st.rssi} dBm · {st.address}")
            else:
                self.dev_sub.setText(f"{st.address} · 最后一包 {time.strftime('%H:%M:%S', time.localtime(st.updated))}")
            if live:
                g_l = "充电中" if st.left.charging else ("佩戴中" if st.left.in_ear else
                                                         ("未广播" if st.left.battery is None else ""))
                g_r = "充电中" if st.right.charging else ("佩戴中" if st.right.in_ear else
                                                          ("未广播" if st.right.battery is None else ""))
                g_c = "充电中" if st.case.charging else ("未广播" if st.case.battery is None else "")
            else:
                # 数值是上一包留下的，明确标注一下，避免被当成实时状态
                g_l = g_r = g_c = "上次数据"
            self.g_left.set_data(st.left.battery, g_l)
            self.g_right.set_data(st.right.battery, g_r)
            self.g_case.set_data(st.case.battery, g_c)

            if live:
                left_txt = "佩戴中" if st.left.in_ear else ("在充电盒内" if st.left.in_case else "已取出")
                right_txt = "佩戴中" if st.right.in_ear else ("在充电盒内" if st.right.in_case else "已取出")
                if st.case.both_in_case:
                    case_txt = "耳机均在盒内" + (" · 盖子打开" if st.case.lid_opened else " · 盖子关闭")
                elif st.left.in_case or st.right.in_case:
                    case_txt = "一侧在盒内" + (" · 盖子打开" if st.case.lid_opened else "")
                else:
                    # 盒子本身没有蓝牙，耳机戴在耳朵上时包里那个盒盖位是旧值，
                    # 不能拿来判定“盖子打开”——这里只说实话。
                    case_txt = "耳机不在盒内"
            else:
                # 广播已经停了（多半是收进盒子合盖或走出范围），盒盖状态不能拿旧的糊上去
                left_txt = right_txt = case_txt = ("上次数据" if gap_mode else "无广播")
            values = [
                ("左耳", left_txt + (" · 充电中" if live and st.left.charging else "")),
                ("右耳", right_txt + (" · 充电中" if live and st.right.charging else "")),
                ("充电盒", case_txt + (" · 充电中" if live and st.case.charging else "")),
                ("上次更新", time.strftime("%H:%M:%S", time.localtime(st.updated))),
            ]
            for (k, v), (kk, vv) in zip(self.rows, values):
                k.setText(kk)
                v.setText(vv)
            if live:
                self.foot.setText("已绑定该耳机 · 其它型号的广播会被忽略")
            elif gap_mode:
                self.foot.setText("短暂收不到广播（蓝牙带宽被占用）· 耳机仍连着，稍后自动恢复")
            else:
                self.foot.setText("耳机不再广播（收进盒子或已断开）· 打开盒盖即可恢复")

        self.switches[0].setChecked(bool(self.app.cfg["auto_pause"]))
        self.switches[1].setChecked(bool(self.app.cfg["low_battery_notify"]))
        self.switches[2].setChecked(bool(self.app.cfg.get("connect_popup", True)))
        self.switches[3].setChecked(bool(getattr(self.app, "autostart", False)))
        self.switches[4].setChecked(self.app.is_dark())


# ------------------------------------------------------------------ 应用
class App:
    def __init__(self):
        self.cfg = load_config()
        self.system_dark = system_prefers_dark()
        # 以注册表为准：配置里写着要自启但注册表里没有（换过路径/被清理）就补上
        if self.cfg.get("autostart") and not autostart_enabled():
            set_autostart(True)
        self.autostart = autostart_enabled()
        self.state: Optional[AirPodsState] = None
        self._ear_count: Optional[int] = None
        self._wear_pending: Optional[bool] = None
        self._paused_by_wear = False
        self._paused_at = 0.0
        self._player_hint = ""
        self._last_popup = 0.0
        self._last_state_ts = 0.0
        self._last_model_name = ""
        self.link_alive = True          # 耳机是否仍作为音频输出设备（判断扫描空档用）
        self._silence_checking = False
        self._seen_first_state = False
        self._tray_sig = None
        self._last_link_check = 0.0
        self.popup = None
        self._notified = set()
        self._last_connect_notify = 0.0
        self.bridge = Bridge()
        self.bridge.stateChanged.connect(self._on_state)
        self.monitor = Monitor(self._emit_state, self._on_bind,
                               self.cfg.get("bound_models") or [])
        self.win: Optional[MainWindow] = None
        self.tray: Optional[QSystemTrayIcon] = None
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)
        # 开机自检：把“峰值探测能不能用”写进日志，排查时一眼看到
        self.probe_ok = False
        try:
            import audio_probe
            audio_probe.active_audio_processes()
            self.probe_ok = True
            dlog("音频峰值探测：可用", force=True)
        except Exception as e:  # noqa: BLE001
            dlog(f"音频峰值探测：不可用（{e!r}），将退回按会话状态挑选播放器", force=True)

    # ---- 主题
    def is_dark(self):
        d = self.cfg.get("dark")
        return self.system_dark if d is None else bool(d)

    def palette(self):
        if self.is_dark():
            return dict(bg="#1f1f1f", card="#2a2a2a", border="#3a3a3a", text="#f3f3f3",
                        sub="#a8a8a8", muted="#8a8a8a", accent="#4cc2ff",
                        accent_text="#0b2a3d", accent_hover="#6fceff", hover="#333333",
                        green="#37c07a")
        return dict(bg="#f3f3f3", card="#ffffff", border="#e6e6e6", text="#1a1a1a",
                    sub="#666666", muted="#8d8d8d", accent="#0067c0", accent_text="#ffffff",
                    accent_hover="#005a9e", hover="#f0f0f0", green="#0f7b3f")

    # ---- 状态
    def _emit_state(self, st):
        # 从扫描线程转进 Qt 主线程（信号跨线程是安全的）
        self.bridge.stateChanged.emit(st)

    def _on_bind(self, models):
        """扫描线程认下了新耳机型号：存进配置，下次启动直接只认它们。"""
        try:
            self.cfg["bound_models"] = list(models)
            save_config(self.cfg)
            dlog(f"已绑定型号：{models}", force=True)
        except Exception:
            pass

    def _on_state(self, st):
        prev = self.state
        self.state = st
        if st is None:
            # 广播消失（收进盒子 / 走出范围 / 只是扫描空档）时不能把佩戴状态清空，
            # 否则“摘下-戴回”的边沿就丢了；先把挂起的变化立即生效。
            if self._wear_pending is not None:
                self._apply_wear(self._wear_pending, force=True)
            # 注意：这里不再直接按“摘下”处理。收不到包 ≠ 摘下来了，
            # 真走了会让 Windows 把默认输出切回扬声器，交给 _silence_check 判。
            self._start_silence_check()
        else:
            gap = st.updated - self._last_state_ts if self._last_state_ts else 1e9
            self._last_state_ts = st.updated
            self._last_model_name = st.model_name
            self.link_alive = True
            if st.case.both_in_case and self._ear_count:
                # “双耳在盒”是明确的硬信号，不用等第二包，放回盒子立刻暂停
                self._apply_wear(0, force=True)
            else:
                self._apply_wear(self._compute_worn(st))
            if prev is None and time.time() - self._last_connect_notify > 30:
                self._last_connect_notify = time.time()
                # 有连接浮层时不再弹系统通知，否则两块东西会叠在同一个角落
                if not self.cfg.get("connect_popup", True):
                    self.notify("已连接", f"{st.model_name} 已就绪")
            self._check_low_battery(st)
        self.update_tray()
        if self.win:
            self.win.refresh()
        self._maybe_popup(st, gap if st is not None else 0)

    def _start_silence_check(self):
        """广播刚断：等几秒确认是不是一次扫描空档，再决定要不要暂停。"""
        if self._silence_checking:
            return
        self._silence_checking = True
        threading.Thread(target=self._silence_check, daemon=True).start()

    def _silence_check(self):
        try:
            time.sleep(4.0)
            if self.state is not None:
                return                      # 包回来了，什么都没发生
            alive = True
            try:
                import audio_probe
                model = self._last_model_name
                alive = audio_probe.airpods_output_alive(model)
                dlog(f"静默检查：AirPods 是否仍是默认输出 -> {alive}", force=True)
            except Exception as e:  # noqa: BLE001
                dlog(f"静默检查失败 {e!r}（保守起见不暂停）", force=True)
            self.link_alive = alive
            if alive:
                dlog("判定为扫描空档，保持当前状态，不暂停", force=True)
                return
            if self._ear_count:
                # 耳机确实不在当输出设备了，说明真摘了/收进盒子/走远了
                self._apply_wear(0, force=True, reason="断连")
        finally:
            self._silence_checking = False

    def _maybe_popup(self, st, gap=1e9):
        """只在“真的重新连上”时弹：扫描空档（几秒到几十秒）不弹。"""
        popup = getattr(self, "popup", None)
        if popup is None or st is None:
            return
        if not self.cfg.get("connect_popup", True):
            return
        if not self._seen_first_state:
            # 程序刚启动时耳机本来就连着，这不是“重新连接”，不弹
            self._seen_first_state = True
            return
        # 只有断开了足够久（90 秒以上没有包）才算重新连接；
        # 蓝牙带宽抢占造成的空档一般十几秒，不会走到这里。
        if gap < 90:
            if popup.isVisible():
                popup.update_state(st)
            return
        if time.time() - self._last_popup < 30:
            return
        self._last_popup = time.time()
        dlog(f"连接浮层：断开 {min(gap, 9999):.0f} 秒后重新连上", force=True)
        popup.show_for(st)

    @staticmethod
    def _compute_worn(st):
        """返回“在耳的耳机数量”。0=都没戴，1=单耳，2=双耳。"""
        if st.case.both_in_case:
            return 0
        return int(bool(st.left.in_ear)) + int(bool(st.right.in_ear))

    def _apply_wear(self, count, force=False, reason=""):
        """左右耳会交替广播，单包可能抖动；连续两包一致才切换，消失/断连时强制生效。"""
        if self._ear_count is None:
            self._ear_count = count
            self._wear_pending = None
            return
        if count == self._ear_count:
            self._wear_pending = None
            return
        if not force and self._wear_pending != count:
            self._wear_pending = count
            return
        prev, self._ear_count = self._ear_count, count
        self._wear_pending = None
        tag = f"，{reason}" if reason else ""
        if not self.cfg["auto_pause"]:
            dlog(f"ear {prev} -> {count}（自动暂停已关闭，不动作）{tag}", force=True)
            return
        if count > prev:
            # 有耳机戴回耳朵（0→1、1→2 都算），只有先前是本程序暂停的才继续播放
            if not self._paused_by_wear:
                dlog(f"ear {prev} -> {count}（不是本程序暂停的，不主动播放）{tag}", force=True)
                return
            if self._paused_at and time.time() - self._paused_at > 900:
                # 半小时前摘下的，回来时多半是自己想听别的，别突然放歌
                self._paused_by_wear = False
                dlog(f"ear {prev} -> {count}（暂停已超过 15 分钟，不主动续播）{tag}", force=True)
                return
            self._paused_by_wear = False
            dlog(f"auto_pause -> play（ear {prev}->{count}）{tag}", force=True)
            threading.Thread(target=self._run_media, args=("play",), daemon=True).start()
        else:
            # 摘下（2→1、1→0 都算；iOS 的耳检测也是摘一只就暂停）
            dlog(f"auto_pause -> pause（ear {prev}->{count}）{tag}", force=True)
            threading.Thread(target=self._run_media, args=("pause",), daemon=True).start()

    def _run_media(self, action):
        try:
            hint = self._player_hint
            if action == "pause":
                # 只有在“要暂停”的时候才能问出谁在出声；暂停之后它就安静了
                fresh = audio_hint()
                if fresh:
                    hint = self._player_hint = fresh
                    dlog(f"正在出声的进程：{fresh}", force=True)
            ok = media_action(action, hint)
            if ok and action == "pause":
                self._paused_by_wear = True
                self._paused_at = time.time()
        except Exception as e:  # noqa: BLE001
            dlog(f"media {action} 异常 {e!r}", force=True)

    def _check_low_battery(self, st):
        if not self.cfg["low_battery_notify"]:
            return
        for key, val, label in (("l", st.left.battery, "左耳"),
                                ("r", st.right.battery, "右耳"),
                                ("c", st.case.battery, "充电盒")):
            if val is not None and val <= 20 and key not in self._notified:
                self._notified.add(key)
                self.notify("电量偏低", f"{label}剩余 {val}%")
            elif val is not None and val > 25:
                self._notified.discard(key)

    # ---- 托盘
    def make_icon(self):
        pm = QPixmap(64, 64)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        for cx in (21, 43):
            p.drawEllipse(QRectF(cx - 7, 7, 14, 14))
            p.drawRoundedRect(QRectF(cx - 3, 18, 6, 22), 3, 3)
        st = self.state
        if st is None:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#b0b0b0"), 3))
            p.drawEllipse(QRectF(25, 46, 14, 14))
        else:
            vals = [v for v in (st.case.battery, st.left.battery, st.right.battery) if v is not None]
            val = min(vals) if vals else None
            col = battery_color(val)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(col, 2))
            p.drawRoundedRect(QRectF(12, 48, 40, 11), 3, 3)
            if val:
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(QRectF(14, 50, max(1, 36 * val / 100), 7), 2, 2)
        p.end()
        return QIcon(pm)

    def tooltip(self):
        st = self.state
        if not st:
            return f"{APP_NAME}\n未发现 AirPods"

        def b(v):
            return f"{v}%" if v is not None else "—"
        return f"{st.model_name}\n左 {b(st.left.battery)}   右 {b(st.right.battery)}   盒 {b(st.case.battery)}"

    def build_menu(self):
        m = QMenu()
        a_show = QAction("显示窗口", m)
        a_show.triggered.connect(self.show_window)
        m.addAction(a_show)
        m.addSeparator()

        self.a_pause = QAction("自动暂停", m, checkable=True)
        self.a_pause.setChecked(bool(self.cfg["auto_pause"]))
        self.a_pause.triggered.connect(lambda: self.set_cfg("auto_pause", not self.cfg["auto_pause"]))
        m.addAction(self.a_pause)

        self.a_notify = QAction("低电量提醒", m, checkable=True)
        self.a_notify.setChecked(bool(self.cfg["low_battery_notify"]))
        self.a_notify.triggered.connect(lambda: self.set_cfg("low_battery_notify",
                                                             not self.cfg["low_battery_notify"]))
        m.addAction(self.a_notify)

        self.a_autostart = QAction("开机自启", m, checkable=True)
        self.a_autostart.setChecked(bool(self.autostart))
        self.a_autostart.triggered.connect(lambda: self.toggle_autostart(not self.autostart))
        m.addAction(self.a_autostart)

        self.a_popup = QAction("连接弹窗", m, checkable=True)
        self.a_popup.setChecked(bool(self.cfg.get("connect_popup", True)))
        self.a_popup.triggered.connect(lambda: self.set_cfg("connect_popup",
                                                            not self.cfg.get("connect_popup", True)))
        m.addAction(self.a_popup)

        a_scan = QAction("重新扫描", m)
        a_scan.triggered.connect(self.restart_scan)
        m.addAction(a_scan)

        a_bt = QAction("打开蓝牙设置", m)
        a_bt.triggered.connect(self.open_bluetooth_settings)
        m.addAction(a_bt)
        m.addSeparator()

        a_quit = QAction("退出", m)
        a_quit.triggered.connect(self.quit)
        m.addAction(a_quit)
        return m

    def update_tray(self):
        if not self.tray:
            return
        # 托盘图标 / 提示文字只在真的有变化时重画（原来每收到一包就重绘一次 64x64 图标）
        st = self.state
        if st is None:
            sig = ("none", bool(self.link_alive), bool(self.cfg.get("auto_pause")),
                   bool(self.cfg.get("low_battery_notify")), bool(self.autostart))
        else:
            sig = (st.model_name, st.left.battery, st.right.battery, st.case.battery,
                   st.left.charging, st.right.charging, st.case.charging,
                   st.left.in_ear, st.right.in_ear,
                   bool(self.cfg.get("auto_pause")), bool(self.cfg.get("low_battery_notify")),
                   bool(self.autostart))
        if sig == self._tray_sig:
            return
        self._tray_sig = sig
        self.tray.setIcon(self.make_icon())
        self.tray.setToolTip(self.tooltip())
        if hasattr(self, "a_pause"):
            self.a_pause.setChecked(bool(self.cfg["auto_pause"]))
            self.a_notify.setChecked(bool(self.cfg["low_battery_notify"]))
            if hasattr(self, "a_autostart"):
                self.a_autostart.setChecked(bool(self.autostart))

    def notify(self, title, msg):
        if self.tray and QSystemTrayIcon.supportsMessages():
            self.tray.showMessage(title, msg, QSystemTrayIcon.Information, 4000)

    # ---- 动作
    def set_cfg(self, key, value):
        self.cfg[key] = value
        save_config(self.cfg)
        if self.win:
            self.win.refresh()
        self.update_tray()

    def on_switch(self, idx, value):
        if idx == 0:
            self.set_cfg("auto_pause", value)
        elif idx == 1:
            self.set_cfg("low_battery_notify", value)
        elif idx == 2:
            self.set_cfg("connect_popup", value)
            dlog(f"connect_popup -> {value}（界面开关）")
        elif idx == 3:
            self.toggle_autostart(value)
        else:
            self.set_cfg("dark", value)
            if self.win:
                self.win.apply_theme()

    def toggle_autostart(self, enabled):
        ok = set_autostart(bool(enabled))
        self.autostart = autostart_enabled()
        self.cfg["autostart"] = self.autostart
        save_config(self.cfg)
        dlog(f"autostart -> {self.autostart} (请求 {enabled}，结果 {'成功' if ok else '失败'})")
        if enabled and not self.autostart:
            self.notify("开机自启", "写入注册表失败，可能被安全软件拦截")
        self.update_tray()
        if self.win:
            self.win.refresh()

    def restart_scan(self):
        self.monitor.restart_scan()

    def open_bluetooth_settings(self):
        try:
            os.startfile("ms-settings:bluetooth")
        except Exception:
            os.system("start ms-settings:bluetooth")

    def show_window(self):
        if self.win:
            self.win.show()
            self.win.raise_()
            self.win.activateWindow()

    def quit(self):
        self.monitor.stop()
        if self.tray:
            self.tray.hide()
        self.app.quit()

    # ---- 启动
    def run(self):
        self.win = MainWindow(self)
        self.win.apply_theme()
        self.win.refresh()

        self.tray = QSystemTrayIcon(self.make_icon(), self.app)
        self.tray.setToolTip(self.tooltip())
        self.tray.setContextMenu(self.build_menu())
        self.tray.activated.connect(
            lambda r: self.show_window() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self.tray.show()

        self.popup = ConnectPopup(self)
        self.monitor.start()

        if self.cfg.get("window_on_start", True):
            self.win.show()

        timer = QTimer()
        timer.timeout.connect(self._tick)
        timer.start(1000)
        self._timer = timer

        if getattr(self, "demo", False):
            demo_timer = QTimer()
            demo_timer.timeout.connect(lambda: self._on_state(demo_state()))
            demo_timer.timeout.emit()
            demo_timer.start(2000)
            self._demo_timer = demo_timer

        sys.exit(self.app.exec())

    def _tick(self):
        visible = bool(self.win and self.win.isVisible())
        if visible:
            self.win.refresh()
        # 窗口收起来以后把定时器放慢，后台只保证托盘的实时性
        if getattr(self, "_timer", None) is not None:
            want = 1000 if visible else 3000
            if self._timer.interval() != want:
                self._timer.setInterval(want)
        # 收不到广播时，每 8 秒低成本探一次“耳机还是不是默认音频输出”，
        # 用来区分扫描空档和真的断开；有包的时候完全不查。
        if self.state is None and time.time() - self._last_link_check > 8:
            self._last_link_check = time.time()
            threading.Thread(target=self._refresh_link_alive, daemon=True).start()

    def _refresh_link_alive(self):
        try:
            import audio_probe
            alive = audio_probe.airpods_output_alive(self._last_model_name)
        except Exception:  # noqa: BLE001
            return
        if alive != self.link_alive:
            self.link_alive = alive
            dlog(f"link_alive -> {alive}", force=True)
            self.update_tray()
            if self.win:
                self.win.refresh()


def single_instance():
    k32 = ctypes.windll.kernel32
    k32.SetLastError(0)
    k32.CreateMutexW(None, False, f"Global\\{APP_ID}")
    return k32.GetLastError() != 183


def demo_state():
    """--demo 模式下用于预览界面的假数据（不读取真实设备）。"""
    t = time.time()
    in_ear = int(t / 15) % 2 == 0
    return AirPodsState(
        model_id=0x2014, model_name="AirPods Pro (第 2 代)", color=0,
        left=PodState(80, False, in_ear, False),
        right=PodState(76, False, in_ear, False),
        case=CaseState(62, False, not in_ear, not in_ear),
        rssi=-58, address="5C:4D:9E:4A:F0:BC", updated=t, broadcast_side="left")


if __name__ == "__main__":
    if not single_instance():
        sys.exit(0)
    if "--demo" in sys.argv:
        App.demo = True
    App().run()
