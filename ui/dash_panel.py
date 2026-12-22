"""
实时「仪表模式」：按参考图（C:\\Users\\a1053\\Pictures\\仪表\\）复刻的
F1 风格 HUD 仪表（2026-12-18 新增）。

三态
----
- off     未连接：黑底红字 "Not Connected / to Game"
- loading 连接后过渡页：TRACK / <赛道> / CAR / <车辆>
- main    主仪表

布局（设计坐标 359×239，按控件尺寸等比缩放居中）
------------------------------------------------
顶栏三格：时速 / 当前圈计时 / 与历史最快圈的差距（+红 -绿）
左蓝条 = 单圈可用电量（燃油 fuel/maxFuel 百分比）
右绿条 = 电池电量（ersCharge）
左边三格：当前弯道（T 号）/ 当前圈号（N LAP）/ 能量回收（RC）
右边三格：刹车比（BB）/ ERS 挡位 / 引擎制动 EB（engine brake）
中间：挡位表（N 1..8，当前挡位绿色对准）、当前挡位大字、DRS 字样、
      四轮胎温（白）/ 胎压（蓝）
底部两栏：上 mini sector / 下 sector（颜色规则同回放：紫快 / 黄慢 / 绿平 / 灰无基准）

数据来源
--------
- Frame：速度、挡位、胎温胎压、ersCharge、ncp、sector/lastSectorMs
- LiveSession.extra（core/live.py 采样线程写入）：brakeBias、drs、
  engineBrake、fuel/maxFuel、iCurrentTime、ersRecoveryLevel/ersPowerLevel
- 弯道：core.corners.corners_for_session(live)（需要该赛道 AI 线）
- 历史最快圈：records.best_file_for(session_key) 单圈文件；没有就退到
  本次 live.best_lap()

已知数据限制（如实说明，不造假）
--------------------------------
- AC 没有「单圈可用电量」这个独立字段，这里用 燃油/最大燃油 百分比 代替
- AC 没有「引擎模式」独立字段，这里用 engineBrake（引擎制动档位）显示
- RC 由 ersRecoveryLevel × 10 显示为百分比（实测档位 0~10）
- 参数变化（BB/RC/ERS/EB）时短暂全屏显示对应大数字 1 秒（参考 bb/rc/mode/ers 图）
"""
from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPolygonF,
                           QPen, QPixmap)
from PySide6.QtWidgets import QMenu, QVBoxLayout, QWidget

from ui.common import gear_text
from ui.theme import C
from core.car_data import assist_level_rank, car_gear_count, car_max_kj_per_lap
from core.corners import GRADE_COLORS as CORNER_GRADE_COLORS
from core.dash_layout import DEFAULT_PRESETS, sanitize_preset

# 仪表的固定配色（参考图是黑底，主题切换不改它）
W, H = 359.0, 239.0
COL_WHITE = QColor(255, 255, 255)
COL_GREEN = QColor(0, 255, 0)
COL_GREEN_DIM = QColor(0, 170, 0)
COL_RED = QColor(255, 40, 40)
COL_YELLOW = QColor(255, 210, 0)
COL_BLUE = QColor(0, 170, 255)
COL_BAR_BLUE = QColor(0, 150, 230)
COL_BAR_GREEN = QColor(0, 220, 0)
COL_DIM = QColor(60, 60, 60)
# 分段条颜色（与回放 SectorBar/MiniSectorBar 同口径：紫快/绿平/黄慢/灰无基准）
COL_FAST = QColor("#bf5af2")
COL_FLAT = QColor("#30d158")
COL_SLOW = QColor("#ffd60a")
COL_NEUTRAL = QColor("#48484a")
COL_PIT = QColor("#64d2ff")

# GT 风格配色（参考图二：黑底 + 深灰圆角卡片 + 高亮彩色卡片）
COL_GT_CARD = QColor(52, 54, 60)
COL_GT_TITLE = QColor(225, 225, 232)
COL_GT_LINE = QColor(140, 140, 148)
COL_GT_LIGHT = QColor(232, 232, 240)
COL_GT_DARK = QColor(28, 28, 34)
COL_GT_AMBER = QColor(238, 160, 12)
COL_GT_BLUE = QColor(72, 152, 208)
COL_GT_RED = QColor(205, 52, 52)

FONT = "Bahnschrift"

LOADING_SECONDS = 1.6
PARAM_DISPLAY_SECONDS = 1.0

# ---------------------------------------------------------------- 可配置显示项
# 两个仪表各自可开关的显示元素（2026-12-20 新增：仪表显示内容可配置）。
# key 与 _paint_main_f1 / _paint_main_gt 里的 `self._vis(style, key)` 判断一一
# 对应；默认全显示。配置存在 records/ui_state.json 的 settings.dash（键形如
# "f1.speed" / "gt.rpm"；设成 false 即隐藏该项），改完重启程序生效。
# 用户要求先不做设置页按钮 —— 所以 ui/app_settings.py 只往设置表/默认值/
# 校验里加了 dash，没有在设置页加任何控件；以后要加 UI 直接遍历这张表即可。
DASH_ITEMS = [
    ("f1", "speed", "速度"),
    ("f1", "time", "计时"),
    ("f1", "gap", "差距"),
    ("f1", "energy", "可用电量（左条 + 百分比）"),
    ("f1", "battery", "电池电量（右条 + 百分比）"),
    ("f1", "corner", "弯道"),
    ("f1", "lap", "圈数"),
    ("f1", "rc", "能量回收 RC"),
    ("f1", "bb", "刹车比 BB"),
    ("f1", "ers", "ERS 档位"),
    ("f1", "eb", "引擎制动 EB"),
    ("f1", "gear", "挡位表 + 当前挡位"),
    ("f1", "drs", "DRS"),
    ("f1", "tyres", "四轮胎温 / 胎压"),
    ("f1", "bars", "mini / sector 条"),
    ("gt", "turn", "TURN 弯道"),
    ("gt", "rpm", "RPM 刻度条"),
    ("gt", "lap", "LAP 圈数"),
    ("gt", "speed", "SPEED 速度"),
    ("gt", "press", "四轮胎压 P_xx"),
    ("gt", "temp", "四轮胎温 T_xx"),
    ("gt", "gear", "中央挡位"),
    ("gt", "bb", "BB"),
    ("gt", "eb", "EB"),
    ("gt", "tc", "TC 档位"),
    ("gt", "abs", "ABS 档位"),
    ("gt", "fastest", "FASTEST LAP"),
    ("gt", "diff", "DIFF"),
    ("gt", "predicted", "PREDICTED LAP"),
    ("gt", "bars", "mini / sector 条"),
]


# ---------------------------------------------------------------- 渲染辅助
def _text(p: QPainter, rect, text: str, color: QColor, size: float,
          bold: bool = False, align=Qt.AlignCenter) -> None:
    f = QFont(FONT)
    f.setPixelSize(max(1, int(round(size))))
    f.setBold(bold)
    p.setFont(f)
    p.setPen(color)
    p.drawText(QRectF(*rect), align, str(text))


def _line(p: QPainter, x0, y0, x1, y1, color=COL_WHITE, width=1.0):
    p.setPen(QPen(color, width))
    p.drawLine(int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)))


def _rect(p: QPainter, x, y, w, h, color, outline=False, width=1.0, radius=0.0):
    p.setPen(QPen(color, width) if outline else Qt.NoPen)
    p.setBrush(Qt.NoBrush if outline else color)
    if radius > 0 and not outline:
        p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)
    else:
        p.drawRect(QRectF(x, y, w, h))


def _fmt_gap(gap: float | None) -> str:
    if gap is None:
        return "--"
    return f"{gap:+.3f}"


def gap_color(gap: float | None) -> QColor:
    """差距配色：正（比历史慢）= 红，负（比历史快）= 绿。"""
    return COL_RED if (gap is not None and gap > 0) else COL_GREEN


def _color_for_delta(delta: float | None) -> QColor:
    """分段差值 → 颜色（负=更快紫，正=更慢黄，接近 0 绿，无基准灰）。"""
    if delta is None:
        return COL_NEUTRAL
    if delta < -0.0005:
        return COL_FAST
    if delta > 0.0005:
        return COL_SLOW
    return COL_FLAT


def gt_level_color(v) -> QColor:
    """GT 仪表 TC/ABS 卡片底色：不为零=蓝，为零（或缺失）=红（2026-12-18 要求）。"""
    try:
        nonzero = v is not None and abs(float(v)) > 1e-6
    except (TypeError, ValueError):
        nonzero = False
    return COL_GT_BLUE if nonzero else COL_GT_RED


def gt_level_text(v) -> str:
    """GT 仪表 TC/ABS 卡片文本：显示**档位**（整数，如 0/1/2），不再显示 0.12 这类数值。"""
    if v is None:
        return "--"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "--"
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return f"{f:.1f}"


