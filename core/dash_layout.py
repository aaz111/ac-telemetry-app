"""仪表布局模型（2026-12-20 新增）—— 纯数据 / 校验层，不依赖 Qt。

两个仪表（F1 / GT）的「预设」由**格子**列表描述（路径：DEFAULT_PRESETS）：
每个格子 = 一个显示组件（kind）+ 设计坐标 x/y/w/h（359×239）+ 内容源 source +
文字颜色 fg / 格子底色 bg / 次色 fg2 / 边框颜色 border / 字号 size、title_size。

- DASH_DATA_FIELDS       右侧「显示数据」下拉的可选字段 (key, 标签)
- DASH_PRESET_COMPONENTS 右侧「预设组件」面板里可拖动的组件模板
- DEFAULT_PRESETS         内置默认预设（把原来写死的 F1 / GT 绘制改成数据）
- sanitize_preset / validate_preset / add_component / move_cell / resize_cell /
  set_prop / can_place / rects_overlap / hit_test …（**格子之间不允许重叠**、不能出界）

自定义预设存 records/ui_state.json 的 settings.dash_custom（按风格 f1/gt 各一份，
没有/为空 = 用内置默认预设）。
"""
from __future__ import annotations

import copy
import re

W, H = 359.0, 239.0
MIN_W, MIN_H = 8.0, 6.0

KINDS = ("text", "card", "bar_v", "bar_h", "gear_table", "gear_big",
         "tyres_f1", "bars", "rpm", "roadbook", "line")

# kind → 中文名（编辑器/校验提示用）
KIND_LABELS = {
    "text": "数值 / 文字",
    "card": "卡片（标题 + 数值）",
    "bar_v": "竖进度条",
    "bar_h": "横进度条",
    "gear_table": "挡位表",
    "gear_big": "挡位大字",
    "tyres_f1": "四轮胎温 / 胎压",
    "bars": "mini / sector 条",
    "rpm": "RPM 刻度条",
    "roadbook": "路书",
    "line": "分隔线",
}

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# 可选的「显示数据」字段：(key, 标签)。值来自 DashPanel._collect 产出的 _data 字典
# （key 是 _collect 里已有的键；新加的派生键见 _collect 末尾）
DASH_DATA_FIELDS = [
    ("speed", "速度"),
    ("time", "计时"),
    ("gap_txt", "差距 (+/- 秒)"),
    ("corner", "弯道"),
    ("turn_no_txt", "弯号文字（T14）"),
    ("turn_grade_name", "弯道类型（如 慢速弯）"),
    ("turn_dir", "弯道方向（L/R）"),
    ("turn_dist_txt", "距弯道距离文字（如 85 m）"),
    ("turn_dist", "距弯道距离（米，数字）"),
    ("turn_apex_dist_txt", "距弯心距离文字（如 112 m）"),
    ("turn_apex_dist", "距弯心距离（米，数字）"),
    ("lap", "圈数（数字）"),
    ("lap_txt", "圈数（N LAP）"),
    ("rc_txt", "能量回收 RC"),
    ("bb", "刹车比（数值）"),
    ("bb_txt", "刹车比（BB:x）"),
    ("ers_txt", "ERS 档位"),
    ("eb_txt", "引擎制动（EB:x）"),
    ("mode", "引擎制动（数值）"),
    ("gear_txt", "当前挡位"),
    ("drs_txt", "DRS 文字（激活时显示）"),
    ("energy_txt", "可用电量 %"),
    ("batt_txt", "电池电量 %"),
    ("energy_pct", "可用电量比例（0~1）"),
    ("batt_pct", "电池电量比例（0~1）"),
    ("rpm", "转速"),
    ("max_rpm", "最高转速"),
    ("rpm_pct", "转速百分比 %（当前/最大*100）"),
    ("rpm_pct_txt", "转速百分比文字（如 81%）"),
    ("tc", "TC 原始值（level 卡片）"),
    ("abs", "ABS 原始值（level 卡片）"),
    ("tc_txt", "TC 档位文字"),
    ("abs_txt", "ABS 档位文字"),
    ("fastest_txt", "最快圈"),
    ("predicted_txt", "预测圈速"),
    ("temp_fl", "胎温 FL"), ("temp_fr", "胎温 FR"),
    ("temp_rl", "胎温 RL"), ("temp_rr", "胎温 RR"),
    ("press_fl", "胎压 FL"), ("press_fr", "胎压 FR"),
    ("press_rl", "胎压 RL"), ("press_rr", "胎压 RR"),
]
DATA_FIELD_KEYS = [k for k, _ in DASH_DATA_FIELDS]
DATA_FIELD_LABELS = dict(DASH_DATA_FIELDS)

