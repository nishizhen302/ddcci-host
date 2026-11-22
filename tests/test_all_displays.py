# -*- coding: utf-8 -*-
"""扫到所有连着的显示器 (2026-11-22 用户要求): 能控的给控制路径, 控不了的灰着列出来, 内屏走系统背光。"""
import pytest

from backends import displays
from backends.wmi_backend import WmiBacklightBackend
import nanwei_core as nw

pytest.importorskip("webview")
import app_nanwei


# ---------------------------------------------------------------- 分类
@pytest.mark.parametrize("tech, adapter, want", [
    (0x80000000, "Intel(R) Graphics", ("内置屏", True, False)),
    (11, "Intel(R) Graphics", ("内置屏", True, False)),                       # eDP
    (5, "Intel(R) Graphics", ("HDMI", False, False)),
    (10, "NVIDIA GeForce RTX 4060", ("DP", False, False)),
    (5, "Todesk Virtual Display Adapter", ("HDMI", False, True)),            # 远程软件报成有线也要认出来
    (16, "OrayIddDriver Device", ("USB 显示", False, True)),
    (16, "DisplayLink USB Device", ("USB 显示", False, False)),             # 扩展坞是真显示器
    (17, "", ("虚拟屏", False, True)),
    (0xFFFFFFFF, "", ("其它接口", False, True)),
])
def test_classify(tech, adapter, want):
    assert displays.classify(tech, adapter) == want


def test_edid_id_from_device_path_and_wmi_instance():
    assert displays.edid_id_of(r"\\?\DISPLAY#AUO6DA8#4&143aa654&0&UID8388688#{e6f07b5f}") == "AUO6DA8"
    assert displays.edid_id_of(r"DISPLAY\AUO6DA8\4&143aa654&0&UID8388688_0") == "AUO6DA8"
    assert displays.edid_id_of("") == ""


# ---------------------------------------------------------------- 内屏后端
class _FakeWmi:
    def __init__(self, panels):
        self._p = dict(panels)
        self.sets = []

    def panels(self):
        return list(self._p.items())

    def set(self, inst, v):
        self.sets.append((inst, v))
        self._p[inst] = v
        return True


def test_wmi_backend_only_brightness_and_clamps():
    w = _FakeWmi({r"DISPLAY\AUO6DA8\x_0": 90})
    be = WmiBacklightBackend(wmi=w)
    assert [m.id for m in be.enum_monitors()] == [0]
    assert be.edid_id(0) == "AUO6DA8"
    assert be.get_vcp(0, 0x10) == (90, 100)
    assert be.get_vcp(0, 0x12) is None                  # 没有对比度
    assert be.set_vcp(0, 0x12, 50) is False
    assert be.set_vcp(0, 0x10, 150) is True and w.sets[-1][1] == 100
    assert be.address is None


def test_wmi_backend_no_backlight_is_empty_not_error():
    class Broken:
        def panels(self):
            raise RuntimeError("no WmiMonitorBrightness")
    assert WmiBacklightBackend(wmi=Broken()).enum_monitors() == []


# ---------------------------------------------------------------- 扫描
class _Mon:
    def __init__(self, i, d):
        self.id, self.description = i, d


class _Sys:
    """假 dxva2: (名字, GDI, 应不应答)。"""
    name, address = "dxva2", 0x6E

    def __init__(self, mons):
        self._m = mons

    def enum_monitors(self):
        return [_Mon(i, m[0]) for i, m in enumerate(self._m)]

    def gdi_of(self, i):
        return self._m[i][1]

    def set_vcp(self, i, code, value):
        return bool(self._m[i][2])

    def get_vcp(self, i, code):
        return (50, 100) if self._m[i][2] and code == nw.OP_BRIGHTNESS else None

    def close(self):
        pass


class _Live:
    """假 USB 小板 / 显卡: 只在指定地址上有一台应答的。"""
    def __init__(self, name, slave, hit):
        self.name, self.address, self._hit = name, slave, hit

    def enum_monitors(self):
        return [_Mon(0, self._hit[1])] if self._hit and self._hit[0] == self.address else []

    def get_vcp(self, i, code):
        return (1, 0xFF) if code in (nw.OP_BRIGHTNESS, nw.OP_SW_VERSION) else None

    def close(self):
        pass


def _api(monkeypatch, tmp_path, sys_mons, disp, panels=None, live=None):
    def sel(name, slave=0x5E, **kw):
        if name == "dxva2":
            return _Sys(sys_mons)
        if name == "wmi":
            return WmiBacklightBackend(wmi=_FakeWmi(panels or {}))
        return _Live(name, slave, live if name == "rawusb" else None)
    monkeypatch.setattr(app_nanwei, "select_backend", sel)
    monkeypatch.setattr(app_nanwei, "_list_displays", lambda: disp)
    return app_nanwei.Api(backend_name="rawusb", settings_path=str(tmp_path / "s.json"))


