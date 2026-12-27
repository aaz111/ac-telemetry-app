"""
赛道俯视对比：多圈轨迹叠在一起，看走线差异。

三种模式
--------
1. **单圈**（默认）：只画第一圈，按速度着色
2. **多圈叠加**：每圈一种颜色，半透明叠加，看走线是否一致
3. **差异**：以最快圈为基准，把其他圈偏离基准的位置用颜色深浅标出来
   —— 这是比较弯道走线最直接的视图

为什么按 ncp 对齐而不是直接叠坐标
--------------------------------
同一条赛道上，不同圈的 x/z 坐标本来就在同一空间里，直接叠是对的。
但"差异"模式要算"这一圈在这个位置比基准圈偏了多少"，
必须先在相同 ncp 上配对，再算两点距离。
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from core.session import Lap, Session, fmt_laptime
from core.corners import GRADE_COLORS as _CORNER_GRADE_COLORS
from .common import quantize_colors
from .qt_plots import (apply_plot_theme, refresh_pg_config, _ColorBar,
                       _PlotBox, _brush, _empty_hint, _hide_hint,
                       _pen, _set_left_label, _speed_scatter, _style_plot,
                       turbo)
from .theme import C, LAP_COLORS

# 差异模式的颜色：偏离越小越冷，越大越热
DIFF_COLORS = ["#4fc3f7", "#66bb6a", "#ffca28", "#ff9800", "#ef5350"]
DIFF_LEVELS = [0.5, 1.5, 3.0, 6.0]      # 米，分档阈值


# ------------------------------------------------------------ 悬停数据字段
# 2026-12-19 用户要求：鼠标触到轨迹时显示该时刻的速度/踏板/ERS 挡位/差距，
# **显示的数据类型以后可能会改** → 统一收在这张表里：
#   (id, fn(h, progress, ctx) -> str | None)；返回 None = 该圈不显示这一项。
# 以后要加字段（如油门、刹车、转速、G），在这里加一个函数 + 表项即可。
def _hover_speed(h, p, ctx):
    return f"速度 {float(np.interp(p, h['rp'], h['kmh'])):.0f} km/h"


def _hover_pedals(h, p, ctx):
    gas = float(np.interp(p, h["rp"], h["gas"])) * 100.0
    brk = float(np.interp(p, h["rp"], h["brake"])) * 100.0
    return f"油门 {gas:.0f}% · 刹车 {brk:.0f}%"


def _hover_ers(h, p, ctx):
    # ERS 挡位：整圈内有改变才显示（2026-12-19 用户要求）
    if not h.get("ers_varies"):
        return None
    v = float(np.interp(p, h["rp"], h["ers"]))
    return f"ERS 挡位 {v:.0f}"


def _hover_gap(h, p, ctx):
    # 差距：只在多轨迹时显示（相对最快圈，同一进度的时间差）
    if not ctx.get("multi"):
        return None
    best = ctx.get("best")
    if best is None or h is best:
        return "差距 0.000 s"
    tb = float(np.interp(p, best["rp"], best["t"]))
    tl = float(np.interp(p, h["rp"], h["t"]))
    return f"差距 {tl - tb:+.3f} s"


HOVER_FIELDS = [
    ("speed", _hover_speed),
    ("pedals", _hover_pedals),
    ("ers", _hover_ers),
    ("gap", _hover_gap),
]


class TrackPanel(QWidget):
    """赛道俯视图：单圈 / 多圈叠加 / 差异三种模式。"""

    MODES = ["单圈", "多圈叠加", "差异"]

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(2)

        # 工具条
        bar = QHBoxLayout()
        bar.setSpacing(8)
        t = QLabel("模式")
        t.setObjectName("Dim")
        bar.addWidget(t)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems(self.MODES)
        self.cmb_mode.setFixedWidth(96)
        self.cmb_mode.currentTextChanged.connect(self._on_mode)
        bar.addWidget(self.cmb_mode)

        # 边界距离叠加（需要 AC 赛道地图）
        self.chk_boundary = QCheckBox("显示边界距离")
        self.chk_boundary.setObjectName("Dim")
        self.chk_boundary.setStyleSheet("")
        self.chk_boundary.toggled.connect(self._on_mode)
        bar.addWidget(self.chk_boundary)

        # AI 中心线（高精度矢量，来自 ai/fast_lane.ai）
        self.chk_ai = QCheckBox("AI 中心线")
        self.chk_ai.setObjectName("Dim")
        self.chk_ai.setStyleSheet("")
        self.chk_ai.setToolTip(
            "叠加 AC 的 ai/fast_lane.ai 中心线（float32 全精度世界坐标，\n"
            "点间距约 1.5 m）。用于对比实际走线与理想线，\n"
            "精度远高于 map.png 的栅格底图。")
        self.chk_ai.toggled.connect(self._on_mode)
        bar.addWidget(self.chk_ai)

        # 弯道标定叠加开关（2026-12-08）。默认开 —— 用户要求"地图上加上
        # 弯道标定结果"。给开关是因为弯区间用 6px 加粗描边，会盖住底图边线，
        # 想细看赛道形状时可以关掉。
        self.chk_corners = QCheckBox("弯道")
        self.chk_corners.setObjectName("Dim")
        self.chk_corners.setStyleSheet("")
        self.chk_corners.setChecked(True)
        self.chk_corners.setToolTip(
            "在赛道图上按分级着色标出识别到的弯区间，弯心标 T 号。\n"
            "红=发夹 橙=慢速 黄=中速 绿=高速 浅蓝=缓弯\n"
            "弯道数据来自 AI 中心线曲率，不需要跑过这条赛道。")
        self.chk_corners.toggled.connect(self._on_mode)
        bar.addWidget(self.chk_corners)

        # 人工弯道标定（2026-12-19）：地图上点选弯起点/终点 → 加人工弯道
        self.btn_calib = QPushButton("标定弯道")
        self.btn_calib.setCheckable(True)
        self.btn_calib.setToolTip(
            "人工弯道标定：在轨迹上依次点击「弯起点」「弯终点」，\n"
            "自动按 AI 线算出弯号与弯道类型（发夹/慢速/中速/高速/缓弯）。\n"
            "再点一次本按钮取消；标定期间单击地图不会触发全屏。")
        self.btn_calib.toggled.connect(self._on_calib_toggled)
        bar.addWidget(self.btn_calib)
        self.btn_calib_clear = QPushButton("清除人工弯道")
        self.btn_calib_clear.setToolTip("清除当前赛道的全部人工弯道")
        self.btn_calib_clear.clicked.connect(self._clear_manual_corners)
        bar.addWidget(self.btn_calib_clear)

        self.lbl_legend = QLabel("")
        self.lbl_legend.setTextFormat(Qt.RichText)
        self.lbl_legend.setObjectName("Legend")
        bar.addWidget(self.lbl_legend)
        bar.addStretch(1)
        lay.addLayout(bar)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.glw = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw)
        row.addWidget(self.glw, 1)
        self.cbar = _ColorBar("km/h")
        row.addWidget(self.cbar, 0)
        lay.addLayout(row, 1)

        self._info = QLabel("")
        self._info.setObjectName("PlotHint")
        lay.addWidget(self._info)

        self._pi = None
        self._empty = None
        self._sess: Session | None = None
        self._laps: list[Lap] = []
        # 点击赛道图 → 全屏（2026-12-08）。与主曲线"点图放大"同一套手感：
        # 点一次占满整页，再点一次还原。通过回调交给主窗口做，
        # 因为这个面板自己不知道"整页"是哪个容器。
        self.on_fullscreen_toggle = None    # callable() 或 None
        self._tmap = None            # TrackMap，有地图时用它当底图
        self._map_img = None         # 深色化的底图 QImage
        self._use_map = True         # 是否启用地图底图
        self._corners_cache = None   # (Session, list[Corner]) 弯道识别缓存
        self._ai = None              # AILine，高精度矢量中心线
        # 悬停提示（2026-12-19）：触到轨迹显示该进度处的数据
        self._hover_lbl = QLabel(self)
        self._hover_lbl.setObjectName("TrackHover")
        self._hover_lbl.setTextFormat(Qt.RichText)
        self._hover_lbl.setStyleSheet(
            "QLabel#TrackHover { background: rgba(24,24,28,235); color: #f2f2f7;"
            " border: 1px solid rgba(130,130,140,220); border-radius: 6px;"
            " padding: 6px 8px; }")
        self._hover_lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._hover_lbl.hide()
        self._hover_all: list[dict] = []     # 所有显示圈：找最近点 + 进度
        self._hover_display: list[dict] = []  # 悬停显示数据的圈（单圈=该圈；多圈=最快≤3）
        self._hover_best = None
        self._hover_multi = False
        # 人工弯道标定状态
        self._calib = False
        self._calib_ncp: list[float] = []
        self._calib_items: list = []
        self.on_corners_changed = None      # 人工弯道变更后的回调（主窗口刷新弯道表）
        self.draw(None, [])

    def restyle(self) -> None:
        """
        主题切换后重绘。

        除了坐标轴颜色，**地图底图也要重做** —— `map_to_qimage()` 按当前
        主题配色（浅色是"浅底深线"，深色是"深底亮线"），缓存键里带了
        主题标识，所以这里清掉旧调用就能拿到新图。
        散点大小也依赖"有没有底图"，重绘走完整 `draw()` 顺带处理。
        """
        t = getattr(self, "_info", None)
        if t is not None:
            t.setObjectName("PlotHint")
            t.setStyleSheet("")
        self.lbl_legend.setObjectName("Legend")
        self.lbl_legend.setStyleSheet("")
        refresh_pg_config()
        apply_plot_theme(self.glw)
        self.draw(getattr(self, "_sess", None), getattr(self, "_laps", []))
        apply_plot_theme(self.glw)
        self.update()

    def _on_mode(self, _txt: str) -> None:
        if self._sess is not None:
            self.draw(self._sess, self._laps)

    # ------------------------------------------------------------ 坐标轴
    def _build_axes(self) -> None:
        self.glw.clear()
        self._pi = self.glw.addPlot(row=0, col=0)
        _style_plot(self._pi, show_x_label=True, xlabel="X (m)")
        _set_left_label(self._pi, "Z (m)")
        # 点击 → 全屏切换（每次重建坐标轴都要重连，clear() 会断掉）
        #
        # ⚠ 不要 `disconnect(self._on_click)`：`glw.clear()` 之后场景
        # 已经换新，旧连接不存在，PySide 会打 RuntimeWarning
        # "Failed to disconnect ... from signal"。直接连就行 ——
        # 每次 `_build_axes` 用的是**新的 scene 对象**，不会重复连接。
        self.glw.scene().sigMouseClicked.connect(self._on_click)
        # 悬停提示（2026-12-19）：每次重建 scene 都要重连
        self.glw.scene().sigMouseMoved.connect(self._on_hover)

    def _on_click(self, ev) -> None:
        """
        点击赛道图 → 通知主窗口切换全屏。

        ⚠ `ev.double` 是**方法**不是属性（pyqtgraph 0.14），
        直接 `getattr(ev, "double", False)` 拿到的是绑定方法、永远为真，
        会把所有点击当双击丢掉 —— 见 HANDOVER 6.31①。
        """
        # 人工弯道标定模式：单击 = 选点（不切全屏）
        if self._calib:
            try:
                self._calib_click(ev)
            except Exception:
                pass
            return
        d = getattr(ev, "double", False)
        try:
            if (d() if callable(d) else d):
                return
        except Exception:
            return
        cb = self.on_fullscreen_toggle
        if callable(cb):
            cb()

    # ------------------------------------------------- 悬停提示（2026-12-19）
    def _hide_hover(self) -> None:
        lbl = getattr(self, "_hover_lbl", None)
        if lbl is not None:
            lbl.hide()

    def _nearest_track_point(self, hx: float, hy: float, tol_px: float = 16.0):
        """鼠标绘图坐标 → 最近轨迹点 (h, frame_idx, dist)；超出容差返回 None。"""
        if not self._hover_all or self._pi is None:
            return None
        vb = self._pi.getViewBox()
        vr = vb.viewRange()
        w_w = max(1.0, float(vb.width()))
        h_h = max(1.0, float(vb.height()))
        pix = max((vr[0][1] - vr[0][0]) / w_w, (vr[1][1] - vr[1][0]) / h_h)
        tol = max(pix * tol_px, 1e-9)
        best = None
        for h in self._hover_all:
            d2 = (h["u"] - hx) ** 2 + (h["v"] - hy) ** 2
            i = int(np.argmin(d2))
            dd = float(d2[i])
            if best is None or dd < best[0]:
                best = (dd, h, i)
        if best is None or best[0] > tol * tol:
            return None
        return best[1], best[2], float(best[0]) ** 0.5

    def _on_hover(self, pos) -> None:
        """鼠标移动：触到轨迹 → 显示该进度处速度/踏板/ERS 挡位/差距。"""
        try:
            if not self._hover_all or self._pi is None:
                self._hide_hover()
                return
            vb = self._pi.getViewBox()
            if not vb.sceneBoundingRect().contains(pos):
                self._hide_hover()
                return
            mp = vb.mapSceneToView(pos)
            hit = self._nearest_track_point(float(mp.x()), float(mp.y()), 16.0)
            if hit is None:
                self._hide_hover()
                return
            h, i, _dist = hit
            p = float(h["rel"][i])
            txt = self._hover_text(p)
            if not txt:
                self._hide_hover()
                return
            self._show_hover(txt, pos)
        except Exception:
            self._hide_hover()

    def _hover_text(self, p: float) -> str:
        """按进度 p 组装悬停文本（HTML）。字段表见模块级 HOVER_FIELDS。"""
        rows = []
        ctx = {"best": self._hover_best, "multi": self._hover_multi}
        for h in self._hover_display:
            lap = h["lap"]
            parts = []
            for _fid, fn in HOVER_FIELDS:
                try:
                    s = fn(h, p, ctx)
                except Exception:
                    s = None
                if s:
                    parts.append(s)
            if not parts:
                continue
            col = h.get("color") or C["text"]
            rows.append(f"<span style='color:{col}'>■</span> "
                        f"<b>第{lap.index}圈</b> {fmt_laptime(lap.lap_time_s)}｜"
                        + "　".join(parts))
        return "<br>".join(rows)

    def _show_hover(self, txt: str, scene_pos) -> None:
        lbl = self._hover_lbl
        lbl.setText(txt)
        lbl.adjustSize()
        try:
            pt = self.glw.mapFromScene(scene_pos)
            pt = self.glw.mapTo(self, pt)
            x = pt.x() + 18
            y = pt.y() + 16
        except Exception:
            x, y = 24, 24
        x = max(6, min(x, self.width() - lbl.width() - 6))
        y = max(6, min(y, self.height() - lbl.height() - 6))
        lbl.move(x, y)
        lbl.show()
        lbl.raise_()

    def _prepare_hover(self) -> None:
        """
        为鼠标悬停准备数据（2026-12-19）。

        - `_hover_all`：**所有显示圈**的绘图坐标 + 进度（用于找最近点）；
        - `_hover_display`：悬停显示数据的圈 —— 单圈模式 = 该圈；
          多圈叠加/差异 = 按圈速升序取**最快三圈**；
        - 每圈按 `rel`（本圈展开进度）存 t/kmh/gas/brake/ersPowerLevel；
          `ers_varies` 标记整圈 ERS 挡位是否有变化（无变化就不显示）。
        """
        self._hover_all = []
        self._hover_display = []
        self._hover_best = None
        self._hover_multi = False
        laps = list(self._laps or [])
        if not laps or self._sess is None:
            return
        mode = self.cmb_mode.currentText()
        multi = mode != "单圈"
        order = {id(l): k for k, l in enumerate(laps)}
        if multi:
            cands = [l for l in laps if len(l.frames) >= 5]
            show = sorted(cands, key=lambda l: l.lap_time_s)[:3]
        else:
            show = [laps[0]]
        show_ids = {id(l) for l in show}

        def build(lap, with_data: bool):
            fs = lap.frames
            if len(fs) < 5:
                return None
            x = np.asarray([f.x for f in fs], dtype=float)
            z = np.asarray([f.z for f in fs], dtype=float)
            u, v, _ = self._to_plot(x, z)
            ncp = np.asarray([f.ncp for f in fs], dtype=float)
            base = 0.0
            prev = ncp[0]
            unr = []
            for val in ncp:
                if val < prev - 0.5:
                    base += 1.0
                unr.append(base + val)
                prev = val
            rel = np.asarray(unr, dtype=float) - unr[0]
            h = {"lap": lap, "u": u, "v": v, "rel": rel, "ncp": ncp}
            if with_data:
                keep = np.concatenate(([True], np.diff(rel) > 1e-9))
                rp = rel[keep]
                t0 = float(fs[0].t)

                def col(key):
                    return np.asarray([float(getattr(f, key, 0.0) or 0.0)
                                       for f in fs], dtype=float)[keep]

                h["rp"] = rp
                h["t"] = (np.asarray([f.t for f in fs], dtype=float)[keep]
                          - t0)
                h["kmh"] = col("kmh")
                h["gas"] = col("gas")
                h["brake"] = col("brake")
                h["ers"] = col("ersPowerLevel")
                h["ers_varies"] = bool(
                    h["ers"].size > 1 and float(np.ptp(h["ers"])) > 1e-9)
                k0 = order.get(id(lap), 0)
                h["color"] = LAP_COLORS[k0 % len(LAP_COLORS)]
            return h

        for lap in laps:
            h = build(lap, id(lap) in show_ids)
            if h is not None:
                self._hover_all.append(h)
        disp = [h for h in self._hover_all if id(h["lap"]) in show_ids]
        disp.sort(key=lambda h: h["lap"].lap_time_s)
        self._hover_display = disp
        self._hover_best = disp[0] if disp else None
        self._hover_multi = bool(multi)

    # ------------------------------------------------- 人工弯道标定（2026-12-19）
    def _on_calib_toggled(self, checked: bool) -> None:
        self._calib = bool(checked)
        self._calib_ncp = []
        self._clear_calib_marks()
        if self._calib:
            self._info.setText(
                "人工弯道标定：在轨迹上依次点击「弯起点」「弯终点」；"
                "再点一次「标定弯道」取消")
            self._hide_hover()
        elif self._sess is not None:
            self.draw(self._sess, self._laps)

    def _clear_calib_marks(self) -> None:
        for it in getattr(self, "_calib_items", []):
            try:
                self._pi.removeItem(it)
            except Exception:
                pass
        self._calib_items = []

    def _mark_calib(self, u: float, v: float, label: str) -> None:
        if self._pi is None:
            return
        sp = pg.ScatterPlotItem(x=[float(u)], y=[float(v)], size=11,
                                symbol="t", brush=_brush("#ffd60a"))
        sp.setZValue(31)
        self._pi.addItem(sp)
        txt = pg.TextItem(label, color="#ffd60a", anchor=(0.5, 1.5))
        txt.setPos(float(u), float(v))
        txt.setZValue(32)
        self._pi.addItem(txt)
        self._calib_items.extend([sp, txt])

    def _calib_click(self, ev) -> None:
        """标定点击：第 1 次存弯起点、第 2 次存弯终点 → 保存重画。"""
        if self._sess is None or self._pi is None:
            return
        try:
            sc = ev.scenePos()
            mp = self._pi.getViewBox().mapSceneToView(sc)
        except Exception:
            return
        hit = self._nearest_track_point(float(mp.x()), float(mp.y()), 26.0)
        if hit is None:
            self._info.setText("人工弯道标定：请点在轨迹上（靠近轨迹线）")
            return
        h, i, _ = hit
        ncp = float(h["ncp"][i])
        if not self._calib_ncp:
            self._calib_ncp = [ncp]
            self._mark_calib(h["u"][i], h["v"][i], "起点")
            self._info.setText(
                f"人工弯道标定：起点 ncp {ncp * 100:.1f}% 已选，请点击弯终点")
            return
        a, b = sorted((self._calib_ncp[0], ncp))
        if b - a < 0.002:
            self._calib_ncp = []
            self._clear_calib_marks()
            self._info.setText("人工弯道标定：起终点太近/相同，请重新点击起点")
            return
        st = self._sess.static
        try:
            from core.corners import save_manual_range
            ok = save_manual_range(st.track,
                                   getattr(st, "trackConfiguration", "") or "",
                                   a, b)
        except Exception:
            ok = False
        self._calib_ncp = []
        self._clear_calib_marks()
        self._calib = False
        if self.btn_calib.isChecked():
            self.btn_calib.blockSignals(True)
            self.btn_calib.setChecked(False)
            self.btn_calib.blockSignals(False)
        if not ok:
            self._info.setText("人工弯道标定：保存失败（区间无效或写盘失败）")
            return
        self._corners_cache = None
        self.draw(self._sess, self._laps)
        cb = getattr(self, "on_corners_changed", None)
        if callable(cb):
            try:
                cb(self._sess)
            except Exception:
                pass
        self._info.setText(self._manual_result_text(a, b))

    def _manual_result_text(self, a: float, b: float) -> str:
        msg = f"已添加人工弯道：ncp {a * 100:.1f}% → {b * 100:.1f}%"
        cached = getattr(self, "_corners_cache", None)
        if cached is not None and cached[0] is self._sess:
            for c in cached[1]:
                if (getattr(c, "source", "") == "manual"
                        and abs(c.ncp_start - a) < 0.01
                        and abs(c.ncp_end - b) < 0.01):
                    msg += (f"  → T{c.index} · {c.grade_name} · "
                            f"R{c.radius_min:.0f}m · {c.direction}")
                    break
        return msg

    def _clear_manual_corners(self) -> None:
        if self._sess is None:
            return
        st = self._sess.static
        try:
            from core.corners import clear_manual_ranges
            n = clear_manual_ranges(st.track,
                                    getattr(st, "trackConfiguration", "") or "")
        except Exception:
            n = 0
        if n <= 0:
            self._info.setText("当前赛道没有人工弯道")
            return
        self._corners_cache = None
        self.draw(self._sess, self._laps)
        cb = getattr(self, "on_corners_changed", None)
        if callable(cb):
            try:
                cb(self._sess)
            except Exception:
                pass
        self._info.setText(f"已清除 {n} 个本赛道人工弯道")

    def draw(self, sess: Session | None, laps: list[Lap]) -> None:
        self._sess = sess
        self._laps = laps
        self._hide_hover()
        self._hover_all = []
        self._hover_display = []
        self._hover_best = None
        self._build_axes()
        if not sess or not laps:
            _empty_hint(self)
            self._info.setText("")
            self.lbl_legend.setText("")
            return
        _hide_hint(self)

        # 地图底图：只有当前会话的赛道有 map.png 时才铺
        self._load_map(sess)
        self._draw_map_bg()

        # AI 中心线：高精度矢量，画在地图之上、轨迹之下
        self._load_ai(sess)
        self._draw_ai_line()

        mode = self.cmb_mode.currentText()
        if mode == "单圈":
            self._draw_single(laps[0])
        elif mode == "多圈叠加":
            self._draw_overlay(laps)
        else:
            self._draw_diff(laps)

        # 弯道标定叠加（2026-12-08）：画在最上层，一眼看出每个弯的分级。
        # 放在最后画 —— 它要比轨迹更显眼，否则会被散点盖住。
        self._draw_corners()
        # 悬停数据（2026-12-19）：画完再准备，鼠标一动即可查
        self._prepare_hover()

    def _load_map(self, sess: Session) -> None:
        """加载并缓存当前赛道的地图底图（多候选时按 AI 线/轨迹择优）。"""
        self._tmap = None
        self._map_img = None
        if not self._use_map:
            return
        try:
            from core.track_map import (find_map, map_to_qimage,
                                        ref_points_for_session)
            m = find_map(sess.static.track, sess.static.trackConfiguration,
                         ref_points=ref_points_for_session(sess))
            if m is None:
                return
            self._tmap = m
            if not hasattr(self, "_map_cache") or self._map_cache is None:
                self._map_cache = {}
            # 缓存键要带 source（同赛道不同候选是不同底图）
            # **还要带主题**：map_to_qimage 按当前主题配色，浅色/深色
            # 是两张完全不同的图，不区分的话切主题后仍显示旧配色的底图。
            from .theme import effective_light
            key = (f"{m.track}|{m.layout}|{m.source}"
                   f"|{'light' if effective_light() else 'dark'}")
            if key not in self._map_cache:
                self._map_cache[key] = map_to_qimage(m)
            self._map_img = self._map_cache[key]
        except Exception:
            self._tmap = None
            self._map_img = None

    def _load_ai(self, sess: Session) -> None:
        """
        加载当前赛道的 AI 中心线（ai/fast_lane.ai）。

        这是本项目能拿到的**最高精度**赛道几何：float32 全精度世界坐标，
        monza 3750 点、点间距 1.53 m，没有 map.png 的栅格化误差
        （map.png 全库 0.31~5.00 m/px，中位 1.0）。
        """
        self._ai = None
        if not self.chk_ai.isChecked():
            return
        try:
            from core.ai_line import ai_line_for_session
            self._ai = ai_line_for_session(sess)
        except Exception:
            self._ai = None

    def _draw_ai_line(self) -> None:
        """把 AI 中心线画成一条细虚线，垫在轨迹下面。"""
        ai = self._ai
        if ai is None or ai.n < 2:
            return
        x, z = ai.points[:, 0], ai.points[:, 2]
        u, v, _ = self._to_plot(x, z)
        self._pi.plot(u, v, pen=_pen("#8fa4c0", 1.2, 0.55, Qt.DashLine), z=2)

    # ------------------------------------------------------- 弯道标定叠加
    # 弯道分级配色。与 `make_corner_*.py` 出图脚本一致（红/橙/黄/绿/浅蓝），
    # 刻意避开成绩四色（紫/绿/黄/青）—— 那套已经在圈次表和 sector 条上用着，
    # 同一屏两套语义冲突会看不出谁是谁。
    # 弯道分级配色（红/橙/黄/绿/浅蓝）——与路书弯道类型图标共用
    # `core.corners.GRADE_COLORS` 单一来源（2026-12-21）
    CORNER_COLORS = dict(_CORNER_GRADE_COLORS)

    def _draw_corners(self) -> None:
        """
        把弯道标定结果叠在赛道图上（2026-12-08 用户要求）。

        画法：沿 AI 中心线把每个弯的区间用**分级色加粗描一遍**，
        弯心标 T 号。这样一眼能看出"这个弯多急、在哪"。

        ⚠ 为什么按 AI 线画而不是按遥测轨迹
        ----------------------------------
        弯是 `core/corners` 用 AI 线算出来的，区间以 AI 线点下标给出
        （`i_start/i_end`）。用 AI 线画天然对齐，不需要 ncp 反查。
        遥测轨迹只在有数据时才有，而 AI 线只要 AC 装了就有 ——
        没跑过这条赛道也能看到弯道分布。

        ⚠ 坐标必须走 `_to_plot()`
        -------------------------
        有地图底图时绘图坐标系是**像素**，直接画世界坐标会整体偏移
        （`focus_corner` 就踩过这个，见那里的注释）。
        """
        sess = self._sess
        if sess is None or self._pi is None:
            return
        if not self.chk_corners.isChecked():
            return
        # 缓存：`corners_for_session` 一次要 3~100 ms（长赛道更久），
        # 而 draw 在切圈/切模式/切主题时都会跑。按 Session 对象身份缓存。
        cached = getattr(self, "_corners_cache", None)
        if cached is not None and cached[0] is sess:
            cs = cached[1]
        else:
            try:
                from core.corners import corners_for_session
                cs = corners_for_session(sess)
            except Exception:
                cs = []
            self._corners_cache = (sess, cs)
        if not cs:
            return
        try:
            from core.ai_line import ai_line_for_session
            ai = ai_line_for_session(sess)
        except Exception:
            ai = None
        if ai is None or ai.n < 2:
            return

        pts = ai.points
        # 标签避让：相邻弯的弯心可能很近（银石 T4/T5 只隔 20 m），
        # 直接按弯心放会叠在一起看不清。
        placed: list[tuple[float, float]] = []
        for c in cs:
            a = max(0, int(c.i_start))
            b = min(ai.n - 1, int(c.i_end))
            if b - a < 1:
                continue
            seg = pts[a:b + 1]
            u, v, _ = self._to_plot(seg[:, 0], seg[:, 2])
            col = self.CORNER_COLORS.get(c.grade, "#ffcc00")
            # 加粗描边（在轨迹之上，z=15），让弯区间在底图上跳出来
            self._pi.plot(u, v, pen=_pen(col, 6.0, 0.85), z=15)
            # 弯心标 T 号
            k = min(max(int(c.i_apex), 0), ai.n - 1)
            cu, cv, _ = self._to_plot(pts[k, 0], pts[k, 2])
            cu, cv = float(cu), float(cv)
            # 避让：与已放置的标签太近就沿法向挪开
            span = max(float(np.ptp(u)), float(np.ptp(v)), 1.0)
            for _try in range(6):
                if all(abs(cu - p[0]) > span * 0.35 or abs(cv - p[1]) > span * 0.35
                       for p in placed):
                    break
                cu += span * 0.10
                cv += span * 0.10
            placed.append((cu, cv))
            txt = pg.TextItem(f"T{c.index}", color=col, anchor=(0.5, 1.4))
            txt.setPos(cu, cv)
            txt.setZValue(22)
            self._pi.addItem(txt)

    def _draw_map_bg(self) -> None:
        """把地图铺成底图，坐标系用像素，再叠加轨迹。"""
        m, img = self._tmap, self._map_img
        if m is None or img is None:
            return
        from PySide6.QtGui import QImage

        # pg.ImageItem 要求 ndarray，这里把 QImage 转过去
        img2 = img.convertToFormat(QImage.Format_RGBA8888)
        w, h = img2.width(), img2.height()
        ptr = img2.constBits()
        arr = np.frombuffer(ptr, dtype=np.uint8, count=w * h * 4)
        arr = arr.reshape((h, w, 4)).copy()

        # ⚠ 关键坑：pg.ImageItem(arr) 会把数组的 axis0 当成【宽度】。
        # 我们拿到的 arr 是 (height, width, 4)，直接传进去宽高就反了 ——
        # 地图被旋转 90° 且变形，与轨迹完全对不上（实测踩到）。
        # 必须转置成 (width, height, 4) 再传，或者用 setImage 显式指定。
        arr_t = np.transpose(arr, (1, 0, 2)).copy()
        item = pg.ImageItem(arr_t)
        item.setRect(0, 0, w, h)
        item.setZValue(-10)
        self._pi.addItem(item)

        # 坐标与纵横比（这部分试错多次，结论如下）
        #
        # 必须 setAspectLocked(True)：否则 X/Y 比例不一致，地图和轨迹
        # 都会被拉伸 —— 弯道会变成椭圆，走线判读全错。
        #
        # 锁定后 pyqtgraph 会为了匹配窗格比例而扩展较窄的那一维
        # （monza 927x1575 竖长、面板横宽 → X 会扩到 2732）。这是
        # 【正确行为】：图像不变形，只是左右留白。
        #
        # ⚠ 三件事必须都做，缺一不可（实测踩到）：
        #   ① setAspectLocked(True)
        #   ② enableAutoRange(False)  —— setRange 的 disableAutoRange 参数
        #      只管那一次调用，后续 addItem 照样重算范围（HANDOVER 6.12④）
        #   ③ setRange(..., disableAutoRange=True)
        # 少了 ② 的话，后面画轨迹时视图会扩展到轨迹范围，
        # 底图只占左上角一小块，看上去就像"底图没画出来"。
        vb = self._pi.getViewBox()
        vb.setAspectLocked(True)
        vb.enableAutoRange(enable=False)
        vb.setRange(xRange=(0, w), yRange=(h, 0),
                    padding=0, disableAutoRange=True)


    # ------------------------------------------------------------ 单圈
    def _draw_single(self, lap: Lap) -> None:
        fs = lap.frames
        if len(fs) < 5:
            return
        x = np.asarray([f.x for f in fs], dtype=float)
        z = np.asarray([f.z for f in fs], dtype=float)
        kmh = np.asarray([f.kmh for f in fs], dtype=float)
        u, v, _ = self._to_plot(x, z)

        # 用带速度着色的散点（pyqtgraph 没有色标散点的简写，这里自己分档）
        #
        # 尺寸随底图缩放：有地图底图时坐标单位是像素，赛道在图上只有
        # 1.4 m/px 量级的宽度，「显示边界距离」要靠看得见的两条边线。
        # 散点太大会把 1~2 px 的边线整条盖住（实测 6.0 尺寸就会盖住），
        # 所以有底图时缩到 3.4，且半透明。
        idx = quantize_colors(kmh, 24)
        lut = turbo().getLookupTable(0.0, 1.0, 24)
        dot = 3.4 if self._tmap else 4.5
        alpha = 200 if self._tmap else 235
        for kk in range(24):
            m = idx == kk
            if not m.any():
                continue
            c = lut[kk]
            sp = pg.ScatterPlotItem(
                x=u[m], y=v[m], size=dot, pen=None,
                brush=pg.mkBrush(int(c[0]), int(c[1]), int(c[2]), alpha))
            sp.setZValue(5)
            self._pi.addItem(sp)
        self.cbar.set_range(float(kmh.min()), float(kmh.max()))
        self.cbar.setVisible(True)

        self._mark(u[0], v[0], "o", C["gas"], "起点")
        # **终点要用游戏终点线，不能用"这一圈数据的最后一帧"**
        # （2026-12-04 修）。起终点不重合的赛道上两者完全不同：
        # 纽北 touristenfahrten 的终点线在 ncp≈0.869，而一圈数据的
        # 末帧可能停在 ncp 0.92（用户截图里"终点"标在了赛道中段）。
        #
        # 权威位置就是跨线那一帧：`completedLaps` 递增处、或末帧已到线。
        self._mark_lap_finish(fs, u, v)

        i_max = int(np.argmax(kmh))
        self._mark(u[i_max], v[i_max], "t", C["speed"], "最高速")
        mov = np.where(kmh > 10)[0]
        if len(mov):
            i_min = mov[int(np.argmin(kmh[mov]))]
            self._mark(u[i_min], v[i_min], "t1", C["rpm"], "最慢弯")

        tag = self._src_tag()
        self._finish(f"赛道俯视图 —— {self._sess.track_name}   "
                     f"第{lap.index}圈 {fmt_laptime(lap.lap_time_s)}{tag}",
                     lock=self._tmap is not None)
        y = np.asarray([f.y for f in fs])
        self._info.setText(
            f"轨迹范围  X {x.max()-x.min():.0f} m × Z {z.max()-z.min():.0f} m"
            f"    高度差 {y.max()-y.min():.1f} m"
            f"    速度 {kmh.min():.0f} - {kmh.max():.0f} km/h"
            f"    采样点 {len(fs)}")

        # 边界距离叠加
        if self.chk_boundary.isChecked() and self._tmap is not None:
            self._draw_boundary(lap)

    def _draw_boundary(self, lap: Lap) -> None:
        """
        在轨迹上按「距离边界的远近」着色，并统计贴边情况。

        判据用【相对】比例而不是绝对米数：地图分辨率有限，绝对阈值会把
        正常走线也判成贴边。（2026-12-03 修复了 track_map 的两个测量 bug，
        monza 的宽度从错误的 6.0 m 回到 14.0 m —— 见 core/track_map.py。）

        颜色语义（相对该处赛道总宽）：
          绿  距最近边界 > 25% 总宽（居中）
          黄  距最近边界 10~25%（贴边）
          红  距最近边界 < 10%（几乎压线）
        """
        from core.track_map import lap_boundaries

        m = self._tmap
        data = lap_boundaries(m, lap, step=8)
        if not data:
            self._info.setText(self._info.text() + "    边界测量失败")
            return

        near_mid = near_edge = 0
        min_side = 99.0
        widths = []
        for ncp, l, r, wx, wz in data:
            w = l + r
            widths.append(w)
            d = min(l, r)
            min_side = min(min_side, d)
            ratio = d / w if w > 1e-6 else 0.0
            if ratio < 0.10:
                col = "#ef5350"
                near_edge += 1
            elif ratio < 0.25:
                col = "#ffca28"
                near_mid += 1
            else:
                col = "#66bb6a"
            px, py = m.world_to_pixel(wx, wz)
            sp = pg.ScatterPlotItem(x=[px], y=[py], size=9, symbol="o",
                                    pen=pg.mkPen("#ffffff", width=1.0),
                                    brush=_brush(col, 0.95))
            sp.setZValue(15)
            self._pi.addItem(sp)

        total = len(data)
        import statistics
        wmed = statistics.median(widths) if widths else 0.0
        self._info.setText(
            self._info.text()
            + f"    │ 边界 {total} 点（赛道宽约 {wmed:.1f} m）："
              f"最近 {min_side:.1f} m，居中 {total-near_mid-near_edge}，"
              f"贴边 {near_mid}，压线 {near_edge}")
        self.lbl_legend.setText(
            f"<span style='color:#66bb6a'>■</span> 居中"
            f"&nbsp;&nbsp;<span style='color:#ffca28'>■</span> 贴边"
            f"&nbsp;&nbsp;<span style='color:#ef5350'>■</span> 压线")

    # ------------------------------------------------------------ 多圈叠加
    def _draw_overlay(self, laps: list[Lap]) -> None:
        self.cbar.setVisible(False)
        best = self._best_lap(laps)

        # 先画非最快圈（细、淡），最快圈最后画（粗、亮），避免被盖住
        order = sorted(range(len(laps)),
                       key=lambda i: (laps[i] is best, i))
        total = 0
        for k in order:
            lap = laps[k]
            fs = lap.frames
            if len(fs) < 5:
                continue
            x = np.asarray([f.x for f in fs], dtype=float)
            z = np.asarray([f.z for f in fs], dtype=float)
            u, v, _ = self._to_plot(x, z)
            col = LAP_COLORS[k % len(LAP_COLORS)]
            is_best = lap is best
            # 2026-12-27：多圈叠加是 plot 连线 —— 相邻帧世界坐标跳变 >50 m
            # （车辆传送 / 回放跳变）必须断线，否则画成跨图长线（pikes 实测
            # 橙线）。在跳变后一帧插入 NaN，并改用 connect="finite" 才真正断开
            # （connect="all" 时 pyqtgraph 会把 NaN 两侧直接连起来）。
            _step = np.hypot(np.diff(x), np.diff(z))
            _big = np.flatnonzero(_step > 50.0)
            if len(_big):
                _br = _big + 1
                u = np.insert(u, _br, np.nan)
                v = np.insert(v, _br, np.nan)
                _conn = "finite"
            else:
                _conn = "all"
            # 线宽拉开档次：最快圈 3.2，其他 1.6 —— 圈多时细线全糊成一团
            self._pi.plot(u, v, pen=_pen(col, 3.2 if is_best else 1.6,
                                         1.0 if is_best else 0.7),
                          z=10 if is_best else 5, connect=_conn)
            total += 1

        # 图例
        parts = []
        for k in sorted(range(len(laps)),
                        key=lambda i: (laps[i] is not best, i)):
            lap = laps[k]
            col = LAP_COLORS[k % len(LAP_COLORS)]
            star = "★ " if lap is best else ""
            parts.append(
                f"<span style='color:{col}'>■</span> {star}"
                f"第{lap.index}圈 {fmt_laptime(lap.lap_time_s)}")
        self.lbl_legend.setText("&nbsp;&nbsp;".join(parts))

        tag = self._src_tag()
        self._finish(f"多圈轨迹叠加 —— {self._sess.track_name}   {total} 圈{tag}",
                     lock=self._tmap is not None)

        # 计算圈与圈之间的平均偏离
        if total >= 2 and best is not None:
            devs = []
            for lap in laps:
                if lap is best:
                    continue
                d = self._mean_offset(best, lap)
                if d is not None:
                    devs.append((lap.index, d))
            if devs:
                txt = "  ".join(f"第{i}圈偏离 {v:.2f} m" for i, v in devs)
                self._info.setText(f"相对最快圈的走线平均偏离：  {txt}")
            else:
                self._info.setText("圈数不足，无法计算偏离")

    # ------------------------------------------------------------ 差异
    def _draw_diff(self, laps: list[Lap]) -> None:
        self.cbar.setVisible(False)
        best = self._best_lap(laps)
        if best is None or len(laps) < 2:
            _empty_hint(self, "需要至少两圈才能比较差异")
            self.lbl_legend.setText("")
            return

        ref = self._track_xy(best, 400)
        if ref is None:
            _empty_hint(self, "参照圈数据不足")
            return
        rx, rz, rn = ref
        # 转到绘图坐标（有地图时是像素）
        rpx, rpy, _ = self._to_plot(rx, rz)

        # 基准线
        self._pi.plot(rpx, rpy, pen=_pen(C["text_dim"], 2.0, 0.7), z=3)

        total_pts = 0
        for k, lap in enumerate(laps):
            if lap is best:
                continue
            d = self._track_xy(lap, 400)
            if d is None:
                continue
            x, z, _ = d
            n = min(len(x), len(rx))
            if n < 5:
                continue
            # 与基准圈在相同 ncp 上的距离（米，用世界坐标算）
            dist = np.hypot(x[:n] - rx[:n], z[:n] - rz[:n])
            # 转像素用于绘制
            px, py, _ = self._to_plot(x[:n], z[:n])
            for li, thr in enumerate(DIFF_LEVELS):
                lo = 0.0 if li == 0 else DIFF_LEVELS[li - 1]
                m = (dist >= lo) & (dist < thr)
                if not m.any():
                    continue
                sp = pg.ScatterPlotItem(
                    x=px[m], y=py[m], size=5.0 if self._tmap else 3.6,
                    pen=None, brush=_brush(DIFF_COLORS[li], 0.85))
                sp.setZValue(8 + li)
                self._pi.addItem(sp)
                total_pts += int(m.sum())
            # 超过最大档的
            m = dist >= DIFF_LEVELS[-1]
            if m.any():
                sp = pg.ScatterPlotItem(
                    x=px[m], y=py[m], size=5.6 if self._tmap else 4.2,
                    pen=None, brush=_brush(DIFF_COLORS[-1], 0.95))
                sp.setZValue(12)
                self._pi.addItem(sp)
                total_pts += int(m.sum())

        # 图例：颜色 = 偏离距离
        parts = []
        for li, thr in enumerate(DIFF_LEVELS):
            lo = 0 if li == 0 else DIFF_LEVELS[li - 1]
            parts.append(f"<span style='color:{DIFF_COLORS[li]}'>■</span> "
                         f"{lo:g}~{thr:g} m")
        parts.append(f"<span style='color:{DIFF_COLORS[-1]}'>■</span> "
                     f"≥{DIFF_LEVELS[-1]:g} m")
        # 用不换行空格做间距，普通空格在 QLabel 里会被压缩
        self.lbl_legend.setText(
            f"偏离基准（第{best.index}圈）：" + "&nbsp;&nbsp;".join(parts))

        tag = self._src_tag()
        self._finish(f"走线差异 —— {self._sess.track_name}   "
                     f"基准=第{best.index}圈 {fmt_laptime(best.lap_time_s)}{tag}",
                     lock=self._tmap is not None)

        # 最偏离的位置
        worst = []
        for lap in laps:
            if lap is best:
                continue
            d = self._track_xy(lap, 400)
            if d is None:
                continue
            x, z, gn = d
            n = min(len(x), len(rx))
            if n < 5:
                continue
            dist = np.hypot(x[:n] - rx[:n], z[:n] - rz[:n])
            i = int(np.argmax(dist))
            worst.append((lap.index, float(dist[i]), float(gn[i]) * 100))
        if worst:
            txt = "  ".join(
                f"第{i}圈最大 {v:.1f} m @ ncp {p:.0f}%"
                for i, v, p in worst)
            self._info.setText(f"最大偏离位置：  {txt}")
        else:
            self._info.setText(f"采样点 {total_pts}")

    # ------------------------------------------------------------ 工具
    def _src_tag(self) -> str:
        """标题后缀：说明当前用了哪些几何源，便于分辨看到的是什么。"""
        parts = []
        if self._tmap is not None:
            m = self._tmap
            from core.track_map import map_source_label
            parts.append(f"地图底图 {m.scale:.2g}m/px·{map_source_label(m)}")
        if self._ai is not None:
            parts.append(f"AI 中心线 {self._ai.median_spacing():.2g}m/点")
        return f"（{' + '.join(parts)}）" if parts else ""

    def _to_plot(self, x, z):
        """
        世界坐标 → 绘图坐标。

        有地图底图时转成像素坐标（底图本来就是像素坐标系）；
        没有地图就直接用世界坐标。
        """
        if self._tmap is not None:
            px, py = self._tmap.world_to_pixel(x, z)
            return np.asarray(px), np.asarray(py), self._tmap.scale
        return np.asarray(x, dtype=float), np.asarray(z, dtype=float), 1.0

    @staticmethod
    def _track_xy(lap: Lap, n: int = 400) -> tuple[np.ndarray, np.ndarray,
                                                   np.ndarray] | None:
        """
        按 ncp 重采样一圈的 (x, z) 坐标，返回 (x, z, ncp)。

        注意：`interp_at_progress()` 返回的 `x` 是 **ncp 展开值**（0..N），
        不是坐标 X。这里要的是平面坐标，所以自己按 ncp 配对插值 ——
        直接把帧的 (x, z) 按 ncp 线性插到等距网格上。
        """
        fs = lap.frames
        if len(fs) < 5:
            return None
        ncp = np.asarray([f.ncp for f in fs], dtype=float)
        # 展开 ncp（处理圈末回绕）
        base = 0.0
        prev = ncp[0]
        unrolled = []
        for v in ncp:
            if v < prev - 0.5:
                base += 1.0
            unrolled.append(base + v)
            prev = v
        u = np.asarray(unrolled, dtype=float)
        # 去掉重复（停车时 ncp 不变）
        keep = np.concatenate(([True], np.diff(u) > 1e-9))
        u = u[keep]
        xs = np.asarray([f.x for f in fs], dtype=float)[keep]
        zs = np.asarray([f.z for f in fs], dtype=float)[keep]
        if len(u) < 5:
            return None
        grid = np.linspace(u[0], u[-1], n)
        gx = np.interp(grid, u, xs)
        gz = np.interp(grid, u, zs)
        gn = grid - np.floor(grid)
        return gx, gz, gn

    @staticmethod
    def _best_lap(laps: list[Lap]) -> Lap | None:
        cand = [l for l in laps if l.valid and l.lap_time_s > 5]
        return min(cand, key=lambda l: l.lap_time_s) if cand else None

    @staticmethod
    def _mean_offset(a: Lap, b: Lap) -> float | None:
        """两圈在相同 ncp 上的平均距离（米）。"""
        da = TrackPanel._track_xy(a, 300)
        db = TrackPanel._track_xy(b, 300)
        if da is None or db is None:
            return None
        ax, az, _ = da
        bx, bz, _ = db
        n = min(len(ax), len(bx))
        if n < 5:
            return None
        return float(np.mean(np.hypot(ax[:n] - bx[:n], az[:n] - bz[:n])))

    def _mark_lap_finish(self, fs, u, v) -> None:
        """
        标出**游戏终点线**的位置。

        **为什么不能用 `u[-1], v[-1]`**（2026-12-04 用户指出）
        ----------------------------------------------------
        那是"这一圈数据的最后一帧"，不是终点线。起终点不重合的赛道上
        两者差得很远：

        纽北 touristenfahrten 实测：
          - 游戏终点线在 ncp ≈ **0.8691**（`completedLaps` 递增处）
          - 一圈数据的末帧可能停在 ncp 0.92 甚至更后

        用户截图里"终点"标在了赛道中段，就是这个原因 ——
        那个位置其实是数据截断处，不是终点线。

        **判定顺序**：
          1. 本圈内 `completedLaps` 递增的位置（跨线那一帧）
          2. 没有递增（末段已到线但没采到 cl 更新）→ 用末帧
          3. 两者都没有 → 不标终点（老存档、无游戏计时）
        """
        n = min(len(fs), len(u))
        if n < 2:
            return
        # ① 本圈内 completedLaps 递增处
        for i in range(n - 1):
            a, b = fs[i].completedLaps, fs[i + 1].completedLaps
            if a >= 0 and b >= 0 and b > a:
                self._mark(float(u[i]), float(v[i]), "s", C["brake"], "终点")
                return
        # ② 没递增：这一圈在终点线附近结束了（采集停止，只差 cl 那一帧）
        #    用末帧。它和首帧几乎重合（实测圈3 首末距离 4.7 m），
        #    所以这就是真实的终点线位置。
        cl = [f.completedLaps for f in fs[:n] if f.completedLaps >= 0]
        if not cl:
            return                      # 老存档：没有游戏计时，不猜
        self._mark(float(u[n - 1]), float(v[n - 1]), "s", C["brake"], "终点")

    def _mark(self, px: float, py: float, symbol: str, color: str,
              label: str, size: int = 11) -> None:
        sp = pg.ScatterPlotItem(
            x=[px], y=[py], symbol=symbol, size=size,
            brush=_brush(color), pen=pg.mkPen("#ffffff", width=1.2))
        sp.setZValue(20)
        self._pi.addItem(sp)
        txt = pg.TextItem(label, color=color, anchor=(0, 1))
        txt.setPos(px, py)
        txt.setZValue(21)
        self._pi.addItem(txt)

    def focus_corner(self, ncp_start: float, ncp_end: float,
                     pad_frac: float = 0.25) -> None:
        """
        把视图缩放到某个弯（2026-12-08，主曲线页右栏弯道表点击用）。

        为什么按 **ncp** 而不是直接给坐标
        ------------------------------
        弯是 `core.corners` 用 AI 线算出来的（带 ncp 区间），而这里画的
        是遥测轨迹。两者 ncp 已实测对齐（偏移 0.0000 圈长），所以按 ncp
        取轨迹上的点最省事，也不需要把弯的几何坐标传进来。

        `pad_frac` 是左右各留多少比例的余量（默认 25%，让弯不贴边）。

        ⚠ 必须用 `setRange(disableAutoRange=True)` 并且**之后不要再
        autoRange** —— 否则后续任何 addItem 都会把范围重置
        （HANDOVER 6.12④ / 6.30① 的同一个坑，这里再踩一次就是第三次）。
        """
        if self._pi is None or not self._laps:
            return
        # 从当前选中的圈里取 ncp 落在 [start, end] 的坐标
        lap = self._laps[0]
        xs, zs = [], []
        for f in lap.frames:
            n = float(getattr(f, "ncp", 0.0))
            if ncp_start - 1e-9 <= n <= ncp_end + 1e-9:
                xs.append(float(f.x))
                zs.append(float(f.z))
        if len(xs) < 2:
            return
        # ⚠ 必须转成**绘图坐标**再设范围。
        # 踩过（2026-12-08 用户实测）：这里原来直接用 `f.x / f.z` 世界坐标，
        # 但轨迹是用 `_to_plot()` 画出来的 —— 有地图底图时它是**像素坐标**
        # （除以 SCALE_FACTOR、加 X_OFFSET），两者差一个量级。
        # 结果点弯号后视图跑到 -300~-50 那种位置，图上空白一片。
        px, pz, _ = self._to_plot(np.asarray(xs, dtype=float),
                                  np.asarray(zs, dtype=float))
        x0, x1 = float(px.min()), float(px.max())
        z0, z1 = float(pz.min()), float(pz.max())
        padx = max((x1 - x0) * pad_frac, 12.0)
        padz = max((z1 - z0) * pad_frac, 12.0)
        vb = self._pi.getViewBox()
        vb.setRange(xRange=(x0 - padx, x1 + padx),
                    yRange=(z0 - padz, z1 + padz),
                    padding=0, disableAutoRange=True)
        vb.enableAutoRange(enable=False)

    def reset_view(self) -> None:
        """恢复整圈视图（弯道表取消选中时用）。"""
        if self._pi is None:
            return
        vb = self._pi.getViewBox()
        vb.enableAutoRange(enable=False)
        if self._tmap is not None:
            # 有地图底图：范围由 _draw_map_bg 定过，重画一次最稳
            self._draw_map_bg()
            self._finish("赛道俯视", lock=True)
        else:
            vb.setAspectLocked(True)
            vb.enableAutoRange(enable=True)
            vb.autoRange()

    def _finish(self, title: str, lock: bool = False) -> None:
        self._pi.setTitle(title, color=C["text_dim"], size="9pt")
        if lock and self._tmap is not None:
            # 用地图底图：纵横比和范围都已在 _draw_map_bg 里定好，
            # 这里绝对不能碰 autoRange / setAspectLocked，否则地图会变形。
            # 再显式关一次自动缩放：后面 addItem 的散点/文字仍会触发重算。
            self._pi.getViewBox().enableAutoRange(enable=False)
            return
        vb = self._pi.getViewBox()
        vb.setAspectLocked(True)
        vb.enableAutoRange(enable=True)
        vb.autoRange()