# 预设组件（右侧栏展示、可拖动到预览区添加）
DASH_PRESET_COMPONENTS = [
    {"label": "数值", "kind": "text", "source": "speed", "size": 16,
     "w": 56, "h": 26, "fg": "#ffffff", "bg": ""},
    {"label": "卡片（标题+数值）", "kind": "card", "title": "标题",
     "source": "speed", "size": 14, "title_size": 8,
     "w": 70, "h": 36, "fg": "#ffffff", "bg": "#34363c", "fg2": "#e1e1e8"},
    {"label": "大数字", "kind": "text", "source": "gear_txt", "size": 60,
     "w": 54, "h": 80, "fg": "#ffffff", "bg": ""},
    {"label": "挡位大字（带 DRS）", "kind": "gear_big", "source": "gear_txt",
     "size": 82, "w": 139, "h": 86, "fg": "#ffffff", "bg": "", "drs": True},
    {"label": "挡位表", "kind": "gear_table", "w": 130, "h": 16,
     "size": 11, "fg": "#00ff00", "fg2": "#00aa00"},
    {"label": "竖进度条", "kind": "bar_v", "source": "energy_pct",
     "w": 13, "h": 120, "fg": "#0096e6", "bg": "#3c3c3c"},
    {"label": "横进度条", "kind": "bar_h", "source": "energy_pct",
     "w": 110, "h": 12, "fg": "#0096e6", "bg": "#3c3c3c"},
    {"label": "竖进度条（转速%）", "kind": "bar_v", "source": "rpm_pct",
     "w": 13, "h": 120, "fg": "#eea00c", "bg": "#3c3c3c"},
    {"label": "横进度条（转速%）", "kind": "bar_h", "source": "rpm_pct",
     "w": 110, "h": 12, "fg": "#eea00c", "bg": "#3c3c3c"},
    {"label": "四轮胎温/胎压", "kind": "tyres_f1", "w": 137, "h": 80,
     "size": 16, "fg": "#ffffff", "fg2": "#00aaff"},
    {"label": "RPM 刻度条（GT 刻度）", "kind": "rpm", "style": "gt",
     "w": 107, "h": 26, "fg": "#ffffff"},
    {"label": "RPM 刻度条（F1 灯珠）", "kind": "rpm", "style": "f1",
     "w": 107, "h": 26, "rpm_shape": "circle",
     "rpm_end1": 50.0, "rpm_end2": 70.0,
     "rpm_c1": "#00ff00", "rpm_c2": "#ffd200", "rpm_c3": "#ff2828",
     "rpm_n1": 4, "rpm_n2": 2, "rpm_n3": 2},
    {"label": "mini/sector 条", "kind": "bars", "w": 359, "h": 13},
    {"label": "路书", "kind": "roadbook", "w": 120, "h": 125,
     "fg": "#ffffff", "fg2": "#5ac8fa", "border": "#ffffff", "bg": "",
     "dist_ref": "entry"},
    {"label": "胎压卡片 P_FL", "kind": "card", "title": "P_FL",
     "source": "press_fl", "size": 14, "title_size": 8,
     "w": 54, "h": 36, "fg": "#ffffff", "bg": "#34363c", "fg2": "#e1e1e8"},
    {"label": "胎温卡片 T_FL", "kind": "card", "title": "T_FL",
     "source": "temp_fl", "size": 14, "title_size": 8,
     "w": 54, "h": 36, "fg": "#ffffff", "bg": "#34363c", "fg2": "#e1e1e8"},
    {"label": "TC 档位卡片", "kind": "card", "title": "TC",
     "source": "tc_txt", "size": 14, "title_size": 8,
     "w": 54, "h": 40, "fg": "#ffffff", "bg": "#4898d0", "fg2": "#e1e1e8"},
    {"label": "ABS 档位卡片", "kind": "card", "title": "ABS",
     "source": "abs_txt", "size": 14, "title_size": 8,
     "w": 54, "h": 40, "fg": "#ffffff", "bg": "#4898d0", "fg2": "#e1e1e8"},
    {"label": "分隔线", "kind": "line", "w": 100, "h": 2, "fg": "#ffffff"},
]

# RPM 刻度条 F1 灯珠样式（2026-12-20 新增）默认参数：
#   量程上下限 rpm_lo / rpm_hi（均可在 0~100% 内改，**不再锁死 0~100**），
#   三段量程连续：rpm_lo → rpm_end1 → rpm_end2 → rpm_hi（%），
#   且三段总跨度（rpm_hi − rpm_lo）**最小 30%**（2026-12-21 用户要求）；
#   三段各自颜色 rpm_c1..3、灯珠数量 rpm_n1..3；总数 3~12（每段 1~10）；
#   rpm_shape：circle（圆形）| square（方形）
RPM_F1_DEFAULTS = {
    "rpm_lo": 0.0, "rpm_hi": 100.0,
    "rpm_end1": 50.0, "rpm_end2": 70.0,
    "rpm_c1": "#00ff00", "rpm_c2": "#ffd200", "rpm_c3": "#ff2828",
    "rpm_n1": 4, "rpm_n2": 2, "rpm_n3": 2,
    "rpm_shape": "circle",
}
RPM_F1_MIN_BEADS, RPM_F1_MAX_BEADS = 3, 12
RPM_F1_MAX_PER_PART = 10
RPM_F1_MIN_SPAN = 30.0            # 三段总量程最小 = 上限 − 下限
RPM_F1_PARAM_KEYS = ("style", "rpm_shape", "rpm_lo", "rpm_hi",
                     "rpm_end1", "rpm_end2",
                     "rpm_c1", "rpm_c2", "rpm_c3",
                     "rpm_n1", "rpm_n2", "rpm_n3")


