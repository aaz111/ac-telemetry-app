"""
曲线底部的分段条：显示 S1/S2/S3 的划分，以及每段与历史最快的秒差。

单独做成 QWidget 而不是塞进 pyqtgraph 的图里，原因：
  1. 它需要跟绘图区的【像素】位置严格对齐，而绘图区的左右边界
     取决于 pyqtgraph 内部布局（左轴宽度、右边距），只能用
     ViewBox 的 sceneBoundingRect 反算后手动对齐；
  2. 它要显示文字（+0.312 / -0.105），pyqtgraph 的 TextItem 在
     缩放时会跟着变形，用 QPainter 画最稳。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .theme import C

UI_FONT = "Microsoft YaHei UI"


def _seg_fills() -> list[str]:
    """
    每段的底色 —— **每次绘制时从 C 取**，不能存成模块常量。

    模块常量在 import 时就固定了，切主题（浅色/深色）后仍会画旧色，
    白底上压一堆深蓝块。深色是深蓝灰，浅色是浅蓝灰（见 theme.py）。
    """
    return [C["seg1"], C["seg2"], C["seg3"]]


class SectorBar(QWidget):
    """
    底部横向分段条。

    segments: [(名称, 起点比例, 终点比例, 用时秒, 与历史差值秒 or None)]
    比例都是 0..1，表示在整条 x 轴上的位置。

    **跟随缩放**（2026-12-03）：`set_view_range(xlo, xhi, total_lo, total_hi)`
    把"整条 x 轴"换算成"当前可见窗口"。放大后 sector 段会按比例拉伸/裁剪，
    与上方曲线的可见区域严格对应 —— 否则放大曲线时 sector 条还停在
    全圈视图，两者对不上。
    """

    HEIGHT = 46
    CORNER_R = 5.0        # 格子圆角半径（格子高 22px，再大会变胶囊）

    def __init__(self, parent=None):
        super().__init__(parent)
        self._segs: list[tuple[str, float, float, float, float | None]] = []
        self._left = 0.0        # 绘图区左边界（本控件内的 x 像素）
        self._right = 0.0       # 绘图区右边界
        self._pit: list[tuple[float, float]] = []
        # 当前可见的 x 范围（数据坐标），None = 显示全范围
        self._vis: tuple[float, float] | None = None
        # 数据的完整 x 范围，用于把比例换算成可见窗口内的比例
        self._total: tuple[float, float] | None = None
        self.setMinimumHeight(self.HEIGHT)
        self.setMaximumHeight(self.HEIGHT)

    def set_alignment(self, left: float, right: float) -> None:
        """由 PlotPanel 告知绘图区的像素边界。"""
        self._left, self._right = float(left), float(right)
        self.update()

    def set_view_range(self, xlo: float, xhi: float,
                       total_lo: float = 0.0,
                       total_hi: float | None = None) -> None:
        """
        告知当前可见的 X 范围，让 sector 条跟随曲线缩放。

        xlo/xhi   当前 ViewBox 的可见范围（数据坐标）
        total_lo  数据完整范围的起点（默认 0）
        total_hi  数据完整范围的终点，一般就是一圈的总时长/100%
        """
        if total_hi is None or total_hi <= total_lo or xhi <= xlo:
            self._vis = None
            self._total = None
        else:
            self._vis = (float(xlo), float(xhi))
            self._total = (float(total_lo), float(total_hi))
        self.update()

    def clear_view_range(self) -> None:
        """回到"显示全范围"。"""
        self._vis = None
        self._total = None
        self.update()

    def set_segments(self,
                     segs: list[tuple[str, float, float, float, float | None]],
                     pit: list[tuple[float, float]] | None = None) -> None:
        self._segs = segs
        self._pit = pit or []
        self.update()

    def clear(self) -> None:
        self._segs = []
        self._pit = []
        self._vis = None
        self._total = None
        self.update()

    def _to_x(self, frac: float, x0: float, w: float) -> float:
        """
        把 0..1 的全局比例换算成当前可见窗口内的像素 x。

        没设可见范围时就是 x0 + frac*w（整条）。
        """
        if self._vis is None or self._total is None:
            return x0 + frac * w
        t0, t1 = self._total
        v0, v1 = self._vis
        val = t0 + frac * (t1 - t0)          # 该比例对应的数据坐标
        return x0 + (val - v0) / (v1 - v0) * w

    def _visible(self, frac: float) -> bool:
        """该比例是否落在当前可见窗口内。"""
        if self._vis is None or self._total is None:
            return True
        t0, t1 = self._total
        val = t0 + frac * (t1 - t0)
        return self._vis[0] - 1e-9 <= val <= self._vis[1] + 1e-9

    def paintEvent(self, ev) -> None:                      # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        r = self.rect()
        # 背景
        p.fillRect(r, QColor(C["plotbg"]))

        if not self._segs:
            p.setPen(QColor(C["text_dim"]))
            p.setFont(QFont(UI_FONT, 7))
            p.drawText(r, Qt.AlignCenter, "无分段时间")
            return

        x0, x1 = self._left, self._right
        w = max(1.0, x1 - x0)
        bar = QRectF(x0, 3, w, 22)

        # 维修区底纹（同样按可见窗口换算）
        for a, b in self._pit:
            pa = self._to_x(a, x0, w)
            pb = self._to_x(b, x0, w)
            pa, pb = max(x0, pa), min(x1, pb)
            if pb > pa:
                p.setPen(Qt.NoPen)
                tint = QColor(C["pit_tint"])
                tint.setAlpha(60)
                p.setBrush(tint)
                p.drawRoundedRect(QRectF(pa, 3, max(1.0, pb - pa), 22),
                                  5.0, 5.0)

        # 每段：底色 + 名称 + 差值
        fills = _seg_fills()
        for i, (name, a, b, dur, delta) in enumerate(self._segs):
            pa = self._to_x(a, x0, w)
            pb = self._to_x(b, x0, w)
            # 裁到可见区（放大时边缘段会超出）
            pa, pb = max(x0, pa), min(x1, pb)
            if pb <= pa:
                continue
            seg_w = max(2.0, pb - pa)
            seg = QRectF(pa, 3, seg_w, 22)
            # 圆角 5px（格子高 22px，再大就变胶囊了）。
            # 段变窄时半径自动收小，否则圆角会吃掉整个格子。
            rr = min(self.CORNER_R, max(0.0, seg_w / 2.0 - 0.5), 11.0)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(fills[i % len(fills)]))
            p.drawRoundedRect(seg, rr, rr)
            p.setPen(QPen(QColor(C["border"]), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(seg, rr, rr)

            # 段名（左上角）—— 段太窄时省略，避免文字挤成一坨
            if seg_w > 46:
                p.setFont(QFont(UI_FONT, 7, QFont.Bold))
                p.setPen(QColor(C["text_dim"]))
                p.drawText(QRectF(pa + 5, 3, 30, 22),
                           Qt.AlignLeft | Qt.AlignVCenter, name)

            # 用时 + 差值：段名右侧剩余空间里右对齐；
            # 段太窄时居中压在段名后面，避免文字被裁
            txt = _fmt_delta(dur, delta)
            col = _delta_color(delta)
            p.setFont(QFont("Consolas", 8, QFont.Bold))
            p.setPen(col)
            room = seg_w - 34
            if room > 90:
                box = QRectF(pa + 32, 3, room - 6, 22)
                p.drawText(box, Qt.AlignRight | Qt.AlignVCenter, txt)
            elif room > 40:
                box = QRectF(pa + 32, 3, room - 4, 22)
                p.drawText(box, Qt.AlignRight | Qt.AlignVCenter, txt)
            elif seg_w > 30:
                # 太窄：只画段名，用时放到第二行
                p.setFont(QFont("Consolas", 7))
                p.drawText(QRectF(pa + 2, 24, seg_w - 4, 14),
                           Qt.AlignCenter, f"{dur:.2f}" if dur > 0 else "–")

        # 底部刻度线：段边界（只画落在可见区里的）
        p.setPen(QPen(QColor(C["border"]), 1))
        for _, a, _, _, _ in self._segs:
            if not self._visible(a):
                continue
            px = self._to_x(a, x0, w)
            if x0 - 1 <= px <= x1 + 1:
                p.drawLine(int(px), 25, int(px), 28)


def _fmt_delta(dur: float, delta: float | None) -> str:
    """段用时 + 与历史差：31.982 (-0.105) / 27.512 (+0.312)。"""
    if dur <= 0:
        return "–"
    base = f"{dur:.3f}"
    if delta is None:
        return base
    return f"{base} ({delta:+.3f})"


def _delta_color(delta: float | None) -> QColor:
    """差值配色：比历史快=紫、持平=绿、慢=黄、无数据=灰。"""
    if delta is None:
        return QColor(C["text_dim"])
    if delta < -0.0005:
        return QColor(C["col_hist"])
    if delta > 0.0005:
        return QColor(C["col_slow"])
    return QColor(C["col_sess"])
