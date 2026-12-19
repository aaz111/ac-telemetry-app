"""
多圈差值视图：把各圈相对最快圈的差距画成曲线。

两种差值，各有用途：
  ① 时间差（delta time）：同一赛道进度点上，本圈比参照圈慢/快多少秒。
     这是车手最关心的量 —— 直接告诉你"在哪里丢了多少时间"。
  ② 速度差：同一进度点上的速度差（km/h），用来看具体是哪个弯慢。

对齐方式必须用【赛道进度 ncp】，不能用圈内时间：
不同圈车速不同，按时间对齐会把同一弯道错开，差值曲线就没意义了
（同 HANDOVER 里"对比模式用圈内时间对齐"的取舍，但那是两圈叠加显示，
这里算差值必须按进度对齐）。
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.session import fmt_laptime, interp_at_progress
from .qt_plots import (_PlotBox, _empty_hint, _hide_hint, _pen,
                       _set_left_label, _style_plot, apply_plot_theme,
                       refresh_pg_config)
from .theme import C, LAP_COLORS

N_POINTS = 600


class DeltaPanel(QWidget):
    """差值视图：时间差 + 速度差。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._boxes: dict[str, _PlotBox] = {}
        self._hidden: set[str] = set()      # 设置页隐藏的子图（2026-12-19）

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(2)

        self.glw = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw)
        self.glw.ci.layout.setVerticalSpacing(10)
        lay.addWidget(self.glw, 1)

        self._info = QLabel("")
        self._info.setObjectName("PlotHint")
        lay.addWidget(self._info)

        self._empty = None
        self._sess = None
        self._laps: list = []
        self._build_axes()
        self.draw(None, [])

    def restyle(self) -> None:
        """主题切换后重绘（配色写在 PlotItem 上，QSS 管不到）。"""
        self._info.setObjectName("PlotHint")
        self._info.setStyleSheet("")
        refresh_pg_config()
        apply_plot_theme(self.glw)
        self.draw(self._sess, self._laps)
        self.update()

    def _build_axes(self) -> None:
        for b in self._boxes.values():
            b.clear()
        self.glw.clear()
        self._boxes = {}

        b_t = _PlotBox(self.glw, 0)
        b_v = _PlotBox(self.glw, 1)
        self._boxes = {"time": b_t, "speed": b_v}

        for i, h in enumerate((120, 100)):
            self.glw.ci.layout.setRowStretchFactor(i, h)

        _style_plot(b_t.pi, hide_x=True)
        _set_left_label(b_t.pi, "时间差 s")
        b_t.pi.setTitle("时间差（相对最快圈，负=更快）",
                        color=C["text_dim"], size="9pt")

        _style_plot(b_v.pi, show_x_label=True, xlabel="赛道进度 (%)")
        _set_left_label(b_v.pi, "速度差 km/h")
        b_v.pi.setTitle("速度差（正=更快）", color=C["text_dim"], size="9pt")

        b_v.pi.setXLink(b_t.pi)
        self._apply_hidden()

    def set_hidden_items(self, keys) -> None:
        """设置页：隐藏 时间差（'time'）/ 速度差（'speed'）子图（2026-12-19）。"""
        ks = {k for k in (keys or ()) if k in ("time", "speed")}
        if ks == self._hidden:
            return
        self._hidden = ks
        if self._sess is not None and self._laps:
            try:
                self.draw(self._sess, self._laps)
                return
            except Exception:
                pass
        self._apply_hidden()

    def _apply_hidden(self) -> None:
        if not self._boxes:
            return
        order = ["time", "speed"]
        heights = {"time": 120, "speed": 100}
        vis = [k for k in order if k not in self._hidden]
        if not vis:
            vis = list(order)               # 兜底：一个不显示时全显
        try:
            lay = self.glw.ci.layout
            for i, k in enumerate(order):
                b = self._boxes.get(k)
                if b is None:
                    continue
                b.set_shown(k in vis)
                lay.setRowMaximumHeight(i, 16777215 if k in vis else 0)
                lay.setRowStretchFactor(i, heights[k] if k in vis else 0)
        except Exception:
            pass

    def draw(self, sess, laps: list) -> None:
        self._sess, self._laps = sess, laps
        self._build_axes()
        if not sess or not laps:
            _empty_hint(self, "未选中圈次")
            self._info.setText("")
            return
        _hide_hint(self)

        # 参照圈：最快有效圈
        cand = [l for l in laps if l.valid and l.lap_time_s > 5]
        ref = min(cand, key=lambda l: l.lap_time_s) if cand else laps[0]

        # 只有一个圈时没有可比对象，差值恒为 0，画出来是一条直线没意义
        others = [l for l in laps if l is not ref]
        if not others:
            _empty_hint(self, "只有一圈，无对比对象（请多选几圈）")
            self._info.setText(
                f"参照：第{ref.index}圈 {fmt_laptime(ref.lap_time_s)}"
                f"    —— 需要至少两圈才能算差值")
            return

        ref_d = interp_at_progress(ref, N_POINTS)
        if not ref_d:
            _empty_hint(self, "参照圈数据不足")
            return

        ref_t = np.asarray(ref_d["t"], dtype=float)
        ref_v = np.asarray(ref_d["kmh"], dtype=float)
        x = np.asarray(ref_d["ncp"], dtype=float) * 100.0

        b_t, b_v = self._boxes["time"], self._boxes["speed"]
        drawn = 0
        for k, lap in enumerate(laps):
            d = interp_at_progress(lap, N_POINTS)
            if not d:
                continue
            t = np.asarray(d["t"], dtype=float)
            v = np.asarray(d["kmh"], dtype=float)
            n = min(len(t), len(ref_t))
            if n < 3:
                continue

            # 时间差 = 到该进度点为止，本圈比参照圈多用/少用多少时间。
            # 两个序列都是"从各自圈起点算起"的相对时间（interp 返回的 t
            # 已经减掉了 fs[0].t），所以直接相减就是累计差。
            dt = t[:n] - ref_t[:n]          # 负 = 本圈更快
            dv = v[:n] - ref_v[:n]          # 正 = 本圈更快
            col = LAP_COLORS[k % len(LAP_COLORS)]
            is_ref = lap is ref

            lw = 1.8 if is_ref else 1.2
            alpha = 1.0 if is_ref else 0.75
            b_t.plot(x[:n], dt, _pen(col, lw, alpha), z=5 if is_ref else 4)
            b_v.plot(x[:n], dv, _pen(col, lw, alpha), z=5 if is_ref else 4)
            drawn += 1

        # 零线
        b_t.pi.addLine(y=0, pen=_pen(C["border"], 0.8))
        b_v.pi.addLine(y=0, pen=_pen(C["border"], 0.8))

        b_t.pi.setXRange(0, 100, padding=0)
        b_t.freeze_x(0, 100)

        # Y 轴分别按各自的 P99 定界（两张图的量纲不同，不能共用）
        def _limit(key: str, floor: float) -> float:
            vals = []
            for _, it in self._boxes[key]._items:
                if isinstance(it, pg.PlotDataItem) and it.yData is not None:
                    arr = np.asarray(it.yData, dtype=float)
                    arr = arr[np.isfinite(arr)]
                    if len(arr):
                        vals.append(float(np.percentile(np.abs(arr), 99)))
            return max(floor, max(vals) * 1.15) if vals else floor

        lim_t = _limit("time", 0.5)
        lim_v = _limit("speed", 5.0)
        # 下限不能太小，否则 pyqtgraph 会给轴加 ×0.001 这种缩放前缀
        lim_t = max(lim_t, 0.2)
        lim_v = max(lim_v, 2.0)
        b_t.freeze_y(-lim_t, lim_t)
        b_v.freeze_y(-lim_v, lim_v)

        # 统计信息
        ref_i = laps.index(ref) if ref in laps else 0
        parts = [f"参照：第{ref.index}圈 {fmt_laptime(ref.lap_time_s)}"]
        for k, lap in enumerate(laps):
            if lap is ref or not lap.valid:
                continue
            gap = lap.lap_time_s - ref.lap_time_s
            parts.append(f"第{lap.index}圈 {gap:+.3f}s")
        self._info.setText("    ".join(parts))
        _ = ref_i, drawn