# ---------------------------------------------------------------- 内置默认预设
def _c(kind, x, y, w, h, **kw):
    c = {"kind": kind, "x": float(x), "y": float(y), "w": float(w), "h": float(h)}
    c.update(kw)
    return c


def _f1_cells():
    """原 F1 写死绘制的数据化版本（无重叠；线与矩形按 1 px 边界错开）。"""
    return [
        _c("text", 0, 0, 109, 37, source="speed", size=22, fg="#ffffff", item="speed"),
        _c("line", 109, 0, 1, 37, fg="#ffffff"),
        _c("text", 110, 0, 138, 37, source="time", size=22, fg="#ffffff", item="time"),
        _c("line", 248, 0, 1, 37, fg="#ffffff"),
        _c("text", 249, 0, 110, 37, source="gap_txt", size=22, fg="#ffffff",
           color_mode="gap", item="gap"),
        _c("line", 0, 37, 359, 1, fg="#ffffff"),
        _c("bar_v", 0, 38, 13, 184, source="energy_pct", fg="#0096e6",
           bg="#3c3c3c", item="energy"),
        _c("bar_v", 346, 38, 13, 184, source="batt_pct", fg="#00dc00",
           bg="#3c3c3c", item="battery"),
        _c("text", 15, 38, 94, 33, source="corner", size=17, fg="#ffd200", item="corner"),
        _c("line", 15, 71, 94, 1, fg="#ffffff"),
        _c("text", 15, 72, 94, 38, source="lap_txt", size=16, fg="#ffffff", item="lap"),
        _c("line", 15, 110, 94, 1, fg="#ffffff"),
        _c("text", 15, 111, 94, 43, source="rc_txt", size=15, fg="#00aaff", item="rc"),
        _c("text", 15, 200, 62, 22, source="energy_txt", size=15, fg="#00aaff",
           border="#ffffff", item="energy"),
        _c("line", 109, 38, 1, 184, fg="#ffffff"),
        _c("line", 248, 38, 1, 184, fg="#ffffff"),
        _c("text", 249, 38, 95, 35, source="bb_txt", size=16, fg="#ffffff", item="bb"),
        _c("line", 249, 73, 95, 1, fg="#ffffff"),
        _c("text", 249, 74, 95, 38, source="ers_txt", size=16, fg="#ffffff", item="ers"),
        _c("line", 249, 112, 95, 1, fg="#ffffff"),
        _c("text", 249, 113, 95, 42, source="eb_txt", size=15, fg="#00aaff", item="eb"),
        _c("text", 283, 200, 61, 22, source="batt_txt", size=15, fg="#00ff00",
           border="#ffffff", item="battery"),
        _c("gear_table", 113, 40, 134, 16, size=11, fg="#00ff00", fg2="#00aa00",
           item="gear"),
        _c("gear_big", 110, 62, 138, 86, source="gear_txt", size=82, fg="#ffffff",
           drs=True, item="gear"),
        _c("tyres_f1", 111, 148, 137, 78, size=16, fg="#ffffff", fg2="#00aaff",
           item="tyres"),
        _c("bars", 0, 226, 359, 13, item="bars"),
    ]


