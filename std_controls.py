# -*- coding: utf-8 -*-
"""普通显示器 (戴尔等, 走系统 DDC/CI) 的控件清单: 按它自己报的 capabilities, 支持什么给什么。

VCP 码和取值按 VESA MCCS 2.2a 标准。每个控件给前端一份描述:
  {"op", "name", "kind": range|choice|action, "place": main|tile|more|action, "options"?, "value"?, "confirm"?}
place 决定摆哪儿 (2026-11-22 用户看样品定): main = 右栏常驻滑条, tile = 常驻方块,
more = 收进「更多设置」, action = 「恢复出厂」这类要确认的动作。

故意不给的: 0xD6 电源 (远程关了就开不回来)、0xCC OSD 语言、只读项 (0xC6/0xC8/0xC9/0xDF ...)。
"""
from ddcci_core import parse_caps

# 连续值 (滑条)
RANGES = [
    (0x10, "亮度", "main"), (0x12, "对比度", "main"), (0x62, "音量", "main"),
    (0x87, "锐度", "more"), (0x8A, "饱和度", "more"), (0x90, "色调", "more"),
    (0x16, "红色增益", "more"), (0x18, "绿色增益", "more"), (0x1A, "蓝色增益", "more"),
    (0x6C, "红色黑电平", "more"), (0x6E, "绿色黑电平", "more"), (0x70, "蓝色黑电平", "more"),
]

INPUTS = {
    0x01: "VGA 1", 0x02: "VGA 2", 0x03: "DVI 1", 0x04: "DVI 2", 0x05: "复合视频 1", 0x06: "复合视频 2",
    0x07: "S-Video 1", 0x08: "S-Video 2", 0x09: "调谐器 1", 0x0A: "调谐器 2", 0x0B: "调谐器 3",
    0x0C: "分量 1", 0x0D: "分量 2", 0x0E: "分量 3", 0x0F: "DP 1", 0x10: "DP 2",
    0x11: "HDMI 1", 0x12: "HDMI 2", 0x13: "HDMI 3", 0x14: "HDMI 4", 0x1B: "USB-C", 0x19: "USB-C",
}
COLOR_PRESETS = {
    0x01: "sRGB", 0x02: "原生", 0x03: "4000K", 0x04: "5000K", 0x05: "6500K", 0x06: "7500K",
    0x07: "8200K", 0x08: "9300K", 0x09: "10000K", 0x0A: "11500K", 0x0B: "用户 1", 0x0C: "用户 2", 0x0D: "用户 3",
}
DISPLAY_MODES = {
    0x00: "标准", 0x01: "生产力", 0x02: "混合", 0x03: "电影", 0x04: "用户", 0x05: "游戏", 0x06: "运动",
    0x07: "专业校色", 0x08: "标准(低蓝光)", 0x09: "动态对比", 0x0A: "静态对比",
}
# (op, 名字, 摆放, 取值名表)。caps 列了取值就用 caps 的; 没列 (有的屏只写 "60") 就用整张表。
CHOICES = [
    (0x60, "输入源", "tile", INPUTS),
    (0x14, "色温预设", "tile", COLOR_PRESETS),
    (0xDC, "显示模式", "more", DISPLAY_MODES),
    (0x8D, "静音", "more", {0x01: "静音", 0x02: "有声"}),
]
ACTIONS = [
    (0x04, "恢复出厂", "显示器的亮度、色温、输入源等会回到出厂值。"),
    (0x05, "恢复亮度和对比度", "亮度、对比度回到出厂值。"),
    (0x08, "恢复色彩", "色温、RGB 增益回到出厂值。"),
]
# 读不到能力表时逐个探一下的常用项 (读得到就算支持)
PROBE = [0x10, 0x12, 0x62, 0x60, 0x14]


def build(caps_str, probe=None):
    """capabilities 串 -> 控件清单。caps 读不到时用 probe(op) -> (cur,max)|None 逐个试常用项。"""
    info = parse_caps(caps_str) if caps_str else None
    if info and info["vcp_codes"]:
        codes, values = info["vcp_codes"], info["vcp_values"]
    else:
        codes, values = set(), {}
        for op in PROBE:
            try:
                if probe is not None and probe(op) is not None:
                    codes.add(op)
            except Exception:
                pass
        if not codes:
            codes = {0x10, 0x12}          # 什么都探不到: 至少给亮度/对比度, 和以前一样
    out = []
    for op, name, place in RANGES:
        if op in codes:
            out.append({"op": op, "name": name, "kind": "range", "place": place})
    for op, name, place, table in CHOICES:
        if op not in codes:
            continue
        vals = values.get(op) or sorted(table)
        opts = [{"value": v, "label": table.get(v, "0x%02X" % v)} for v in vals]
        if opts:
            out.append({"op": op, "name": name, "kind": "choice", "place": place, "options": opts})
    for op, name, confirm in ACTIONS:
        if op in codes:
            out.append({"op": op, "name": name, "kind": "action", "place": "action" if op == 0x04 else "more",
                        "value": 1, "confirm": confirm})
    return out


def summary(controls):
    """菜单里那句"能控什么": 能力表 N 项 (亮度对比度也算)。"""
    return "能力表 %d 项" % len(controls)