def _d(gdi, name, conn="HDMI", internal=False, virtual=False, edid_id="", adapter="Intel(R) Graphics"):
    return {"gdi": gdi, "name": name, "edid_id": edid_id, "conn": conn, "internal": internal,
            "virtual": virtual, "adapter": adapter, "vendor": displays.gpu_vendor(adapter)}


def test_scan_lists_every_display_with_what_it_can_do(monkeypatch, tmp_path):
    api = _api(monkeypatch, tmp_path,
               sys_mons=[("DELL U2724D", "D1", True), ("LG 27UL850", "D2", False), ("Generic PnP Monitor", "D3", False)],
               disp=[_d("D1", "DELL U2724D", "DP"), _d("D2", "LG 27UL850"),
                     _d("D3", "", "内置屏", internal=True, edid_id="AUO6DA8"),
                     _d("D4", "ToDesk", virtual=True, adapter="Todesk Virtual Display Adapter")],
               panels={r"DISPLAY\AUO6DA8\x_0": 90})
    ts = api.discover_targets()["targets"]
    got = [(t["description"], t["model"], t["controllable"]) for t in ts]
    assert got == [("DELL U2724D", "std", True), ("笔记本内屏", "panel", True), ("LG 27UL850", "none", False)]
    dead = ts[-1]
    assert dead["conn"] == "HDMI" and dead["vendor"] == "intel" and dead["reason"] == "ddc"


def test_internal_panel_without_backlight_is_listed_greyed(monkeypatch, tmp_path):
    api = _api(monkeypatch, tmp_path, sys_mons=[("Generic PnP Monitor", "D1", False)],
               disp=[_d("D1", "", "内置屏", internal=True, edid_id="BOE0900")], panels={})
    ts = api.discover_targets()["targets"]
    assert [(t["description"], t["controllable"], t.get("reason")) for t in ts] == [("笔记本内屏", False, "panel")]


def test_display_controlled_by_usb_board_not_also_listed_dead(monkeypatch, tmp_path):
    """南微机 (0x5E) 经 USB 小板控上了, 系统 DDC/CI 那边打 0x6E 不应答 —— 只留能控的那条。"""
    api = _api(monkeypatch, tmp_path, sys_mons=[("JRD UC1190_DVI", "D1", False)],
               disp=[_d("D1", "JRD UC1190_DVI")], live=(0x5E, "JRD UC1190_DVI"))
    ts = api.discover_targets()["targets"]
    assert [(t["backend"], t["controllable"]) for t in ts] == [("rawusb", True)]


def test_display_without_dxva2_handle_still_listed(monkeypatch, tmp_path):
    api = _api(monkeypatch, tmp_path, sys_mons=[], disp=[_d("D1", "LG 27UL850")])
    ts = api.discover_targets()["targets"]
    assert [(t["description"], t["controllable"]) for t in ts] == [("LG 27UL850", False)]


def test_connect_dead_target_refuses_without_touching_backend(monkeypatch, tmp_path):
    api = _api(monkeypatch, tmp_path, sys_mons=[("LG", "D1", False)], disp=[_d("D1", "LG")])
    t = api.discover_targets()["targets"][0]
    r = api.connect_target(t)
    assert r["ok"] is False and "控制不了" in r["error"]


def test_connect_panel_only_brightness(monkeypatch, tmp_path):
    api = _api(monkeypatch, tmp_path, sys_mons=[], disp=[_d("D1", "", "内置屏", internal=True, edid_id="AUO6DA8")],
               panels={r"DISPLAY\AUO6DA8\x_0": 90})
    t = api.discover_targets()["targets"][0]
    r = api.connect_target(t)
    assert r["ok"] and r["model"] == "panel" and r["address"] is None
    assert r["meta"]["features"]["contrast"] is False and r["meta"]["features"]["keys"] is False
    g = api.get_param(nw.OP_BRIGHTNESS)
    assert g["ok"] and g["current"] == 90 and "系统背光" in g["tx"]
    s = api.set_param(nw.OP_BRIGHTNESS, 40)
    assert s["ok"] and s["tx"].endswith("40")
    assert api.set_param(nw.OP_CONTRAST, 40)["ok"] is False
    assert api.press_key("menu")["ok"] is False


# ---------------------------------------------------------------- 普通显示器: 按能力表给控件
import std_controls