def _gt_cells():
    """原 GT 写死绘制的数据化版本。"""
    cells = [
        _c("card", 2, 0, 58, 36, title="TURN", source="corner", size=12,
           title_size=8, fg="#ffd200", bg="#34363c", fg2="#e1e1e8", item="turn"),
        _c("rpm", 126, 1, 107, 26, fg="#ffffff", item="rpm"),
        _c("card", 240, 0, 44, 36, title="LAP", source="lap", size=14,
           title_size=8, fg="#e8e8f0", bg="#34363c", fg2="#e1e1e8", item="lap"),
        _c("card", 288, 0, 70, 36, title="SPEED", source="speed", size=17,
           title_size=8, fg="#1c1c22", bg="#e8e8f0", fg2="#46464e", item="speed"),
    ]
    for x, y, title, src in (
            (4, 40, "P_FL", "press_fl"), (62, 40, "P_FR", "press_fr"),
            (4, 80, "P_RL", "press_rl"), (62, 80, "P_RR", "press_rr")):
        cells.append(_c("card", x, y, 54, 36, title=title, source=src, size=14,
                        title_size=8, fg="#e8e8f0", bg="#34363c", fg2="#e1e1e8",
                        item="press"))
    for x, y, title, src in (
            (243, 40, "T_FL", "temp_fl"), (301, 40, "T_FR", "temp_fr"),
            (243, 80, "T_RL", "temp_rl"), (301, 80, "T_RR", "temp_rr")):
        cells.append(_c("card", x, y, 54, 36, title=title, source=src, size=14,
                        title_size=8, fg="#e8e8f0", bg="#34363c", fg2="#e1e1e8",
                        item="temp"))
    cells += [
        _c("card", 120, 40, 119, 125, title="", source="gear_txt", size=74,
           title_size=8, fg="#1c1c22", bg="#e8e8f0", fg2="#46464e", item="gear"),
        _c("card", 4, 121, 54, 40, title="BB", source="bb", size=14,
           title_size=8, fg="#ffffff", bg="#34363c", fg2="#e1e1e8", item="bb"),
        _c("card", 62, 121, 54, 40, title="EB", source="mode", size=14,
           title_size=8, fg="#ffffff", bg="#34363c", fg2="#e1e1e8", item="eb"),
        _c("card", 243, 121, 54, 40, title="TC", source="tc", size=14,
           title_size=8, fg="#ffffff", bg="#4898d0", fg2="#e1e1e8",
           level=True, item="tc"),
        _c("card", 301, 121, 54, 40, title="ABS", source="abs", size=14,
           title_size=8, fg="#ffffff", bg="#4898d0", fg2="#e1e1e8",
           level=True, item="abs"),
        _c("card", 0, 170, 118, 46, title="FASTEST LAP", source="fastest_txt",
           size=13, title_size=9, fg="#e8e8f0", bg="#34363c", fg2="#e1e1e8",
           item="fastest"),
        _c("card", 121, 170, 118, 46, title="DIFF", source="gap_txt", size=14,
           title_size=9, fg="#e8e8f0", bg="#34363c", fg2="#e1e1e8", item="diff"),
        _c("card", 241, 170, 118, 46, title="PREDICTED LAP", source="predicted_txt",
           size=13, title_size=9, fg="#e8e8f0", bg="#34363c", fg2="#e1e1e8",
           item="predicted"),
        _c("bars", 0, 226, 359, 13, item="bars"),
    ]
    return cells


DEFAULT_PRESETS = {
    "f1": {"name": "F1 默认", "style": "f1", "cells": _f1_cells()},
    "gt": {"name": "GT 默认", "style": "gt", "cells": _gt_cells()},
}


def default_preset(style: str) -> dict:
    """内置默认预设的深拷贝（含 name/style/cells）。"""
    style = style if style in DEFAULT_PRESETS else "f1"
    p = DEFAULT_PRESETS[style]
    return {"name": p["name"], "style": style, "cells": copy.deepcopy(p["cells"])}


# ---------------------------------------------------------------- 几何 / 校验
def _num(v, default: float = 0.0) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    if f != f or f in (float("inf"), float("-inf")):
        return default
    return f


def min_size(kind: str) -> tuple[float, float]:
    """最小尺寸：分隔线可细到 1px，其它组件要求至少 MIN_W×MIN_H。"""
    if kind == "line":
        return (1.0, 1.0)
    return (MIN_W, MIN_H)


def rects_overlap(a, b, eps: float = 0.01) -> bool:
    """两个矩形是否重叠（只有正面积相交才算；贴边/共享边界不算）。"""
    ax, ay, aw, ah = _num(a.get("x")), _num(a.get("y")), _num(a.get("w")), _num(a.get("h"))
    bx, by, bw, bh = _num(b.get("x")), _num(b.get("y")), _num(b.get("w")), _num(b.get("h"))
    ix = min(ax + aw, bx + bw) - max(ax, bx)
    iy = min(ay + ah, by + bh) - max(ay, by)
    return ix > eps and iy > eps


def in_bounds(c, eps: float = 1e-6) -> bool:
    kind = str(c.get("kind") or "")
    mw, mh = min_size(kind)
    x, y, w, h = _num(c.get("x")), _num(c.get("y")), _num(c.get("w")), _num(c.get("h"))
    return (x >= -eps and y >= -eps and w >= mw - eps and h >= mh - eps
            and x + w <= W + eps and y + h <= H + eps)


def conflict_index(cells, cand, ignore=None):
    """cand 与 cells 里哪个格子重叠（返回下标或 None）。"""
    for i, c in enumerate(cells):
        if ignore is not None and i == ignore:
            continue
        if rects_overlap(cand, c):
            return i
    return None


def can_place(cells, cand, ignore=None) -> tuple[bool, str]:
    """cand 能否放到 cells 里（不出界、不与其他格子重叠）。"""
    if not in_bounds(cand):
        return False, "超出仪表范围或尺寸太小"
    j = conflict_index(cells, cand, ignore)
    if j is not None:
        return False, f"与第 {j + 1} 个格子重叠"
    return True, ""


