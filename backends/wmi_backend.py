# -*- coding: utf-8 -*-
r"""笔记本内屏的亮度 —— 走 Windows 系统背光接口 (WMI root\wmi WmiMonitorBrightness), 不是 DDC/CI。

内屏 (eDP) 不回 DDC/CI, 系统设置里的亮度条走的就是这条路。它只有亮度一项:
对外装成只认 VCP 0x10 的 Backend, 上层 (nanwei_core / app) 不用另写一套。

实现两档:
1. pythonnet (clr) + System.Management —— pywebview 在 Windows 上本来就带 pythonnet, 预热后读写十几毫秒,
   拖滑块跟手 (2026-11-22 本机实测: 读 12ms, 写 22ms)。
2. 没有 clr (Win7 Qt 版等) 退到 PowerShell 子进程, 每次约 0.5s, 只保证能用。
\\.\LCD 的 IOCTL_VIDEO_*_DISPLAY_BRIGHTNESS 在新驱动上已经没有 (本机 CreateFile 报 2), 不用。
"""

import subprocess

from .base import Backend, Monitor
from .displays import edid_id_of

OP_BRIGHTNESS = 0x10
_NS = r"root\wmi"
_NO_WINDOW = 0x08000000


class _ClrWmi:
    def __init__(self):
        import clr  # noqa: F401  (pythonnet; 没有就抛 ImportError 让上层退到 PowerShell)
        clr.AddReference("System.Management")
        from System.Management import ManagementObjectSearcher
        from System import Array, Byte, Object, UInt32
        self._S, self._Array, self._Byte, self._Object, self._UInt32 = (
            ManagementObjectSearcher, Array, Byte, Object, UInt32)

    def _query(self, cls):
        return list(self._S(_NS, "SELECT * FROM %s WHERE Active=TRUE" % cls).Get())

    def panels(self):
        return [(str(o["InstanceName"]), int(o["CurrentBrightness"])) for o in self._query("WmiMonitorBrightness")]

    def set(self, instance, value):
        for o in self._query("WmiMonitorBrightnessMethods"):
            if str(o["InstanceName"]) == instance:
                o.InvokeMethod("WmiSetBrightness", self._Array[self._Object]([self._UInt32(0), self._Byte(value)]))
                return True
        return False


class _PsWmi:
    """PowerShell 兜底。脚本只用 ASCII, 不碰控制台代码页。"""

    def _run(self, script):
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, text=True, timeout=15, creationflags=_NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError("系统背光接口调用失败: %s" % (r.stderr or "").strip()[:200])
        return r.stdout

    # Get-WmiObject + 纯文本输出: Win7 自带的 PowerShell 2.0 没有 Get-CimInstance / ConvertTo-Json
    def panels(self):
        out = self._run("Get-WmiObject -Namespace root\\wmi -Class WmiMonitorBrightness | "
                        "Where-Object { $_.Active } | ForEach-Object { $_.InstanceName + '|' + $_.CurrentBrightness }")
        return parse_panels(out)

    def set(self, instance, value):
        inst = instance.replace("'", "")
        self._run("Get-WmiObject -Namespace root\\wmi -Class WmiMonitorBrightnessMethods | "
                  "Where-Object { $_.InstanceName -eq '%s' } | ForEach-Object { [void]$_.WmiSetBrightness(0, %d) }"
                  % (inst, int(value)))
        return True


def parse_panels(text):
    """'DISPLAY\\AUO6DA8\\..._0|90' 一行一块 -> [(InstanceName, 亮度)]; 认不出的行跳过。"""
    out = []
    for line in (text or "").splitlines():
        name, _, cur = line.strip().rpartition("|")
        if name and cur.strip().isdigit():
            out.append((name, int(cur)))
    return out


def _log(msg):
    try:
        import runlog
        runlog.log(msg)
    except Exception:
        pass


def _make_wmi():
    try:
        w = _ClrWmi()
        _log("  内屏背光: 用 .NET System.Management")
        return w
    except Exception as e:
        _log("  内屏背光: .NET 不可用 (%r), 改用 PowerShell" % e)
        return _PsWmi()


class WmiBacklightBackend(Backend):
    """内屏亮度。mon_id = 枚举序号; address = None (不是 I²C)。"""

    name = "wmi"
    address = None

    def __init__(self, wmi=None, **_ignored):
        self._wmi = wmi
        self._inst = []

    def _api(self):
        if self._wmi is None:
            self._wmi = _make_wmi()
        return self._wmi

    def enum_monitors(self):
        try:
            panels = self._api().panels()
        except Exception:
            panels = []         # 台式机 / 没有背光接口: 没有内屏可控, 不算错
        self._inst = [p[0] for p in panels]
        return [Monitor(i, "笔记本内屏") for i in range(len(self._inst))]

    def edid_id(self, mon_id):
        """这块内屏的 EDID ID (如 AUO6DA8), 用来和 displays.list_displays 对上号。"""
        return edid_id_of(self._inst[mon_id]) if 0 <= mon_id < len(self._inst) else ""

    def _instance(self, mon_id):
        if not self._inst:
            self.enum_monitors()
        if mon_id < 0 or mon_id >= len(self._inst):
            raise IndexError("内屏序号 %d 超范围 (共 %d 个)" % (mon_id, len(self._inst)))
        return self._inst[mon_id]

    def get_vcp(self, mon_id, code):
        if code != OP_BRIGHTNESS:
            return None
        inst = self._instance(mon_id)
        for name, cur in self._api().panels():
            if name == inst:
                return cur, 100
        return None

    def set_vcp(self, mon_id, code, value):
        if code != OP_BRIGHTNESS:
            return False
        return bool(self._api().set(self._instance(mon_id), max(0, min(100, int(value)))))

    def read_caps(self, mon_id):
        return None
