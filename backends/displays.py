# -*- coding: utf-8 -*-
r"""列出系统里当前点亮的每一块屏 (不管能不能控), 给扫描用来"能扫到就都显示"。

数据来源 = QueryDisplayConfig (和显卡驱动对账过的那份):
- 接口类型 (outputTechnology): HDMI / DP / 内置屏 / 虚拟屏 ...
- EDID 机型名 + 设备路径里的 EDID ID (如 AUO6DA8, 和 WMI 的 InstanceName 对得上)
- GDI 设备名 (\\.\DISPLAY1): dxva2 的物理显示器靠它对上号
显卡名 (Intel / NVIDIA / ToDesk 虚拟显卡 ...) 来自 EnumDisplayDevices。

远程软件 (ToDesk / 向日葵 / 网易 GameViewer 等) 装的虚拟显示器标 virtual=True, 扫描时直接不列。
任何一步失败都安静返回能拿到的部分 —— 这里只负责"多显示一些信息", 不能拖垮扫描。
"""
import ctypes
import re
from ctypes import wintypes

from .dxva2_backend import (_DC_MODE_INFO, _DC_PATH_INFO, _DC_SOURCE_DEVICE_NAME,
                            _DC_TARGET_DEVICE_NAME, _GET_SOURCE_NAME, _GET_TARGET_NAME,
                            _QDC_ONLY_ACTIVE_PATHS, user32)

# DISPLAYCONFIG_VIDEO_OUTPUT_TECHNOLOGY
_TECH = {
    0: "VGA", 4: "DVI", 5: "HDMI", 6: "内置屏", 10: "DP", 11: "内置屏", 12: "UDI", 13: "内置屏",
    15: "无线投屏", 16: "USB 显示", 17: "虚拟屏", 18: "USB-C DP", 0x80000000: "内置屏",
}
_INTERNAL = {6, 11, 13, 0x80000000}          # LVDS / eDP / UDI 内嵌 / INTERNAL
_VIRTUAL_TECH = {15, 17, 0xFFFFFFFF}         # 无线投屏 / 间接虚拟 / OTHER
# 显卡名命中这些就算虚拟屏 (远程软件的 IddCx 驱动常报成"有线"接口, 只能靠名字认)。
# 注意不能写 "idd"/"usb": DisplayLink 扩展坞也是 IddCx, 那是真显示器。
_VIRTUAL_ADAPTER = re.compile(
    r"virtual|todesk|oray|sunlogin|gameviewer|parsec|sunshine|spacedesk|"
    r"remote display|rdp|mirror|deskreen|splashtop|anydesk|teamviewer|meta.*display", re.I)


class _DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32),
                ("DeviceString", wintypes.WCHAR * 128), ("StateFlags", wintypes.DWORD),
                ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]


def _adapters_by_gdi():
    """{\\\\.\\DISPLAY1: 显卡名}。"""
    out = {}
    try:
        fn = user32.EnumDisplayDevicesW
        fn.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        fn.restype = wintypes.BOOL
        i = 0
        while i < 64:
            dd = _DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(dd)
            if not fn(None, i, ctypes.byref(dd), 0):
                break
            out[dd.DeviceName] = dd.DeviceString
            i += 1
    except Exception:
        pass
    return out


def edid_id_of(path):
    r"""设备路径 / WMI InstanceName 里的 EDID ID: '\\?\DISPLAY#AUO6DA8#...' / 'DISPLAY\AUO6DA8\...' -> 'AUO6DA8'。"""
    m = re.search(r"DISPLAY[#\\]([A-Za-z0-9]{7})[#\\]", path or "")
    return m.group(1).upper() if m else ""


def classify(tech, adapter):
    """(接口名, 内置屏?, 虚拟屏?)。拆出来方便单测。"""
    internal = tech in _INTERNAL
    virtual = (not internal) and (tech in _VIRTUAL_TECH or bool(_VIRTUAL_ADAPTER.search(adapter or "")))
    conn = _TECH.get(tech, "其它接口")
    return conn, internal, virtual


def gpu_vendor(adapter):
    a = (adapter or "").lower()
    if "intel" in a:
        return "intel"
    if "nvidia" in a or "geforce" in a or "quadro" in a or "rtx" in a:
        return "nvidia"
    if "amd" in a or "radeon" in a:
        return "amd"
    return ""


def list_displays():
    """[{gdi, name, edid_id, conn, internal, virtual, adapter, vendor}, ...] 按系统顺序。"""
    out = []
    try:
        npath = wintypes.UINT()
        nmode = wintypes.UINT()
        if user32.GetDisplayConfigBufferSizes(_QDC_ONLY_ACTIVE_PATHS, ctypes.byref(npath), ctypes.byref(nmode)):
            return []
        paths = (_DC_PATH_INFO * npath.value)()
        modes = (_DC_MODE_INFO * nmode.value)()
        if user32.QueryDisplayConfig(_QDC_ONLY_ACTIVE_PATHS, ctypes.byref(npath), paths,
                                     ctypes.byref(nmode), modes, None):
            return []
        adapters = _adapters_by_gdi()
        for p in paths[:npath.value]:
            src = _DC_SOURCE_DEVICE_NAME()
            src.header.type = _GET_SOURCE_NAME
            src.header.size = ctypes.sizeof(src)
            src.header.adapterId = p.sourceInfo.adapterId
            src.header.id = p.sourceInfo.id
            gdi = "" if user32.DisplayConfigGetDeviceInfo(ctypes.byref(src)) else src.viewGdiDeviceName
            tgt = _DC_TARGET_DEVICE_NAME()
            tgt.header.type = _GET_TARGET_NAME
            tgt.header.size = ctypes.sizeof(tgt)
            tgt.header.adapterId = p.targetInfo.adapterId
            tgt.header.id = p.targetInfo.id
            ok = not user32.DisplayConfigGetDeviceInfo(ctypes.byref(tgt))
            tech = p.targetInfo.outputTechnology & 0xFFFFFFFF
            adapter = adapters.get(gdi, "")
            conn, internal, virtual = classify(tech, adapter)
            edid_id = edid_id_of(tgt.monitorDevicePath) if ok else ""
            name = (tgt.monitorFriendlyDeviceName.strip() if ok else "") or ""
            out.append({"gdi": gdi, "name": name, "edid_id": edid_id, "conn": conn,
                        "internal": internal, "virtual": virtual, "adapter": adapter,
                        "vendor": gpu_vendor(adapter)})
    except Exception:
        return out
    return out