def _new_id(cells) -> str:
    used = {str(x.get("id") or "") for x in cells}
    n = 1
    while f"c{n}" in used:
        n += 1
    return f"c{n}"


def _clean_cell(src, cells) -> dict | None:
    """清洗单个格子：合法 kind、夹紧坐标、补默认颜色/字号；不合法返回 None。

    注意：**不改变 kind 以外合法性的判断**，不校验重叠（由调用方做）。
    """
    if not isinstance(src, dict):
        return None
    kind = str(src.get("kind") or "")
    if kind not in KINDS:
        return None
    mw, mh = min_size(kind)
    w = max(mw, min(W, _num(src.get("w"), 20.0)))
    h = max(mh, min(H, _num(src.get("h"), 20.0)))
    x = max(0.0, min(W - w, _num(src.get("x"), 0.0)))
    y = max(0.0, min(H - h, _num(src.get("y"), 0.0)))
    c = {"kind": kind, "x": round(x, 2), "y": round(y, 2), "w": round(w, 2),
         "h": round(h, 2)}
    for k in ("source", "title", "color_mode", "item", "style", "rpm_shape",
              "dist_ref"):
        if isinstance(src.get(k), (str, int, float)):
            c[k] = str(src[k])
    for k in ("fg", "bg", "fg2", "border", "rpm_c1", "rpm_c2", "rpm_c3"):
        if isinstance(src.get(k), (str, int, float)):
            c[k] = str(src[k])
    if "fg" in c and not _HEX.match(c["fg"]):
        c["fg"] = "#ffffff"
    for k in ("bg", "fg2", "border"):
        if k in c and c[k] and not _HEX.match(c[k]):
            c[k] = ""
    for k in ("size", "title_size"):
        if k in src:
            c[k] = round(_num(src[k], 14.0), 2)
    for k in ("bold", "level", "drs"):
        if k in src:
            c[k] = bool(src[k])
    # RPM 刻度条：style = gt（原刻度+文字）| f1（无文字灯珠条，2026-12-20 新增）
    if kind == "rpm":
        for _k in ("rpm_lo", "rpm_hi", "rpm_end1", "rpm_end2",
                   "rpm_n1", "rpm_n2", "rpm_n3"):
            if _k in src:
                c[_k] = src[_k]
        style = str(c.get("style") or "gt")
        c["style"] = style if style in ("gt", "f1") else "gt"
        if c["style"] == "f1":
            _apply_rpm_f1_defaults(c)
    # 路书：距离口径（2026-12-21 用户要求）：entry=入弯点（默认）| apex=弯心
    if kind == "roadbook":
        dr = str(c.get("dist_ref") or "entry")
        c["dist_ref"] = dr if dr in ("entry", "apex") else "entry"
    c["id"] = str(src.get("id") or "") or _new_id(cells)
    if any(str(x.get("id") or "") == c["id"] for x in cells):
        c["id"] = _new_id(cells)
    return c


def _apply_rpm_f1_defaults(c: dict) -> None:
    """给 RPM F1 灯珠格子补齐/修复三段参数：上下限 rpm_lo/rpm_hi 在 0~100% 内可改，
    三段连续 rpm_lo < rpm_end1 < rpm_end2 < rpm_hi 且**总跨度 上限−下限 ≥ 30%**；
    每段 1~10 颗且总数 3~12、颜色合法、形状 circle/square；非法 → 全部回默认。"""
    d = RPM_F1_DEFAULTS
    shape = str(c.get("rpm_shape") or d["rpm_shape"])
    c["rpm_shape"] = shape if shape in ("circle", "square") else d["rpm_shape"]
    lo = _num(c.get("rpm_lo", d["rpm_lo"]), d["rpm_lo"])
    hi = _num(c.get("rpm_hi", d["rpm_hi"]), d["rpm_hi"])
    e1 = _num(c.get("rpm_end1", d["rpm_end1"]), d["rpm_end1"])
    e2 = _num(c.get("rpm_end2", d["rpm_end2"]), d["rpm_end2"])
    ok = (0.0 <= lo < e1 < e2 < hi <= 100.0
          and (hi - lo) >= RPM_F1_MIN_SPAN - 1e-9)
    if not ok:
        lo, e1, e2, hi = (d["rpm_lo"], d["rpm_end1"], d["rpm_end2"], d["rpm_hi"])
    c["rpm_lo"], c["rpm_end1"], c["rpm_end2"], c["rpm_hi"] = (
        round(lo, 2), round(e1, 2), round(e2, 2), round(hi, 2))
    for k in (1, 2, 3):
        col = str(c.get(f"rpm_c{k}") or "")
        if not _HEX.match(col):
            c[f"rpm_c{k}"] = d[f"rpm_c{k}"]
    ns: list[int] = []
    for k in (1, 2, 3):
        try:
            n = int(round(float(c.get(f"rpm_n{k}", d[f"rpm_n{k}"]))))
        except (TypeError, ValueError):
            n = d[f"rpm_n{k}"]
        ns.append(max(1, min(RPM_F1_MAX_PER_PART, n)))
    if not (RPM_F1_MIN_BEADS <= sum(ns) <= RPM_F1_MAX_BEADS):
        ns = [d["rpm_n1"], d["rpm_n2"], d["rpm_n3"]]
    for k, n in enumerate(ns, 1):
        c[f"rpm_n{k}"] = n