def _gt_card(p: QPainter, x, y, w, h, title: str, value: str, *,
             bg=COL_GT_CARD, fg=COL_WHITE, title_fg=COL_GT_TITLE,
             value_size: float = 14, title_size: float = 8,
             title_h: float = 14.0) -> None:
    """GT 风格圆角卡片：标题条 + 分隔线 + 大数值。"""
    p.setPen(Qt.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(QRectF(x, y, w, h), 4, 4)
    if title:
        _text(p, (x, y + 1, w, title_h), title, title_fg, title_size)
        _line(p, x + 3, y + title_h + 1, x + w - 3, y + title_h + 1,
              title_fg, 0.8)
        _text(p, (x, y + title_h + 2, w, h - title_h - 4), value, fg,
              value_size)
    else:
        _text(p, (x, y, w, h), value, fg, value_size)


def _qcol(s, default=None):
    """'#rrggbb' → QColor；空/非法 → default。"""
    if isinstance(s, QColor):
        return s
    if isinstance(s, str) and len(s) == 7 and s.startswith("#"):
        c = QColor(s)
        if c.isValid():
            return c
    return default


def _cell_text_value(d: dict, source: str) -> str:
    """格子显示数据：从 _data 里取 source 对应的显示文本（缺 → '--'）。"""
    v = d.get(source) if source else None
    if v is None:
        return "--"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _paint_rpm_cell(p: QPainter, d: dict, x0: float, y0: float, w: float,
                    fg: QColor) -> None:
    """GT 风格 RPM 刻度 + 分段进度条（原 _paint_gt_rpm 的数据化版本：x0/y0/w 来自格子）。"""
    x1 = x0 + w
    rpm = float(d.get("rpm", 0) or 0)
    mx = float(d.get("max_rpm", 0) or 0) or 8000.0
    if mx <= 10000:
        step = 1000.0
    elif mx <= 14000:
        step = 2000.0
    else:
        step = 3000.0
    _text(p, (x0 - 10.0, y0, 20.0, 14.0), "RPM", fg, 8)
    top = int(np.ceil(mx / step)) * step
    k = int(round(top / step))
    for i in range(1, k + 1):
        val = i * step
        if val > mx * 1.02:
            break
        tx = x0 + w * (val / mx)
        if tx - 6.0 < x0 + 11.0:
            continue
        col = COL_RED if val >= mx * 0.85 else fg
        _text(p, (tx - 6.0, y0, 12.0, 14.0), f"{int(round(val / 1000))}", col, 8)
    by0, bh = y0 + 16.0, 10.0
    _rect(p, x0, by0, w, bh, QColor(40, 40, 46), radius=1)
    frac = max(0.0, min(1.0, rpm / mx))
    nseg = 20
    seg_w = w / nseg
    lit = int(round(frac * nseg))
    for i in range(nseg):
        c = COL_GT_AMBER if i < lit else QColor(72, 72, 80)
        _rect(p, x0 + i * seg_w + 0.5, by0 + 1.0, seg_w - 1.0, bh - 2.0, c)
    px = x0 + frac * w
    _rect(p, max(x0, min(x1 - 5.0, px - 2.5)), by0, 5.0, bh, COL_WHITE)


def _bar_fraction(source: str, value) -> float:
    """进度条填充分数（0~1）：energy_pct / batt_pct 本身已是 0~1 比例；
    其它数值字段按百分比 0~100 处理（如 rpm_pct = 当前转速/最大转速*100）。
    """
    try:
        f = float(value)
    except (TypeError, ValueError):
        return 0.0
    frac = f if source in ("energy_pct", "batt_pct") else f / 100.0
    return max(0.0, min(1.0, frac))


def _paint_rpm_f1_cell(p: QPainter, cell: dict, d: dict) -> None:
    """F1 样式 RPM 刻度条（2026-12-20 新增）：不显示任何文字，只用灯珠表示转速。

    - 转速百分比 pct = rpm / max_rpm * 100（与进度条同口径）
    - 灯珠分三段：量程连续 rpm_lo → rpm_end1 → rpm_end2 → rpm_hi（%），各自颜色/灯珠数；
      上下限 rpm_lo/rpm_hi 可改（不再锁死 0~100），总跨度 rpm_hi − rpm_lo ≥ 30%
    - 每段 n 颗、量程 [s, e]：第 j 颗（1..n）在 pct >= s + (e-s)*j/n 时点亮
      （pct < 下限时全灭，pct ≥ 上限时全亮）
    - 灯珠形状 circle（圆形）/ square（方形）；未亮颜色用格子底色 bg（缺省深灰）
    """
    x = float(cell.get("x", 0) or 0)
    y = float(cell.get("y", 0) or 0)
    w = float(cell.get("w", 0) or 0)
    h = float(cell.get("h", 0) or 0)
    if w <= 0 or h <= 0:
        return
    try:
        rpm = float(d.get("rpm", 0) or 0)
        mx = float(d.get("max_rpm", 0) or 0)
        pct = max(0.0, min(100.0, rpm / mx * 100.0)) if mx > 0 else 0.0
    except (TypeError, ValueError):
        pct = 0.0
    def _f(key: str, dflt: float) -> float:
        v = cell.get(key)
        try:
            return float(v) if v is not None else dflt
        except (TypeError, ValueError):
            return dflt

    lo = _f("rpm_lo", 0.0)
    hi = _f("rpm_hi", 100.0)
    e1 = _f("rpm_end1", 50.0)
    e2 = _f("rpm_end2", 70.0)
    if not (0.0 <= lo < e1 < e2 < hi <= 100.0):
        lo, e1, e2, hi = 0.0, 50.0, 70.0, 100.0
    ranges = [(lo, e1), (e1, e2), (e2, hi)]
    counts = [int(cell.get(f"rpm_n{k}", 0) or 0) for k in (1, 2, 3)]
    counts = [max(1, min(10, n)) for n in counts]
    if not (3 <= sum(counts) <= 12):
        counts = [4, 2, 2]
    colors = [_qcol(cell.get(f"rpm_c{k}"), COL_WHITE) or COL_WHITE
              for k in (1, 2, 3)]
    off = _qcol(cell.get("bg") or "", QColor(58, 60, 68)) or QColor(58, 60, 68)
    total = sum(counts)
    slot = w / float(total)
    dsize = min(h * 0.86, slot * 0.78)
    cy = y + h / 2.0
    square = str(cell.get("rpm_shape") or "circle") == "square"
    idx = 0
    p.setPen(Qt.NoPen)
    for (s0, s1), n, col in zip(ranges, counts, colors):
        for j in range(n):
            cx = x + (idx + 0.5) * slot
            thr = s0 + (s1 - s0) * (j + 1) / float(n)
            p.setBrush(col if pct >= thr - 1e-9 else off)
            rect = QRectF(cx - dsize / 2.0, cy - dsize / 2.0, dsize, dsize)
            if square:
                p.drawRoundedRect(rect, dsize * 0.12, dsize * 0.12)
            else:
                p.drawEllipse(rect)
            idx += 1


# ---------------------------------------------------------------- 路书（2026-12-21）
# 弯道类型图标：只生成一套「右弯」矢量路径（单位坐标 0..1，y 向下），左弯绘制时水平
# 镜像；颜色取 core.corners.GRADE_COLORS（与赛道地图弯道叠加层同一套颜色规则）。
_CORNER_ICON_CACHE: dict = {}


def _corner_icon_spec(grade: str):
    """弯道类型图标（右弯规范版）：返回 (QPainterPath, 箭头尖 (x,y), 方向 (dx,dy))。"""
    g = str(grade or "")
    if g in _CORNER_ICON_CACHE:
        return _CORNER_ICON_CACHE[g]
    path = QPainterPath()
    if g == "hairpin":          # 发夹弯：U 形回头，箭头向下
        path.moveTo(0.30, 0.94)
        path.lineTo(0.30, 0.44)
        path.cubicTo(0.30, 0.12, 0.72, 0.12, 0.72, 0.44)
        path.lineTo(0.72, 0.62)
        spec = (path, (0.72, 0.76), (0.0, 1.0))
    elif g == "slow":           # 慢速弯：近 90° 急右转
        path.moveTo(0.30, 0.94)
        path.lineTo(0.30, 0.50)
        path.cubicTo(0.30, 0.36, 0.40, 0.29, 0.54, 0.29)
        path.lineTo(0.66, 0.29)
        spec = (path, (0.82, 0.29), (1.0, 0.0))
    elif g == "medium":         # 中速弯：中等弧度的右弯
        path.moveTo(0.32, 0.94)
        path.cubicTo(0.32, 0.56, 0.44, 0.38, 0.68, 0.31)
        spec = (path, (0.84, 0.28), (0.94, -0.34))
    elif g == "fast":           # 高速弯：较缓的右弯
        path.moveTo(0.24, 0.92)
        path.cubicTo(0.26, 0.58, 0.42, 0.36, 0.72, 0.30)
        spec = (path, (0.86, 0.28), (1.0, -0.20))
    elif g == "sweeper":        # 高速缓弯：又长又平的弧线
        path.moveTo(0.10, 0.84)
        path.cubicTo(0.20, 0.46, 0.48, 0.32, 0.84, 0.32)
        spec = (path, (0.94, 0.32), (1.0, 0.0))
    else:
        spec = None
    _CORNER_ICON_CACHE[g] = spec
    return spec


def _corner_arrow(tip, dirv) -> QPolygonF:
    """箭头三角形（单位坐标）：尖在 tip，方向 dirv。"""
    dx, dy = dirv
    ln = math.hypot(dx, dy) or 1.0
    dx, dy = dx / ln, dy / ln
    px, py = -dy, dx
    alen, half = 0.30, 0.17
    bx = tip[0] - dx * alen
    by = tip[1] - dy * alen
    return QPolygonF([
        QPointF(tip[0] + dx * 0.05, tip[1] + dy * 0.05),
        QPointF(bx + px * half, by + py * half),
        QPointF(bx - px * half, by - py * half),
    ])


def _paint_corner_icon(p: QPainter, grade: str, direction: str,
                       cx: float, cy: float, size: float, color=None) -> None:
    """画弯道类型图标：只生成右弯一套，左弯（direction == "L"）水平镜像。

    颜色同赛道地图弯道色（core.corners.GRADE_COLORS[grade]）。
    """
    if size <= 3.0:
        return
    spec = _corner_icon_spec(grade)
    if spec is None:
        return
    path, tip, dirv = spec
    col_s = color or CORNER_GRADE_COLORS.get(str(grade or ""), "#ffcc00")
    col = _qcol(col_s, QColor("#ffcc00")) or QColor("#ffcc00")
    p.save()
    p.translate(cx, cy)
    if str(direction or "R").strip().upper() == "L":
        p.scale(-1.0, 1.0)             # 左弯 = 右弯图标的镜像（不另生成一套）
    p.scale(size, size)
    p.translate(-0.5, -0.5)
    pen = QPen(col)
    pen.setWidthF(0.115)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawPolygon(_corner_arrow(tip, dirv))
    p.restore()


def _paint_roadbook_cell(p: QPainter, cell: dict, d: dict) -> None:
    """路书格子（2026-12-21 用户要求；模板 120×125）：
    上 = 弯道类型图标（按 grade 分型、只生成右弯一套、左弯镜像、颜色同赛道地图弯道色），
    中 = 弯号（如 T14），白色分隔线，下 = 距弯道距离（如 85 m）。"""
    x = float(cell.get("x", 0) or 0)
    y = float(cell.get("y", 0) or 0)
    w = float(cell.get("w", 0) or 0)
    h = float(cell.get("h", 0) or 0)
    if w <= 0 or h <= 0:
        return
    fg = _qcol(cell.get("fg"), COL_WHITE) or COL_WHITE
    fg2 = _qcol(cell.get("fg2"), QColor("#5ac8fa")) or QColor("#5ac8fa")
    bg_s = str(cell.get("bg") or "")
    if bg_s:
        bg = _qcol(bg_s)
        if bg is not None:
            _rect(p, x, y, w, h, bg)
    border_s = str(cell.get("border") or "#ffffff")
    bcol = _qcol(border_s, COL_WHITE) or COL_WHITE
    _rect(p, x + 0.75, y + 0.75, max(0.0, w - 1.5), max(0.0, h - 1.5),
          bcol, outline=True, width=1.5)
    pad = max(2.0, min(w, h) * 0.035)
    ix, iy = x + pad, y + pad
    iw, ih = max(1.0, w - 2.0 * pad), max(1.0, h - 2.0 * pad)
    # ① 上：弯道类型图标（上部约 50%）
    icon_band = ih * 0.50
    isz = min(iw * 0.72, icon_band * 0.96)
    icx = ix + iw / 2.0
    icy = iy + icon_band / 2.0 + ih * 0.015
    grade = str(d.get("turn_grade") or "")
    if grade in CORNER_GRADE_COLORS:
        _paint_corner_icon(p, grade, str(d.get("turn_dir") or "R"), icx, icy, isz)
    else:
        _text(p, (ix, iy, iw, icon_band), "--", fg2,
              max(8.0, min(ih * 0.16, w * 0.28)))
    # ② 中：弯号（如 T14）
    no_y = iy + ih * 0.53
    no_h = ih * 0.20
    no_txt = str(d.get("turn_no_txt") or "--")
    no_size = max(8.0, min(no_h * 0.86, w * 0.36))
    _text(p, (ix, no_y, iw, no_h), no_txt, fg, no_size, bold=True)
    # ③ 白色分隔线
    ly = iy + ih * 0.755
    _line(p, ix + iw * 0.06, ly, ix + iw * 0.94, ly, fg,
          max(1.0, min(w, h) * 0.014))
    # ④ 下：距弯道距离（如 85 m）
    dy0 = iy + ih * 0.78
    dh = ih * 0.18
    # 距离口径（2026-12-21）：入弯点（默认，turn_dist_txt）/ 弯心（turn_apex_dist_txt）
    if str(cell.get("dist_ref") or "entry") == "apex":
        dtxt = str(d.get("turn_apex_dist_txt") or "--")
    else:
        dtxt = str(d.get("turn_dist_txt") or "--")
    dsize = max(8.0, min(dh * 0.82, w * 0.28))
    _text(p, (ix, dy0, iw, dh), dtxt, fg2, dsize)


def _paint_cell(p: QPainter, cell: dict, d: dict, panel=None) -> None:
    """按格子描述画一个仪表组件（自定义预设 / 默认预设共用同一渲染器）。"""
    kind = str(cell.get("kind") or "")
    x = float(cell.get("x", 0) or 0)
    y = float(cell.get("y", 0) or 0)
    w = float(cell.get("w", 0) or 0)
    h = float(cell.get("h", 0) or 0)
    if w <= 0 or h <= 0:
        return
    fg = _qcol(cell.get("fg"), COL_WHITE) or COL_WHITE
    bg_s = str(cell.get("bg") or "")
    bg = _qcol(bg_s) if bg_s else None
    fg2 = _qcol(cell.get("fg2"), COL_GT_TITLE) or COL_GT_TITLE
    src = str(cell.get("source") or "")
    size = float(cell.get("size", 16) or 16)
    tsize = float(cell.get("title_size", 8) or 8)
    title = str(cell.get("title") or "")

    if kind == "text":
        if bg is not None:
            _rect(p, x, y, w, h, bg)
        bdr = str(cell.get("border") or "")
        if bdr:
            _rect(p, x, y, w, h, _qcol(bdr, COL_WHITE), outline=True)
        val = _cell_text_value(d, src) if src else title
        col = fg
        if cell.get("color_mode") == "gap":
            col = gap_color(d.get("gap"))
        _text(p, (x, y, w, h), val, col, size, bold=bool(cell.get("bold")))
    elif kind == "card":
        if cell.get("level"):
            raw = d.get(src)
            val = gt_level_text(raw)
            cbg = gt_level_color(raw)
        else:
            val = _cell_text_value(d, src)
            cbg = bg if bg is not None else COL_GT_CARD
        _gt_card(p, x, y, w, h, title, val, bg=cbg, fg=fg, title_fg=fg2,
                 value_size=size, title_size=tsize)
    elif kind in ("bar_v", "bar_h"):
        frac = _bar_fraction(src, d.get(src))
        _rect(p, x, y, w, h, bg if bg is not None else COL_DIM)
        if kind == "bar_v":
            bh = h * frac
            if bh > 0:
                _rect(p, x, y + h - bh, w, bh, fg)
        else:
            bw = w * frac
            if bw > 0:
                _rect(p, x, y, bw, h, fg)
    elif kind == "gear_table":
        gear = int(d.get("gear", 0) or 0)
        ng = int(d.get("gear_count") or 8)
        ng = max(1, min(20, ng))
        tokens = ["N"] + [str(i) for i in range(1, ng + 1)]
        n = len(tokens)
        step = w / n
        cur_idx = 0 if gear <= 0 else min(gear, ng)
        for i, tok in enumerate(tokens):
            col = fg if i == cur_idx else fg2
            _text(p, (x + i * step, y, step, h), tok, col, size,
                  bold=(i == cur_idx))
    elif kind == "gear_big":
        val = _cell_text_value(d, src or "gear_txt")
        if bg is not None:
            _rect(p, x, y, w, h, bg)
        bdr = str(cell.get("border") or "")
        if bdr:
            _rect(p, x, y, w, h, _qcol(bdr, COL_WHITE), outline=True)
        _text(p, (x, y, w, h), val, fg, size)
        show_drs = bool(cell.get("drs"))
        if show_drs and panel is not None and cell.get("item"):
            show_drs = panel._vis(getattr(panel, "_style", "f1"), "drs")
        if show_drs and d.get("drs"):
            _text(p, (x + 4, y + 30, 55, 22), "DRS", COL_GREEN, 16, bold=True)
    elif kind == "tyres_f1":
        temps = d.get("temps") or ["--"] * 4
        press = d.get("press") or ["--"] * 4
        for k in range(4):
            cx = x + (0.16 if k % 2 == 0 else 0.84) * w
            cy = y + (0.0 if k < 2 else 0.525) * h
            t = temps[k] if k < len(temps) else "--"
            pr = press[k] if k < len(press) else "--"
            _text(p, (cx - 22, cy, 44, 20), t, fg, size)
            _text(p, (cx - 22, cy + 18, 44, 20), pr, fg2, size)
    elif kind == "bars":
        mini = getattr(panel, "_mini_colors", None) if panel is not None else None
        secs = getattr(panel, "_sector_colors", None) if panel is not None else None
        if not mini:
            cols = [COL_FAST, COL_FAST, COL_FLAT, COL_SLOW, COL_FAST,
                    COL_FAST, COL_SLOW, COL_FAST]
            mini = [(i / 25.0, (i + 1) / 25.0, cols[i % len(cols)])
                    for i in range(25)]
        if not secs:
            secs = [(0.0, 1 / 3, COL_FAST), (1 / 3, 2 / 3, COL_FAST),
                    (2 / 3, 1.0, COL_SLOW)]
        mh = h * 5.0 / 13.0
        sy = y + h * 7.0 / 13.0
        sh = h * 6.0 / 13.0
        for lo, hi, col in mini:
            x0 = x + w * max(0.0, min(1.0, lo))
            x1 = x + w * max(0.0, min(1.0, hi))
            if x1 - x0 > 0.5:
                _rect(p, x0 + 0.4, y, max(0.5, x1 - x0 - 0.8), mh, col)
        for lo, hi, col in secs:
            x0 = x + w * max(0.0, min(1.0, lo))
            x1 = x + w * max(0.0, min(1.0, hi))
            if x1 - x0 > 0.5:
                _rect(p, x0 + 0.8, sy, max(0.5, x1 - x0 - 1.6), sh, col)
    elif kind == "rpm":
        if str(cell.get("style") or "gt") == "f1":
            _paint_rpm_f1_cell(p, cell, d)
        else:
            _paint_rpm_cell(p, d, x, y, w, fg)
    elif kind == "roadbook":
        _paint_roadbook_cell(p, cell, d)
    elif kind == "line":
        if w >= h:
            _line(p, x, y + h / 2.0, x + w, y + h / 2.0, fg)
        else:
            _line(p, x + w / 2.0, y, x + w / 2.0, y + h, fg)


def _sample_preview_data() -> dict:
    """预览图（仪表选项栏）用的静态样例数据。"""
    return {
        "speed": "213", "time": "1:42.123", "gap": -0.123,
        "lap": 2, "corner": "T14", "bb": "54.5", "rc": "50",
        "turn_no": 14, "turn_no_txt": "T14", "turn_grade": "slow",
        "turn_grade_name": "慢速弯", "turn_dir": "R",
        "turn_dist": 85.0, "turn_dist_txt": "85 m",
        "turn_apex_dist": 112.0, "turn_apex_dist_txt": "112 m",
        "ers": "6", "mode": "1", "drs": True,
        "energy_pct": 0.62, "batt_pct": 0.78,
        "gear": 6, "gear_txt": "6", "gear_count": 8,
        "temps": ["90", "90", "90", "90"],
        "press": ["23", "23", "23", "23"],
        "press_f": [23.0, 23.0, 23.0, 23.0],
        "rpm": 6500, "max_rpm": 8000,
        "rpm_pct": 81.25, "rpm_pct_txt": "81%",
        "tc": 2, "abs": 2,
        "fastest_txt": "1:33.983", "predicted_txt": "1:33.860",
        "fastest_s": 93.983, "predicted_s": 93.86,
        # 派生显示文本（格子「显示数据」的 source；2026-12-20 格子化）
        "gap_txt": "-0.123", "lap_txt": "2 LAP", "rc_txt": "RC:50",
        "bb_txt": "BB:54.5", "ers_txt": "ERS: 6", "eb_txt": "EB:1",
        "energy_txt": "62%", "batt_txt": "78%", "drs_txt": "DRS",
        "tc_txt": "2", "abs_txt": "2",
        "temp_fl": "90", "temp_fr": "90", "temp_rl": "90", "temp_rr": "90",
        "press_fl": "23.0", "press_fr": "23.0", "press_rl": "23.0",
        "press_rr": "23.0",
    }


def preview_pixmap(style: str = "f1", width: int = 140, cells=None) -> QPixmap:
    """生成某风格的静态样例预览图（仪表选项栏显示「名字+预览图」用）。

    cells 给了就用这套自定义格子（`[]` = 空白仪表）；None = 内置默认预设。
    （2026-12-21：实时页仪表选择栏要显示各自定义仪表的预览）
    """
    height = max(1, int(round(width * H / W)))
    pm = QPixmap(width, height)
    pm.fill(QColor(0, 0, 0))
    w = DashPanel()
    w._style = style if style in ("f1", "gt") else "f1"
    if cells is not None:
        w.set_custom_presets({w._style: cells})
    w._data = _sample_preview_data()
    cols = [COL_FAST, COL_FAST, COL_FLAT, COL_SLOW, COL_FAST,
            COL_FAST, COL_SLOW, COL_FAST]
    w._mini_colors = [(i / 25.0, (i + 1) / 25.0, cols[i % len(cols)])
                      for i in range(25)]
    w._sector_colors = [(0.0, 1 / 3, COL_FAST), (1 / 3, 2 / 3, COL_FAST),
                        (2 / 3, 1.0, COL_SLOW)]
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(width / W, width / W)
    w._paint_main(p)
    p.end()
    return pm


class DashPanel(QWidget):
    """实时仪表控件（自绘）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(359, 239)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(),
                           self.sizePolicy().verticalPolicy())
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)

        self._live = None
        self._state = "off"            # off | loading | main
        self._style = "f1"             # 仪表风格：f1 | gt
        self._hidden_dash: set[str] = set()   # 隐藏的显示项（"f1.speed" / "gt.rpm"…）
        self._custom_layouts: dict = {}       # 自定义预设 {style: cells|None}
        self._loading_until = 0.0
        self._data: dict = {}
        self._prev_params: dict = {}
        self._overlay: tuple[str, str, float] | None = None

        # 参照圈（历史最快）
        self._ref_lap = None
        self._ref_resampled = None     # interp_at_progress 的结果 dict
        self._ref_mini = None          # [(lo, hi, duration)] 25 段
        self._hist_sectors: list[float] = []
        self._corners = None
        self._lap_len = 0.0

        # 当前圈分段状态
        self._prev_sector = None
        self._prev_cl = None
        self._sec_times: dict[int, float] = {}
        self._mini_colors: list[tuple[float, float, QColor]] = []
        self._sector_colors: list[tuple[float, float, QColor]] = []
        # 车辆配置（2026-12-18 加：按实际挡位数 / MAX_KJ_PER_LAP 计可用电量）
        self._gear_count: int | None = None
        self._gear_seen = 0
        self._ers_quota_kj: float | None = None
        self._record_sectors: list[float] = []
        self._track = ""
        self._ref_try_t = 0.0

    # ------------------------------------------------------------ 状态机
    def on_connected(self, live) -> None:
        """连接游戏：先显示 loading 页，LOADING_SECONDS 后切主界面。"""
        self._live = live
        self._state = "loading"
        self._loading_until = time.monotonic() + LOADING_SECONDS
        self._data = {}
        self._overlay = None
        self._prev_params = {}
        self._reset_refs()
        self._prev_sector = None
        self._prev_cl = None
        self._sec_times = {}
        self._mini_colors = []
        self._sector_colors = []
        self.update()

    def set_style(self, style: str) -> None:
        """切换仪表风格（f1 / gt）。主窗口的选项栏和悬浮窗同步调用。"""
        style = style if style in ("f1", "gt") else "f1"
        if style == self._style:
            return
        self._style = style
        self.update()

    @property
    def style(self) -> str:
        return self._style

    def set_hidden_items(self, items) -> None:
        """按设置隐藏显示项（key 形如 'f1.speed' / 'gt.rpm'）；空 = 全显示。"""
        self._hidden_dash = {str(x) for x in (items or ())}
        self.update()

    def _vis(self, style: str, key: str) -> bool:
        """某个显示项是否可见（style = f1 / gt，key 见 DASH_ITEMS）。"""
        return f"{style}.{key}" not in self._hidden_dash

    def set_custom_presets(self, layouts) -> None:
        """自定义仪表预设：{style: cells 列表 | None}；None = 用内置默认预设。

        格子经 core.dash_layout.sanitize_preset 清洗（非法/重叠的丢弃）。
        """
        out: dict = {}
        if isinstance(layouts, dict):
            for st in ("f1", "gt"):
                cells = layouts.get(st)
                if isinstance(cells, list):
                    p = sanitize_preset({"name": st, "cells": cells})
                    out[st] = p["cells"] if p is not None else None
        self._custom_layouts = out
        self.update()

    def _active_cells(self, style: str) -> list:
        """当前生效的格子列表：自定义预设优先，否则内置默认预设。"""
        if style in (self._custom_layouts or {}):
            lay = self._custom_layouts[style]
            if lay is not None:
                return lay
        return DEFAULT_PRESETS.get(style, DEFAULT_PRESETS["f1"])["cells"]

    def on_disconnected(self) -> None:
        self._live = None
        self._state = "off"
        self._data = {}
        self._overlay = None
        self._reset_refs()
        self.update()

    def _reset_refs(self):
        self._ref_lap = None
        self._ref_resampled = None
        self._ref_mini = None
        self._hist_sectors = []
        self._corners = None
        self._lap_len = 0.0
        self._gear_count = None
        self._gear_seen = 0
        self._ers_quota_kj = None
        self._record_sectors = []
        self._track = ""
        self._ref_try_t = 0.0

    def _prepare(self) -> None:
        """loading 结束时调用：算弯道 + 读车辆配置 + 读历史最快参照圈。"""
        live = self._live
        if live is None:
            return
        # 弯道（AI 线，需要 AC 目录；找不到返回空列表）
        try:
            from core.corners import corners_for_session
            self._corners = corners_for_session(live)
        except Exception:
            self._corners = []
        # 路书距离用：赛道（AI 线）总长 m
        try:
            from core.ai_line import ai_line_for_session
            _ai = ai_line_for_session(live)
            self._lap_len = float(_ai.length()) if _ai is not None else 0.0
        except Exception:
            self._lap_len = 0.0

        st = getattr(live, "static", None)
        self._track = getattr(st, "track", "") or ""
        car = getattr(st, "carModel", "") or ""
        # 车辆 data 配置：实际挡位数 / 每圈可用 ERS 能量（kJ）
        # （2026-12-18 加：AC 共享内存没有这两个字段，只能读车辆文件）
        self._gear_count = car_gear_count(car)
        self._ers_quota_kj = car_max_kj_per_lap(car)
        self._load_history_ref(live)

    def _load_history_ref(self, live) -> None:
        """找历史最快圈的参照帧：records/best 单圈文件（找不到退回同键采集文件）。"""
        ref = None
        try:
            from core.records import (best_file_for, load_records,
                                      session_key, get_record)
            key0 = session_key(live)
            recs = load_records()
            key = key0 if key0 in recs else self._fuzzy_key(live, recs)
            if key is None:
                key = key0
            rec = get_record(recs, key)
            self._record_sectors = [float(v) for v in (rec.get("sectors") or [])]
            from core.session import load_session
            p = best_file_for(key)
            if p is not None and p.exists():
                s = load_session(p)
                cand = [l for l in s.laps if l.frames]
                if cand:
                    ref = cand[0]
            if ref is None and rec.get("file"):
                fp = Path(str(rec["file"]))
                if fp.exists():
                    s = load_session(fp)
                    cand = [l for l in s.laps if l.valid and l.frames]
                    target = float(rec.get("lap") or 0.0)
                    if cand and target > 0:
                        near = min(cand, key=lambda l: abs(l.lap_time_s - target))
                        if abs(near.lap_time_s - target) <= 0.5:
                            ref = near
        except Exception:
            ref = None
        if ref is not None and len(getattr(ref, "frames", [])) > 5:
            self._set_ref(ref, self._record_sectors or None)

    def _fuzzy_key(self, live, recs: dict) -> str | None:
        """
        记录键与当前 static 的赛道名可能有版本差异（如 `spa` 与
        `spa_f1_2026`），精确键找不到时按「同车型 + 同布局 + 赛道名
        互为前缀」找一条可用记录。
        """
        try:
            st = live.static
            car = (st.carModel or "").strip().lower()
            track = (st.track or "").strip().lower()
            cfg = (st.trackConfiguration or "").strip().lower()
            for k in recs:
                if "|" not in k:
                    continue
                name, c = k.rsplit("|", 1)
                if c.strip().lower() != car:
                    continue
                parts = name.split("/", 1)
                t = parts[0].strip().lower()
                lay = parts[1].strip().lower() if len(parts) > 1 else ""
                if lay != cfg:
                    continue
                if t == track or (t and track and
                                  (track.startswith(t) or t.startswith(track))):
                    return k
        except Exception:
            pass
        return None

    def _set_ref(self, lap, record_sectors=None, tail=None) -> None:
        """设置参照圈：重采样时间表 + 25 段 mini + 分段历史。"""
        try:
            from core.session import interp_at_progress
            d = interp_at_progress(lap, 600)
            if not d:
                return
            self._ref_lap = lap
            self._ref_resampled = d
            self._ref_mini = None
            try:
                from core.mini_sector import N_MINI, build
                ms = build(lap, N_MINI, track=self._track)
                if ms is not None:
                    self._ref_mini = [(s.ncp_lo, s.ncp_hi, s.duration)
                                      for s in ms.segments]
            except Exception:
                pass
            hist = [float(v) for v in (record_sectors or [])]
            if not hist or not any(v > 0 for v in hist):
                try:
                    # 有 tail（下一圈开头几帧）才能读到末段 S3 用时
                    from core.session import lap_sectors
                    sec = lap_sectors(lap, tail, self._track)
                    hist = [float(v) for v in (sec or [])]
                except Exception:
                    hist = []
            if hist and any(v > 0 for v in hist):
                self._hist_sectors = hist
        except Exception:
            pass

    def _refresh_ref(self, live, now: float) -> None:
        """
        每次 tick 抽查参照圈：没有历史记录 / 本次会话出现更快的完整圈时更新。

        ⚠ 为什么必须动态刷新（2026-12-18 用户实测：差距与 sector 不显示）
        -----------------------------------------------------------------
        旧实现只在 loading 结束时读一次历史记录；如果那门课/车还没有历史
        记录、或开采集时还没跑完一圈，_prepare 拿不到参照圈，之后就**永远
        是 None** —— 即使后来跑出完整圈也不显示差距/sector。现在每秒检查
        一次 live.best_lap()，出现就设成参照圈。
        """
        if now - self._ref_try_t < 1.0:
            return
        self._ref_try_t = now
        try:
            best = live.best_lap()
        except Exception:
            best = None
        if best is None or len(getattr(best, "frames", [])) < 5:
            return
        cur = self._ref_lap
        try:
            cur_t = float(cur.lap_time_s) if cur is not None else None
        except Exception:
            cur_t = None
        if cur_t is None or float(best.lap_time_s) < cur_t - 1e-3:
            tail = None
            try:
                laps = list(getattr(live, "laps", None) or [])
                for i, l in enumerate(laps):
                    if l is best:
                        if i + 1 < len(laps):
                            tail = laps[i + 1].frames[:8]
                        else:
                            cp = live.current_lap_partial()
                            tail = cp.frames[:8] if cp is not None else None
                        break
            except Exception:
                tail = None
            self._set_ref(best, self._record_sectors or None, tail)

    # ------------------------------------------------------------ 每帧刷新
    def tick(self, live) -> None:
        """GUI 定时器每 100ms 调用一次。"""
        if live is None:
            return
        now = time.monotonic()
        if self._state == "loading" and now >= self._loading_until:
            self._prepare()
            self._state = "main"
        if self._state == "main":
            self._refresh_ref(live, now)
        self._collect(live, now)
        self.update()

    def _collect(self, live, now: float) -> None:
        st = live.stats() if hasattr(live, "stats") else {}
        f = st.get("latest")
        extra = getattr(live, "extra", None) or {}
        if not isinstance(extra, dict):
            extra = {}
        cur = None
        try:
            cur = live.current_lap_partial()
        except Exception:
            cur = None

        d: dict = self._data or {}
        d["speed"] = f"{f.kmh:.0f}" if f is not None else "--"
        # 计时：游戏 iCurrentTime（权威）→ 退到墙钟当前圈时长
        t_ms = extra.get("current_time_ms", 0)
        if t_ms and t_ms > 0:
            elapsed = float(t_ms) / 1000.0
        elif cur is not None:
            elapsed = float(cur.lap_time_s)
        else:
            elapsed = 0.0
        d["time"] = self._fmt_time(elapsed)

        # 当前圈号
        cl = extra.get("completedLaps", -1)
        if cl is not None and cl >= 0:
            d["lap"] = int(cl) + 1
        elif cur is not None:
            d["lap"] = int(cur.index)
        else:
            d["lap"] = 1

        # 弯道（当前所在弯；不在弯里就显示下一个）+ 路书数据（弯号/类型/方向/距离）
        _ncp = getattr(f, "ncp", 0.0) if f is not None else 0.0
        d["corner"] = self._corner_text(_ncp)
        if f is not None:
            try:
                d.update(self._turn_info(_ncp, "entry"))
                _ta = self._turn_info(_ncp, "apex")
                d["turn_apex_dist"] = _ta.get("turn_dist")
                d["turn_apex_dist_txt"] = _ta.get("turn_dist_txt")
            except Exception:
                pass
        else:
            d.update({"turn_no": None, "turn_no_txt": "T--", "turn_grade": "",
                      "turn_grade_name": "", "turn_dir": "",
                      "turn_dist": None, "turn_dist_txt": "--",
                      "turn_apex_dist": None, "turn_apex_dist_txt": "--"})

        # 差距（与历史最快圈按进度比较）
        d["gap"] = self._gap(cur, elapsed)

        # 控制参数
        bb = extra.get("brakeBias")
        d["bb"] = f"{float(bb) * 100:.1f}" if bb is not None else "--"
        rc = extra.get("ersRecoveryLevel")
        d["rc"] = f"{int(rc) * 10}" if rc is not None else "--"
        ers = extra.get("ersPowerLevel", getattr(f, "ersPowerLevel", None)
                        if f is not None else None)
        d["ers"] = f"{int(ers)}" if ers is not None else "--"
        mode = extra.get("engineBrake")
        d["mode"] = f"{int(mode)}" if mode is not None else "--"

        # DRS
        drs_v = extra.get("drs", 0.0)
        d["drs"] = bool(f is not None and float(drs_v) > 0.5)

        # 单圈可用电量（左蓝条）：
        #   AC 共享内存 physics.kersCurrentKJ（偏移 336）= **本圈已用 ERS kJ**
        #   （2026-12-18 实测 monza 0→4000 单调递增）；
        #   车辆 data/ers.ini 的 MAX_KJ_PER_LAP = 每圈上限。
        #   剩余 = MAX_KJ_PER_LAP - kersCurrentKJ。
        #   ⚠ 之前用 ersCharge 逐帧下降累计是错的（充放电循环会重复计数，
        #   实测一跑就显示 0%）；配额字段只在车辆文件里，遥测里没有。
        quota = self._ers_quota_kj
        spent = extra.get("kersCurrentKJ")
        if quota and quota > 0 and spent is not None:
            d["energy_pct"] = max(0.0, min(1.0,
                                           (quota - float(spent)) / quota))
            d["energy_src"] = "ers"
        else:
            fuel = extra.get("fuel")
            maxfuel = extra.get("maxFuel")
            if fuel is not None and maxfuel and float(maxfuel) > 0:
                d["energy_pct"] = max(0.0, min(1.0,
                                               float(fuel) / float(maxfuel)))
                d["energy_src"] = "fuel"
            else:
                d["energy_pct"] = None
                d["energy_src"] = ""
        d["fuel_pct"] = d["energy_pct"]
        hybrid = bool(getattr(getattr(live, "static", None), "hasHybrid", False))
        if hybrid:
            ch = extra.get("ersCharge")
            if ch is None and f is not None:
                ch = f.ersCharge
            d["batt_pct"] = max(0.0, min(1.0, float(ch))) if ch is not None else None
        else:
            d["batt_pct"] = None

        # 挡位
        gv = int(getattr(f, "gear", 0)) if f is not None else 0
        d["gear"] = gv
        d["gear_txt"] = gear_text(gv) if f is not None else "--"
        # 真实挡位数：车辆 drivetrain.ini 的 [GEARS] COUNT；读不到车辆文件
        # 时退回「会话里见过的最高挡」逐帧增长（不再是写死的 8 档）
        self._gear_seen = max(self._gear_seen, gv)
        gc = self._gear_count or max(1, self._gear_seen)
        d["gear_count"] = int(max(1, min(20, gc)))

        # 胎温（白）胎压（蓝）
        d["temps"] = self._tyre_tuple(getattr(f, "tyresCoreTemp", ()) if f else ())
        d["press"] = self._tyre_tuple(getattr(f, "tyresPressure", ()) if f else (),
                                      nd=0)
        # ---- GT 风格 / 通用补充数据（2026-12-18 加）----
        d["rpm"] = int(getattr(f, "rpm", 0) or 0) if f is not None else 0
        st = getattr(live, "static", None)
        d["max_rpm"] = int(getattr(st, "maxRpm", 0) or 0)
        # TC/ABS 档位：2026-12-19 用户要求——不读 assists.ini，改为用共享内存
        # physics.tc / abs 的**滑移率限值**，按同一车型观测到的不同限值
        # 从低到高排序映射为 1、2、3…档（0=关/红底）；见
        # core/car_data.assist_level_rank()，观测值存 records/assists_levels.json。
        try:
            st0 = getattr(live, "static", None)
            car0 = getattr(st0, "carModel", "") or "unknown"
            d["tc"] = assist_level_rank(car0, "tc", extra.get("tc"))
            d["abs"] = assist_level_rank(car0, "abs", extra.get("abs"))
        except Exception:
            d["tc"] = None
            d["abs"] = None
        raw_press = getattr(f, "tyresPressure", ()) if f is not None else ()
        pf = []
        for k in range(4):
            if raw_press is not None and len(raw_press) > k \
                    and raw_press[k] is not None:
                pf.append(float(raw_press[k]))
            else:
                pf.append(None)
        d["press_f"] = pf
        # FASTEST LAP / PREDICTED LAP：最快圈 + 差异（diff）= 预测圈速
        ref = self._ref_lap
        fastest = (float(getattr(ref, "lap_time_s", 0.0) or 0.0)
                   if ref is not None else 0.0)
        d["fastest_s"] = fastest if fastest > 0 else None
        d["fastest_txt"] = (self._fmt_time(fastest)
                            if fastest > 0 else "--")
        gapv = d.get("gap")
        pred = ((fastest + float(gapv))
                if (fastest > 0 and gapv is not None) else None)
        d["predicted_s"] = pred
        d["predicted_txt"] = (self._fmt_time(pred)
                              if (pred is not None and pred > 0) else "--")

        # ---- 派生显示文本（仪表格子「显示数据」的 source；2026-12-20 格子化）----
        d["gap_txt"] = _fmt_gap(d.get("gap"))
        d["lap_txt"] = f"{d.get('lap', 1)} LAP"
        d["rc_txt"] = f"RC:{d.get('rc', '--')}"
        d["bb_txt"] = f"BB:{d.get('bb', '--')}"
        d["ers_txt"] = f"ERS: {d.get('ers', '--')}"
        d["eb_txt"] = f"EB:{d.get('mode', '--')}"
        _ep = d.get("energy_pct")
        d["energy_txt"] = f"{_ep * 100:.0f}%" if _ep is not None else "--"
        _bp = d.get("batt_pct")
        d["batt_txt"] = f"{_bp * 100:.0f}%" if _bp is not None else "--"
        d["drs_txt"] = "DRS" if d.get("drs") else ""
        d["tc_txt"] = gt_level_text(d.get("tc"))
        d["abs_txt"] = gt_level_text(d.get("abs"))
        _rpm = float(d.get("rpm", 0) or 0)
        _rmx = float(d.get("max_rpm", 0) or 0)
        _rp = (max(0.0, min(1.0, _rpm / _rmx)) * 100.0) if _rmx > 0 else 0.0
        d["rpm_pct"] = round(_rp, 2)
        d["rpm_pct_txt"] = f"{_rp:.0f}%"
        _temps = d.get("temps") or ["--"] * 4
        _pf = d.get("press_f") or [None] * 4
        for _k, _nm in enumerate(("fl", "fr", "rl", "rr")):
            d[f"temp_{_nm}"] = _temps[_k] if _k < len(_temps) else "--"
            d[f"press_{_nm}"] = ("%.1f" % float(_pf[_k])
                                 if _k < len(_pf) and _pf[_k] is not None else "--")

        self._data = d
        self._update_sectors(live, f, cur, extra)
        self._update_mini(cur)
        self._check_params(extra, now)

    @staticmethod
    def _fmt_time(sec: float) -> str:
        if sec <= 0:
            return "0:00.000"
        m = int(sec // 60)
        return f"{m}:{sec - m * 60:06.3f}"

    @staticmethod
    def _tyre_tuple(v, nd: int = 0) -> list[str]:
        out = []
        for k in range(4):
            if v is not None and len(v) > k and v[k] is not None:
                out.append(f"{float(v[k]):.{nd}f}")
            else:
                out.append("--")
        return out

    def _corner_text(self, ncp: float) -> str:
        """当前显示的弯号（2026-12-21：经过弯心就切下一个弯）。

        弯内且 ncp <= 弯心（ncp_apex）→ 当前弯；已过弯心或不在弯内 → 下一个弯（可绕圈）。
        """
        cs = self._corners or []
        if not cs:
            return "T--"
        try:
            from core.corners import corner_at, next_corner
            c = corner_at(cs, ncp)
            if c is not None and float(ncp) <= float(c.ncp_apex) + 1e-9:
                return f"T{c.index}"
            c = next_corner(cs, ncp)
            return f"T{c.index}" if c is not None else "T--"
        except Exception:
            return "T--"

    def _turn_info(self, ncp: float, ref: str = "entry") -> dict:
        """路书数据（2026-12-21）：当前/下一个弯的 弯号 / 类型 / 方向 / 距弯道距离。

        目标弯（2026-12-21 用户要求：**经过弯心就切换下一个弯**）：
        当前所在弯且未过弯心（`ncp <= ncp_apex`）→ 当前弯；
        已过弯心或不在弯内 → 下一个弯（`next_corner`，可绕圈）；
        `ref` 距离口径：`"entry"` = 到**入弯点**（`s_start`，默认）；`"apex"` = 到**弯心**
        （`s_apex`）。单位米；已越过目标点 → 0（弯内到弯心还剩 s_apex − s_cur）；
        目标弯在圈首时按绕一圈（+lap_len）计算。
        """
        out = {"turn_no": None, "turn_no_txt": "T--", "turn_grade": "",
               "turn_grade_name": "", "turn_dir": "", "turn_dist": None,
               "turn_dist_txt": "--"}
        cs = self._corners or []
        if not cs:
            return out
        try:
            from core.corners import corner_at, next_corner
            c = corner_at(cs, ncp)
            # 在弯内且未过弯心 → 当前弯；过了弯心（或不在弯内）→ 下一个弯
            use_current = (c is not None
                           and float(ncp) <= float(c.ncp_apex) + 1e-9)
            if not use_current:
                c = next_corner(cs, ncp)
            if c is None:
                return out
            lap_len = float(getattr(self, "_lap_len", 0.0) or 0.0)
            s_target = float(c.s_apex) if str(ref) == "apex" else float(c.s_start)
            if not (lap_len > 0):
                if str(ref) == "apex" and float(c.ncp_apex) > 1e-6:
                    lap_len = float(c.s_apex) / float(c.ncp_apex)
                elif float(c.ncp_start) > 1e-6:
                    lap_len = float(c.s_start) / float(c.ncp_start)
            dist = None
            if use_current:                     # 弯内（未过弯心）
                if lap_len > 0:
                    s_cur = (float(ncp) % 1.0) * lap_len
                if str(ref) == "apex":
                    dist = (max(0.0, s_target - s_cur)
                            if lap_len > 0 else None)
                else:
                    dist = 0.0
            elif lap_len > 0:
                s_cur = (float(ncp) % 1.0) * lap_len
                dist = s_target - s_cur
                if dist < -0.5:                 # 下一弯在圈首 → 加一圈
                    dist += lap_len
                dist = max(0.0, dist)
            if dist is None:
                dtxt = "--"
            elif dist >= 1000.0:
                dtxt = f"{dist / 1000.0:.2f} km"
            elif dist <= 0.05:
                dtxt = "0 m"
            elif dist < 10.0:
                dtxt = f"{dist:.1f} m"
            else:
                dtxt = f"{dist:.0f} m"
            out.update({
                "turn_no": int(c.index),
                "turn_no_txt": f"T{int(c.index)}",
                "turn_grade": str(c.grade),
                "turn_grade_name": str(c.grade_name),
                "turn_dir": str(c.direction),
                "turn_dist": None if dist is None else round(float(dist), 2),
                "turn_dist_txt": dtxt,
            })
        except Exception:
            pass
        return out

    def _gap(self, cur, elapsed: float) -> float | None:
        """当前圈 vs 历史最快圈，同一相对进度的累计时间差（负=更快）。"""
        d = self._ref_resampled
        if cur is None or not d or elapsed <= 0:
            return None
        fs = getattr(cur, "frames", None) or []
        if len(fs) < 3:
            return None
        try:
            from core.session import _unroll_ncp
            xs, _ = _unroll_ncp(fs)
            if len(xs) < 2:
                return None
            prog = float(xs[-1] - xs[0])
            if prog <= 1e-5:
                return None
            # ⚠ 不能用 `arr or []`：numpy 数组的布尔值是 ambiguous
            # （2026-12-18 踩到 —— 异常被 except 吞掉，gap 永远 None）
            raw_ncp = d.get("ncp")
            raw_t = d.get("t")
            if raw_ncp is None or raw_t is None:
                return None
            ncp_r = np.asarray(raw_ncp, dtype=float)
            t_r = np.asarray(raw_t, dtype=float)
            if len(ncp_r) < 3 or len(t_r) != len(ncp_r):
                return None
            ref_t = float(np.interp(min(prog, float(ncp_r[-1])), ncp_r, t_r))
            return float(elapsed - ref_t)
        except Exception:
            return None

    def _update_sectors(self, live, f, cur, extra) -> None:
        """sector 完成时刻追踪 + 三块颜色。"""
        self._sector_colors = []
        if f is None:
            return
        sidx = int(getattr(f, "sector", 0) or 0)
        last_ms = int(getattr(f, "lastSectorMs", 0) or 0)
        cl = extra.get("completedLaps", None)
        lap_changed = (self._prev_cl is not None and cl is not None
                       and cl != self._prev_cl)
        if lap_changed:
            # 跨线：新一圈，清空本圈分段记录
            self._sec_times = {}
            # 同时丢弃上一段状态：新圈第一帧的 lastSectorMs 还是**旧圈**
            # 末段的时间（sector 号从 2 回绕到 0），不能记进新圈的
            # _sec_times，否则新圈 S3 会被误标成已完成（2026-12-18 修）
            self._prev_sector = None
        self._prev_cl = cl if cl is not None else self._prev_cl
        if self._prev_sector is not None and sidx != self._prev_sector:
            if last_ms > 0:
                self._sec_times[self._prev_sector] = last_ms / 1000.0
        self._prev_sector = sidx

        # 三段边界（当前圈；拿不到用默认）
        bounds = [0.0, 1 / 3, 2 / 3, 1.0]
        try:
            from core.mini_sector import sector_bounds
            track = getattr(getattr(live, "static", None), "track", "") or ""
            if cur is not None:
                b = sector_bounds(cur, track)
                if b:
                    bounds = list(b)
        except Exception:
            pass
        if sidx < 0 or sidx > 2 or bounds[2] <= bounds[1] or bounds[1] <= 0:
            bounds = [0.0, 1 / 3, 2 / 3, 1.0]
        for k in range(3):
            t = self._sec_times.get(k)
            hist = (self._hist_sectors[k]
                    if k < len(self._hist_sectors) else 0.0)
            if t is not None and hist > 0:
                col = _color_for_delta(t - hist)
            else:
                col = COL_NEUTRAL
            self._sector_colors.append((bounds[k], bounds[k + 1], col))

    def _update_mini(self, cur) -> None:
        """25 段 mini sector 颜色（已完成段与参照圈比较；未到的按中性）。"""
        self._mini_colors = []
        if cur is None:
            return
        fs = getattr(cur, "frames", None) or []
        if len(fs) < 3:
            return
        try:
            from core.session import _unroll_ncp
            xs, _ = _unroll_ncp(fs)
            if len(xs) < 2:
                return
            rel = np.asarray(xs, dtype=float) - float(xs[0])
            tarr = np.asarray([ff.t - fs[0].t for ff in fs], dtype=float)
            prog = float(rel[-1])
        except Exception:
            return
        ref = self._ref_mini
        if ref:
            edges = ref
        else:
            # 没有参照圈：25 等分、全部中性
            edges = [(i / 25.0, (i + 1) / 25.0, None) for i in range(25)]
        for lo, hi, dur in edges:
            if prog >= hi - 1e-9 and dur is not None and dur > 0:
                try:
                    ta = float(np.interp(lo, rel, tarr))
                    tb = float(np.interp(hi, rel, tarr))
                    col = _color_for_delta((tb - ta) - dur)
                except Exception:
                    col = COL_NEUTRAL
            else:
                col = COL_NEUTRAL
            self._mini_colors.append((lo, hi, col))

    # ------------------------------------------------------------ 参数弹窗
    def _check_params(self, extra: dict, now: float) -> None:
        """BB / RC / ERS / EB 变化时全屏显示 1 秒（参考 bb/rc/mode/ers 图）。"""
        if self._state != "main":
            return
        vals = {
            "BB": extra.get("brakeBias"),
            "RC": extra.get("ersRecoveryLevel"),
            "ERS": extra.get("ersPowerLevel"),
            "EB": extra.get("engineBrake"),
        }
        if not self._prev_params:
            self._prev_params = dict(vals)
            return
        for key, v in vals.items():
            pv = self._prev_params.get(key)
            if v is None or pv is None:
                continue
            if v != pv:
                if key == "BB":
                    txt = f"{float(v) * 100:.1f}"
                elif key == "RC":
                    txt = f"{int(v) * 10}"
                elif key == "ERS":
                    txt = f"{int(v)}"
                else:
                    txt = f"{int(v)}"
                self._overlay = (key, txt, now + PARAM_DISPLAY_SECONDS)
        self._prev_params = dict(vals)

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, ev) -> None:                        # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor(0, 0, 0))

        if self._state == "off":
            self._paint_off(p)
            p.end()
            return
        if self._state == "loading":
            self._paint_loading(p)
            p.end()
            return

        now = time.monotonic()
        if self._overlay is not None and now < self._overlay[2]:
            self._paint_overlay(p, self._overlay[0], self._overlay[1])
            p.end()
            return

        # 按 359×239 设计坐标等比缩放、居中
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            p.end()
            return
        s = min(w / W, h / H)
        ox = (w - W * s) / 2.0
        oy = (h - H * s) / 2.0
        p.save()
        p.translate(ox, oy)
        p.scale(s, s)
        self._paint_main(p)
        p.restore()
        p.end()

    def _paint_off(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        s = min(w / W, h / H) if w and h else 1.0
        p.save()
        p.translate((w - W * s) / 2, (h - H * s) / 2)
        p.scale(s, s)
        _text(p, (0, 85, W, 40), "Not Connected", COL_RED, 22)
        _text(p, (0, 125, W, 40), "to Game", COL_RED, 22)
        p.restore()

    def _paint_loading(self, p: QPainter) -> None:
        st = getattr(self._live, "static", None) if self._live else None
        track = (getattr(st, "track", "") or "").strip() or "--"
        car = (getattr(st, "carModel", "") or "").strip() or "--"
        w, h = self.width(), self.height()
        s = min(w / W, h / H) if w and h else 1.0
        p.save()
        p.translate((w - W * s) / 2, (h - H * s) / 2)
        p.scale(s, s)
        _text(p, (0, 30, W, 44), "TRACK", COL_WHITE, 26)
        _text(p, (0, 78, W, 44), track, COL_WHITE, 26)
        _text(p, (0, 128, W, 44), "CAR", COL_WHITE, 26)
        _text(p, (0, 176, W, 44), car, COL_WHITE, 26)
        p.restore()

    def _paint_overlay(self, p: QPainter, key: str, value: str) -> None:
        w, h = self.width(), self.height()
        s = min(w / W, h / H) if w and h else 1.0
        p.save()
        p.translate((w - W * s) / 2, (h - H * s) / 2)
        p.scale(s, s)
        p.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0))
        p.fillRect(QRectF(0, 0, 120, H), QColor(176, 176, 176))
        _text(p, (0, 0, 120, H), key, QColor(0, 0, 0), 30)
        _text(p, (120, 0, W - 120, H), value, COL_WHITE, 56)
        gap = (self._data or {}).get("gap")
        gp = _fmt_gap(gap)
        gc = gap_color(gap)
        _text(p, (W - 100, 6, 90, 20), gp, gc, 13, align=Qt.AlignRight | Qt.AlignTop)
        p.restore()

    def _paint_main(self, p: QPainter) -> None:
        """按当前风格的活动预设（自定义或内置默认）逐格绘制。"""
        style = self._style if self._style in ("f1", "gt") else "f1"
        cells = self._active_cells(style)
        d = self._data or {}
        for c in cells:
            item = c.get("item")
            if item and not self._vis(style, item):
                continue
            _paint_cell(p, c, d, self)

    # ------------------------------------------------------------ 测试辅助
    @property
    def state(self) -> str:
        return self._state

    def force_main(self) -> None:
        """跳过 loading（自检用）。"""
        if self._state == "loading":
            self._prepare()
            self._state = "main"
            self.update()


class DashFloatWindow(QWidget):
    """
    置顶的独立仪表悬浮窗（2026-12-18 用户要求）。

    - 置顶：`Qt.WindowStaysOnTopHint`
    - **无边框**（`FramelessWindowHint`）：不显示标题栏/最小化关闭按钮
      （2026-12-18 用户指出红框部分不要）
    - 锁定比例：359:239（`resizeEvent` 强制等比；鼠标拖四边/四角调整
      大小时也按等比重算）
    - 无边框后的交互：按住内部拖动窗口；拖边缘/角落调大小；
      右键菜单「关闭悬浮窗」或 Esc 关闭
    - 关窗时回调 `on_closed`，LivePanel 用它把「仪表模式」勾选取消
    """

    EDGE = 10          # 边缘拖拽热区（px）

    def __init__(self, parent=None):
        super().__init__(None)
        self.setWindowTitle("AC 实时仪表")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint
                            | Qt.FramelessWindowHint)
        min_w = 240
        self.setMinimumSize(min_w, int(round(min_w * H / W)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.dash = DashPanel(self)
        # 鼠标事件让给窗口本身（无边框后拖拽/右键都在窗口层处理）
        self.dash.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.dash)
        self.on_closed = None
        self._ratio_guard = False
        self._drag = None
        self.setMouseTracking(True)
        self.resize(718, 478)

    # ------------------------------------------------------------ 鼠标交互
    def _edges_at(self, pos) -> tuple[bool, bool, bool, bool]:
        m = self.EDGE
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        return (x <= m, x >= w - m, y <= m, y >= h - m)

    @staticmethod
    def _cursor_for(edges):
        l, r, t, b = edges
        if (l or r) and (t or b):
            return (Qt.SizeFDiagCursor if (l and t) or (r and b)
                    else Qt.SizeBDiagCursor)
        if l or r:
            return Qt.SizeHorCursor
        if t or b:
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def mousePressEvent(self, ev) -> None:                  # noqa: N802
        if ev.button() == Qt.RightButton:
            menu = QMenu(self)
            act = menu.addAction("关闭悬浮窗（退出仪表模式）")
            act.triggered.connect(self.close)
            menu.exec(ev.globalPosition().toPoint())
            return
        if ev.button() != Qt.LeftButton:
            return
        edges = self._edges_at(ev.position().toPoint())
        if any(edges):
            self._drag = ("resize", edges, ev.globalPosition().toPoint(),
                          self.geometry())
            self.setCursor(self._cursor_for(edges))
        else:
            self._drag = ("move", ev.globalPosition().toPoint(),
                          self.geometry())
            self.setCursor(Qt.SizeAllCursor)
        ev.accept()

    def mouseMoveEvent(self, ev) -> None:                   # noqa: N802
        gp = ev.globalPosition().toPoint()
        if self._drag is None:
            self.setCursor(self._cursor_for(
                self._edges_at(ev.position().toPoint())))
            return
        kind = self._drag[0]
        if kind == "move":
            start, g = self._drag[1], self._drag[2]
            self.move(g.x() + gp.x() - start.x(),
                      g.y() + gp.y() - start.y())
        else:
            edges, start, g = self._drag[1], self._drag[2], self._drag[3]
            l, r, t, b = edges
            dx = gp.x() - start.x()
            dy = gp.y() - start.y()
            min_w = self.minimumWidth()
            if l or r:
                nw = g.width() + (dx if r else -dx)
            else:
                nh = g.height() + (dy if b else -dy)
                nw = nh * W / H
            nw = max(float(min_w), nw)
            nw = max(nw, float(min_w) * W / H)
            nw = int(round(nw))
            nh = int(round(nw * H / W))
            nx = g.x() + g.width() - nw if l else g.x()
            ny = g.y() + g.height() - nh if t else g.y()
            self.setGeometry(nx, ny, nw, nh)
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:                # noqa: N802
        self._drag = None
        self.setCursor(Qt.ArrowCursor)

    def keyPressEvent(self, ev) -> None:                    # noqa: N802
        if ev.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(ev)

    def resizeEvent(self, ev) -> None:                      # noqa: N802
        super().resizeEvent(ev)
        if self._ratio_guard:
            return
        w = self.width()
        h = self.height()
        if w < 1 or h < 1:
            return
        # 按当前宽高比与 359:239 的偏差：以宽度为准重新算高度
        target_h = int(round(w * H / W))
        if abs(target_h - h) >= 2:
            self._ratio_guard = True
            try:
                self.resize(w, max(self.minimumHeight(), target_h))
            finally:
                self._ratio_guard = False

    def closeEvent(self, ev) -> None:                       # noqa: N802
        cb = self.on_closed
        self.on_closed = None
        if callable(cb):
            try:
                cb()
            except Exception:
                pass
        super().closeEvent(ev)