DELL_CAPS = ("(prot(monitor)type(LCD)model(U2724D)cmds(01 02 03 07 0C E3 F3)vcp(02 04 05 08 10 12 "
             "14(01 04 05 06 08 09 0B 0C) 16 18 1A 52 60(0F 11 12 1B) AA(01 02 04) AC AE B2 B6 C6 C8 C9 "
             "D6(01 04 05) DC(00 03 05) DF E0 E1 E2(00 1D 01 02 04 0E 12 14 23 24 27) F0(00 0C) F1 F2 FD)"
             "mccs_ver(2.1)mswhql(1))")


def test_std_controls_from_dell_caps():
    ctl = std_controls.build(DELL_CAPS)
    by = {c["op"]: c for c in ctl}
    assert [c["op"] for c in ctl if c["place"] == "main"] == [0x10, 0x12]          # 这台没音量
    assert [o["label"] for o in by[0x60]["options"]] == ["DP 1", "HDMI 1", "HDMI 2", "USB-C"]
    assert by[0x14]["place"] == "tile" and by[0x14]["options"][0]["label"] == "sRGB"
    assert {c["op"] for c in ctl if c["place"] == "more"} == {0x16, 0x18, 0x1A, 0xDC, 0x05, 0x08}
    assert by[0x04]["kind"] == "action" and by[0x04]["place"] == "action"
    assert 0xD6 not in by                                   # 电源: 远程关了开不回来, 不给
    assert std_controls.summary(ctl) == "能力表 %d 项" % len(ctl)


def test_std_controls_without_caps_probes_common_ones():
    have = {0x10: (50, 100), 0x62: (20, 100)}
    ctl = std_controls.build(None, probe=lambda op: have.get(op))
    assert [(c["op"], c["place"]) for c in ctl] == [(0x10, "main"), (0x62, "main")]
    assert [c["op"] for c in std_controls.build(None, probe=lambda op: None)] == [0x10, 0x12]


def test_unknown_input_value_still_selectable():
    ctl = std_controls.build("vcp(10 60(0F 99))")
    assert [o["label"] for o in ctl[-1]["options"]] == ["DP 1", "0x99"]


class _Dell(_Sys):
    def read_caps(self, i):
        return DELL_CAPS


def test_scan_reads_caps_once_and_connect_uses_them(monkeypatch, tmp_path):
    calls = []

    class Dell(_Dell):
        def read_caps(self, i):
            calls.append(i)
            return DELL_CAPS

    def sel(name, slave=0x5E, **kw):
        if name == "dxva2":
            return Dell([("DELL U2724D", "D1", True)])
        if name == "wmi":
            return WmiBacklightBackend(wmi=_FakeWmi({}))
        return _Live(name, slave, None)
    monkeypatch.setattr(app_nanwei, "select_backend", sel)
    monkeypatch.setattr(app_nanwei, "_list_displays", lambda: [_d("D1", "DELL U2724D", "DP")])
    api = app_nanwei.Api(backend_name="rawusb", settings_path=str(tmp_path / "s.json"))
    t = api.discover_targets()["targets"][0]
    assert t["cap"].startswith("能力表")
    r = api.connect_target(t)
    assert r["ok"] and len(calls) == 1                     # 连接没再读一次能力表
    assert {c["op"] for c in r["meta"]["controls"]} >= {0x10, 0x12, 0x60, 0x14, 0x04}
    assert api.set_param(0x60, 0x11)["ok"] is True


def test_set_failure_is_reported_not_faked(monkeypatch, tmp_path):
    """系统 DDC/CI 写失败 (SetVCPFeature 回 FALSE) 要报错, 不能让界面以为调好了。"""
    api = _api(monkeypatch, tmp_path, sys_mons=[("DELL", "D1", True)], disp=[_d("D1", "DELL")])
    api.connect_target(api.discover_targets()["targets"][0])
    api._be._m[0] = ("DELL", "D1", False)
    r = api.set_param(0x10, 30)
    assert r["ok"] is False and r["error"] == "无应答"


def test_powershell_fallback_output_parsing():
    from backends.wmi_backend import parse_panels
    inst = r"DISPLAY\AUO6DA8\4&143aa654&0&UID8388688_0"
    txt = inst + "|90\r\n\r\nWARNING: something\r\n"
    assert parse_panels(txt) == [(inst, 90)]


def test_choice_vcp_uses_low_byte_only():
    """实机 DELL SE2722H: 读输入源回 0x1111 (高字节乱填), 真值是低字节 0x11 = HDMI 1。"""
    class Be:
        address = 0x6E
        def get_vcp(self, mon, op):
            return {0x60: (0x1111, 0x1212), 0x10: (100, 100)}.get(op)
    dev = nw.MonitorStd(Be(), 0)
    assert dev.get(0x60) == (0x11, 0x12)
    assert dev.get(0x10) == (100, 100)          # 连续值不动