def sanitize_preset(preset) -> dict | None:
    """外部/界面来的预清洗理成合法布局：丢弃非法格子、夹紧边界、去掉重叠的
    格子（保留先出现的）。返回 {"name","cells"}（cells 可为空 = 清空画布的
    自定义预设）；预设格式不对 → None。"""
    if not isinstance(preset, dict):
        return None
    raw = preset.get("cells")
    if not isinstance(raw, list):
        return None
    out: list = []
    for src in raw:
        c = _clean_cell(src, out)
        if c is None:
            continue
        ok, _ = can_place(out, c)
        if not ok:
            continue
        out.append(c)
    name = str(preset.get("name") or "自定义预设")[:40]
    return {"name": name, "cells": out}


def validate_preset(preset) -> tuple[bool, str]:
    """严格校验：非空、kind 合法、不出界、不重叠。返回 (ok, 原因)。"""
    if not isinstance(preset, dict) or not isinstance(preset.get("cells"), list):
        return False, "预设格式不对"
    cells = preset["cells"]
    if not cells:
        return False, "预设为空"
    for i, c in enumerate(cells):
        if not isinstance(c, dict) or str(c.get("kind") or "") not in KINDS:
            return False, f"第 {i + 1} 个格子类型不合法"
        cand = {"kind": c["kind"], "x": _num(c.get("x"), -1.0),
                "y": _num(c.get("y"), -1.0), "w": _num(c.get("w"), 0.0),
                "h": _num(c.get("h"), 0.0)}
        if not in_bounds(cand):
            return False, f"第 {i + 1} 个格子超出范围或尺寸太小"
        for j in range(i):
            cj = cells[j]
            oth = {"x": _num(cj.get("x")), "y": _num(cj.get("y")),
                   "w": _num(cj.get("w")), "h": _num(cj.get("h"))}
            if rects_overlap(cand, oth):
                return False, f"第 {i + 1} 个格子与第 {j + 1} 个格子重叠"
    return True, ""


def hit_test(cells, dx: float, dy: float):
    """设计坐标 (dx, dy) 命中的格子下标（最上层优先；没有 → None）。"""
    for i in range(len(cells) - 1, -1, -1):
        c = cells[i]
        x, y, w, h = _num(c.get("x")), _num(c.get("y")), _num(c.get("w")), _num(c.get("h"))
        if x <= dx <= x + w and y <= dy <= y + h:
            return i
    return None


def add_component(cells, template, x: float = 0.0, y: float = 0.0):
    """把组件模板放到 (x, y)（左上角）：夹紧到边界 → 校验不重叠 →
    成功 append 并返回 (cell, "")；失败返回 (None, 原因)。"""
    tpl = dict(template or {})
    if tpl.get("kind") not in KINDS:
        return None, "组件类型不合法"
    w = max(min_size(tpl["kind"])[0], min(W, _num(tpl.get("w"), 40.0)))
    h = max(min_size(tpl["kind"])[1], min(H, _num(tpl.get("h"), 24.0)))
    px = max(0.0, min(W - w, _num(x)))
    py = max(0.0, min(H - h, _num(y)))
    cand = _clean_cell({**tpl, "x": px, "y": py, "w": w, "h": h,
                        "id": ""}, cells)
    if cand is None:
        return None, "组件不合法"
    ok, msg = can_place(cells, cand)
    if not ok:
        return None, msg
    cells.append(cand)
    return cand, ""


def move_cell(cells, idx: int, nx: float, ny: float) -> tuple[bool, str]:
    if not (0 <= idx < len(cells)):
        return False, "下标越界"
    c = dict(cells[idx])
    x = _num(nx, c["x"]); y = _num(ny, c["y"])
    x = max(0.0, min(W - c["w"], x)); y = max(0.0, min(H - c["h"], y))
    cand = dict(c, x=round(x, 2), y=round(y, 2))
    ok, msg = can_place(cells, cand, ignore=idx)
    if not ok:
        return False, msg
    cells[idx] = cand
    return True, ""


def resize_cell(cells, idx: int, nw: float, nh: float,
                nx: float | None = None, ny: float | None = None) -> tuple[bool, str]:
    if not (0 <= idx < len(cells)):
        return False, "下标越界"
    c = dict(cells[idx])
    mw, mh = min_size(c["kind"])
    w = max(mw, min(W, _num(nw, c["w"])))
    h = max(mh, min(H, _num(nh, c["h"])))
    x = _num(nx, c["x"]) if nx is not None else c["x"]
    y = _num(ny, c["y"]) if ny is not None else c["y"]
    x = max(0.0, min(W - w, x)); y = max(0.0, min(H - h, y))
    cand = dict(c, x=round(x, 2), y=round(y, 2), w=round(w, 2), h=round(h, 2))
    ok, msg = can_place(cells, cand, ignore=idx)
    if not ok:
        return False, msg
    cells[idx] = cand
    return True, ""


