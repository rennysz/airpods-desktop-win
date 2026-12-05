"""判断哪个进程真的在出声。

Windows 的媒体会话列表里经常躺着几个「状态是 Playing、其实早就没声音」的会话
（浏览器遗留标签最常见），只看 SMTC 状态会暂停错对象。这里用 WASAPI 的
音频会话状态 + 峰值电平挑出真正在输出的进程，作为选会话的依据。
"""
import ctypes
import time

try:
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, POINTER
    from ctypes import c_float, c_uint

    class IAudioMeterInformation(comtypes.IUnknown):
        _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetPeakValue",
                      (["out"], POINTER(c_float), "pfPeak")),
            COMMETHOD([], HRESULT, "GetMeteringChannelCount",
                      (["out"], POINTER(c_uint), "pnChannelCount")),
            COMMETHOD([], HRESULT, "GetChannelsPeakValues",
                      (["in"], c_uint, "u32ChannelCount"),
                      (["out"], POINTER(c_float), "afPeakValues")),
            COMMETHOD([], HRESULT, "QueryHardwareSupport",
                      (["out"], POINTER(c_uint), "pdwHardwareSupportMask")),
        ]

    _HAVE_METER = True
except Exception:      # pragma: no cover
    _HAVE_METER = False


def _peak(session):
    if not _HAVE_METER:
        return -1.0
    try:
        meter = session._ctl.QueryInterface(IAudioMeterInformation)
        return float(meter.GetPeakValue())
    except Exception:
        return -1.0


def active_audio_processes():
    """返回 [(进程名, 峰值)]，只保留音频会话处于 Active 的进程。"""
    try:
        from pycaw.pycaw import AudioUtilities
    except Exception:
        return []
    out = []
    try:
        for s in AudioUtilities.GetAllSessions():
            try:
                if s.State != 1:          # 1 = AudioSessionStateActive
                    continue
                p = s.Process
                if p is None:
                    continue
                out.append((p.name().lower(), _peak(s)))
            except Exception:
                continue
    except Exception:
        return []
    return out


def hint_for_player():
    """挑出真正在出声的进程名（去掉 .exe），给 SMTC 选择会话用。"""
    procs = [(n, pk) for n, pk in active_audio_processes() if n not in ("audiodg.exe",)]
    if not procs:
        return ""
    # 有峰值数据就按音量最大的选（静音的遗留标签峰值为 0，会被排到后面）
    procs.sort(key=lambda x: x[1], reverse=True)
    best_name, best_peak = procs[0]
    if best_peak > 0.0005:
        return best_name.replace(".exe", "")
    # 全是静音（比如正在播的其实是极低音量）时退回第一个活跃进程
    return best_name.replace(".exe", "")


_cache = {"t": 0.0, "name": ""}


def _default_output_name(ttl=3.0):
    """当前默认播放设备的友好名，例如「耳机 (Rennys的AirPods Pro - Find My)」。

    带 3 秒缓存：界面刷新很频繁，但默认设备不会一秒一变。
    """
    now = time.time()
    if _cache["name"] and now - _cache["t"] < ttl:
        return _cache["name"]
    try:
        from pycaw.pycaw import AudioUtilities
        sp = AudioUtilities.GetSpeakers()
        name = getattr(sp, "FriendlyName", "") or ""
    except Exception:
        name = ""
    _cache["name"] = name
    _cache["t"] = now
    return name


_AIRPODS_WORDS = ("airpod", "beats", "powerbeats")


def airpods_output_alive(model_name=""):
    """耳机断开（收进合盖的盒子 / 走出范围）时 Windows 会把默认输出切回扬声器。

    用一个便宜的判断区分「真的走了」和「只是蓝牙扫描空档」：扫描空档时耳机
    还是默认输出，音乐照常在响；收进盒子合盖后默认输出会切走。
    返回 True 表示耳机还在作为输出设备（大概率还戴着）。
    """
    name = _default_output_name().lower()
    if not name:
        return True          # 查不到就别乱判，宁可不动
    if any(w in name for w in _AIRPODS_WORDS):
        return True
    if model_name and model_name.lower() in name:
        return True
    return False


if __name__ == "__main__":
    print("active:", active_audio_processes())
    print("hint:", hint_for_player())
    print("output:", _default_output_name())
    print("airpods alive:", airpods_output_alive("AirPods"))