def set_prop(cells, idx: int, key: str, value) -> tuple[bool, str]:
    """改非几何属性（source / title / fg / bg / fg2 / border / size /
    title_size / bold / level / drs / color_mode / style / rpm_shape /
    rpm_end1 / rpm_end2 / rpm_c1..3 / rpm_n1..3）。几何请用 move_cell /
    resize_cell。"""
    if not (0 <= idx < len(cells)):
        return False, "下标越界"
    if key in ("x", "y", "w", "h", "kind", "id"):
        return False, f"不支持直接改 {key}"
    c = dict(cells[idx])
    if key == "style":
        v = str(value or "")
        if v not in ("gt", "f1"):
            return False, "样式只能是 gt（GT 刻度）或 f1（F1 灯珠）"
        c[key] = v
        if v == "f1":
            _apply_rpm_f1_defaults(c)
    elif key == "rpm_shape":
        v = str(value or "")
        if v not in ("circle", "square"):
            return False, "灯珠形状只能是 circle（圆形）或 square（方形）"
        c[key] = v
    elif key in ("rpm_c1", "rpm_c2", "rpm_c3"):
        v = str(value or "")
        if not _HEX.match(v):
            return False, "颜色格式不对（应为 #rrggbb）"
        c[key] = v
    elif key in ("rpm_lo", "rpm_hi", "rpm_end1", "rpm_end2"):
        _apply_rpm_f1_defaults(c)
        lo, e1, e2, hi = (float(c["rpm_lo"]), float(c["rpm_end1"]),
                          float(c["rpm_end2"]), float(c["rpm_hi"]))
        v = _num(value, -999.0)
        if key == "rpm_lo":
            if not (0.0 <= v < e1):
                return False, "下限必须 ≥ 0 且小于第一段终点（三段必须连续）"
            lo = v
        elif key == "rpm_hi":
            if not (e2 < v <= 100.0):
                return False, "上限必须大于第二段终点且 ≤ 100（三段必须连续）"
            hi = v
        elif key == "rpm_end1":
            if not (lo < v < e2):
                return False, "第一段终点必须大于下限且小于第二段终点（三段必须连续）"
            e1 = v
        else:
            if not (e1 < v < hi):
                return False, "第二段终点必须大于第一段终点且小于上限（三段必须连续）"
            e2 = v
        if (hi - lo) < RPM_F1_MIN_SPAN - 1e-9:
            return False, (f"三段总跨度（上限 − 下限）不能小于 "
                           f"{RPM_F1_MIN_SPAN:.0f}%（当前为 {hi - lo:g}%）")
        c["rpm_lo"], c["rpm_end1"], c["rpm_end2"], c["rpm_hi"] = (
            round(lo, 2), round(e1, 2), round(e2, 2), round(hi, 2))
    elif key in ("rpm_n1", "rpm_n2", "rpm_n3"):
        _apply_rpm_f1_defaults(c)
        try:
            n = int(round(float(value)))
        except (TypeError, ValueError):
            return False, "灯珠数量必须是整数"
        if not (1 <= n <= RPM_F1_MAX_PER_PART):
            return False, f"每段灯珠数量需在 1~{RPM_F1_MAX_PER_PART} 之间"
        old = int(c.get(key, 0))
        c[key] = n
        total = sum(int(c.get(f"rpm_n{i}", 0)) for i in (1, 2, 3))
        if not (RPM_F1_MIN_BEADS <= total <= RPM_F1_MAX_BEADS):
            c[key] = old
            return False, (f"灯珠总数需在 {RPM_F1_MIN_BEADS}~{RPM_F1_MAX_BEADS} 之间"
                           f"（当前会变成 {total}）")
    elif key in ("size", "title_size"):
        c[key] = round(max(4.0, min(120.0, _num(value, 14.0))), 2)
    elif key in ("bold", "level", "drs"):
        c[key] = bool(value)
    elif key in ("bg", "fg2", "border"):
        v = str(value or "")
        if v and not _HEX.match(v):
            return False, "颜色格式不对（应为 #rrggbb）"
        c[key] = v
    elif key == "fg":
        v = str(value or "")
        if v and not _HEX.match(v):
            return False, "颜色格式不对（应为 #rrggbb）"
        c[key] = v or "#ffffff"
    elif key in ("source", "title", "color_mode", "item"):
        c[key] = str(value or "")
    elif key == "dist_ref":
        v = str(value or "entry")
        if v not in ("entry", "apex"):
            return False, "距离口径只能是 entry（入弯点）或 apex（弯心）"
        c[key] = v
    else:
        return False, f"不支持的属性 {key}"
    cells[idx] = c
    return True, ""


# ---------------------------------------------------------------- 多仪表（预设集合）与组件替换（2026-12-21 新增）
def new_instrument_name(items, style: str) -> str:
    """给「新建仪表 / 自动创建的新仪表」生成不重复的名字。"""
    names = {str(it.get("name") or "") for it in (items or [])}
    base = f"{str(style).upper()} 自定义"
    if base not in names:
        return base
    i = 2
    while f"{base} {i}" in names:
        i += 1
    return f"{base} {i}"


def normalize_instruments(raw, drop_empty: bool = True) -> dict:
    """规范化 settings.dash_instruments[style]：
    {"active": <仪表名 或 "">, "items": [{"name","cells"}]}。
    active="" 表示内置默认仪表；找不到 active 时回落到 ""；重名自动改名；非法条目丢弃。
    drop_empty=True（默认，2026-12-21 用户要求）：**没有组件的空白仪表自动丢弃/不保存**
    （仅内部有组件才会保存）；drop_empty=False 时保留空白条目（内部调试用）。
    """
    if not isinstance(raw, dict):
        return {"active": "", "items": []}
    raw_items = raw.get("items")
    items: list = []
    seen: set = set()
    if isinstance(raw_items, list):
        for it in raw_items:
            if not isinstance(it, dict) or not isinstance(it.get("cells"), list):
                continue
            nm = str(it.get("name") or "").strip()[:40] or "自定义仪表"
            p = sanitize_preset({"name": nm, "cells": it["cells"]})
            if p is None:
                continue
            if drop_empty and not p["cells"]:
                continue
            nm = p["name"]
            orig = nm
            n = 2
            while nm in seen:
                nm = f"{orig} {n}"[:40]
                n += 1
            seen.add(nm)
            items.append({"name": nm, "cells": p["cells"]})
    active = str(raw.get("active") or "")
    if active not in seen:
        active = ""
    return {"active": active, "items": items}


REPLACE_W_TOL = 50.0   # 「替换组件选项」宽度偏差上限（2026-12-21 用户要求改为 50）
REPLACE_H_TOL = 20.0   # 「替换组件选项」高度偏差上限（改为 20）


def replace_candidates(cell: dict, w_tol: float = REPLACE_W_TOL,
                       h_tol: float = REPLACE_H_TOL) -> list[int]:
    """「替换组件选项」：预设组件里与选定格子**宽偏差 ≤ w_tol、高偏差 ≤ h_tol** 的下标
    （默认宽 ±50 / 高 ±20；2026-12-21 用户要求）。

    与当前格子等价的模板（同 kind/source/title/style，例如就是它自己那个模板）
    不列出 —— 替换了也不会变。返回 DASH_PRESET_COMPONENTS 的下标列表。
    """
    try:
        w = float(cell.get("w", 0) or 0)
        h = float(cell.get("h", 0) or 0)
    except (TypeError, ValueError):
        return []
    out = []
    for i, tpl in enumerate(DASH_PRESET_COMPONENTS):
        try:
            tw = float(tpl.get("w", 0) or 0)
            th = float(tpl.get("h", 0) or 0)
        except (TypeError, ValueError):
            continue
        if abs(tw - w) > w_tol + 1e-6 or abs(th - h) > h_tol + 1e-6:
            continue
        if (tpl.get("kind") == cell.get("kind")
                and tpl.get("source") == cell.get("source")
                and tpl.get("title") == cell.get("title")
                and str(tpl.get("style") or "gt") == str(cell.get("style") or "gt")):
            continue
        out.append(i)
    return out


def replace_component(cells, idx: int, template: dict) -> tuple[bool, str]:
    """把 cells[idx] 替换成 template 组件：**保持原 x/y/w/h/id（替换后自动缩放为与
    原组件相同尺寸）**，其余参数（kind/source/title/颜色/样式等）来自模板；
    重叠/边界校验照常（尺寸没变，不会新增重叠）。"""
    if not (0 <= idx < len(cells)):
        return False, "下标越界"
    if not isinstance(template, dict) or template.get("kind") not in KINDS:
        return False, "组件类型不合法"
    old = cells[idx]
    src = dict(template)
    src.pop("label", None)
    src["id"] = old.get("id")
    src["x"], src["y"], src["w"], src["h"] = old["x"], old["y"], old["w"], old["h"]
    if "item" in old:
        src["item"] = old["item"]
    others = [c for i, c in enumerate(cells) if i != idx]
    cand = _clean_cell(src, others)
    if cand is None:
        return False, "组件不合法"
    cand["x"], cand["y"], cand["w"], cand["h"] = old["x"], old["y"], old["w"], old["h"]
    ok, msg = can_place(cells, cand, ignore=idx)
    if not ok:
        return False, msg
    cells[idx] = cand
    return True, ""
