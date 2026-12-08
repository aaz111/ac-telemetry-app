"""
mini sector 条：25 个细分段的用时对照，放在原 sector 条**上方**。

与 SectorBar 的分工
-------------------
    ┌──────────────────────────────┐
    │ MiniSectorBar  ← 本文  25 段   │  每段一个窄方块，颜色=快/持平/慢
    ├──────────────────────────────┤
    │ SectorBar      ← 原有  S1/S2/S3 │  段名 + 用时 + 与历史秒差
    └──────────────────────────────┘

两者共用同一套「像素对齐 + 跟随缩放」换算（`set_alignment` /
`set_view_range`），否则缩放后上下两条会对不上。

为什么不用 pyqtgraph 画
----------------------
它要按**像素**与绘图区严格对齐，而绘图区边界由 pyqtgraph 内部布局
（左轴宽、右边界）决定，只能读 `sceneBoundingRect` 反算；
另外每段要画 1px 分隔线，QPainter 最直接（同 SectorBar 的理由）。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .theme import C

UI_FONT = "Microsoft YaHei UI"


class MiniSectorBar(QWidget):
    """
    25 段 mini sector 条。

    segments 每项的字段：
        (ncp_lo, ncp_hi, sector_idx, duration, delta, t_lo, t_hi)
    `delta` 是相对基准圈同段的秒差（正=更慢），None 表示无基准。
    `t_lo/t_hi` 是该段的起止时刻（秒，相对圈首），时间轴上用它，
    不能用 ncp 换算 —— 见 `_to_x` 的说明。

    信号
    ----
    `segmentClicked(int)`：点了第 i 段（0 起）。点击后 PlotPanel 会把
    曲线缩放到该段，并让赛道图也定位到该段的 ncp 区间（2026-12-08 新增）。
    `segmentClicked` 传 -1 表示点了空白处（用于还原）。
    """

    segmentClicked = Signal(int)

    HEIGHT = 20
    CORNER_R = 4.0        # 格子圆角半径（略大于 2px，视觉上更明显）

    def __init__(self, parent=None):
        super().__init__(parent)
        self._segs: list[tuple] = []
        self._left = 0.0
        self._right = 0.0
        self._vis: tuple[float, float] | None = None
        self._total: tuple[float, float] | None = None
        self._fulllo = 0.0
        self._fullhi = 1.0
        self._use_time = True          # True=时间轴, False=进度轴
        self._hover: int | None = None
        self._picked: int | None = None   # 点击选中的段（高亮显示）
        self.setMinimumHeight(self.HEIGHT)
        self.setMaximumHeight(self.HEIGHT)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    # ------------------------------------------------------------ 数据
    def set_alignment(self, left: float, right: float) -> None:
        """由 PlotPanel 告知绘图区的像素边界（与 SectorBar 同一套）。"""
        self._left, self._right = float(left), float(right)
        self.update()

    def set_axis_mode(self, use_time: bool, full_lo: float,
                      full_hi: float) -> None:
        """
        告知 X 轴用时间还是进度，以及该轴的完整范围。

        use_time=True  → 用段内的 t_lo/t_hi，full 是 0..圈速
        use_time=False → 用 ncp_lo/ncp_hi（×100），full 是 0..100
        """
        self._use_time = bool(use_time)
        self._fulllo = float(full_lo)
        self._fullhi = float(full_hi)
        self.update()

    def set_view_range(self, xlo: float, xhi: float,
                       total_lo: float = 0.0,
                       total_hi: float | None = None) -> None:
        """跟随 X 缩放：告诉本控件当前可见的数据范围。"""
        if total_hi is None or total_hi <= total_lo or xhi <= xlo:
            self._vis = None
            self._fulllo, self._fullhi = float(total_lo), float(xhi)
        else:
            self._vis = (float(xlo), float(xhi))
            self._fulllo, self._fullhi = float(total_lo), float(total_hi)
        self.update()

    def set_segments(self, segs: list[tuple]) -> None:
        self._segs = segs
        self.update()

    def clear(self) -> None:
        self._segs = []
        self._vis = None
        self._total = None
        self._hover = None
        self._picked = None
        self.update()

    @property
    def count(self) -> int:
        return len(self._segs)

    @property
    def picked(self) -> int | None:
        """当前被点选的段序号（None = 未选中）。"""
        return self._picked

    def set_picked(self, idx: int | None) -> None:
        """外部设置选中段（用于"再点一次取消"后同步高亮）。"""
        self._picked = idx
        self.update()

    # ------------------------------------------------------------ 换算
    def _to_x(self, i: int, x0: float, w: float) -> tuple[float, float]:
        """
        第 i 段的像素 [左, 右]。

        ⚠ **不能把 ncp 当时间线性换算**。实测圣保罗基准圈：
        ncp=0.75 处的真实时刻比"ncp×圈速"晚 3.98 s（+5.7%），
        ncp=0.5 处早 2.85 s（-4.1%）—— 因为弯道慢、直道快，
        时间与赛道进度严重非线性。用 ncp 硬算会把整条 bar 画错位置。

        所以：
        - **时间轴**：直接用每段的 `t_lo/t_hi`（引擎给的时刻，最准）
        - **进度轴**：用 `ncp_lo/ncp_hi`（此时 X 坐标本来就是 ncp×100）
        """
        lo, hi = self._bounds(i)
        a = self._map(lo, x0, w)
        b = self._map(hi, x0, w)
        return a, b

    def _bounds(self, i: int) -> tuple[float, float]:
        """
        第 i 段在**当前 X 轴坐标系**下的起止值。

        ⚠ 进度轴的 X 单位是 **0..100（百分比）**，不是 0..1。
        `_segs[i][0/1]` 里的 ncp 是 0..1，必须 ×100 才能和 `_vis`
        （0..100）同单位。漏了这一步的话所有段会挤在左端 1% 的宽度里
        —— 实测：绘图区 51~1165 px，25 段全挤在 51~62 px。
        """
        seg = self._segs[i]
        if self._use_time and seg[5] is not None and seg[6] is not None:
            return seg[5], seg[6]          # t_lo, t_hi（秒）
        return seg[0] * 100.0, seg[1] * 100.0   # ncp 0..1 → 百分比

    def _map(self, val: float, x0: float, w: float) -> float:
        """
        数据坐标 → 像素。

        `val` 已经是**当前 X 轴的坐标**（时间轴=秒，进度轴=ncp×100），
        而 `_vis` 是当前可见窗口的同一坐标系值，所以直接线性映射即可。

        ⚠ 不要拿 `_fullhi`（数据完整范围，时间轴下是当前圈圈速）参与
        除法：那会把可见窗口的终点算成"超出 1 的比例"，2x 时 bar 画到
        x0+2w、10x 时画到 x0+10w（实测 9889 px，飞出控件）。
        `_fullhi` 只在 `_bounds()` 里用来决定"末段终点数值"，
        不参与像素换算。
        """
        v0, v1 = (self._vis if self._vis is not None
                  else (self._fulllo, self._fullhi))
        if v1 - v0 <= 1e-9:
            return x0
        return x0 + (val - v0) / (v1 - v0) * w

    def _seg_color(self, delta: float | None) -> QColor:
        """与 S1/S2/S3 同一套成绩色语义（从 C 取，切主题后跟着变）。"""
        if delta is None:
            return QColor(C["seg_neutral"])
        if delta < -0.0005:
            return QColor(C["col_hist"])      # 紫：比历史快
        if delta > 0.0005:
            return QColor(C["col_slow"])      # 黄：更慢
        return QColor(C["col_sess"])          # 绿：持平

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, ev) -> None:                       # noqa: N802
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(C["plotbg"]))

        if not self._segs:
            return

        x0, x1 = self._left, self._right
        w = max(1.0, x1 - x0)
        top, hgt = 2.0, self.HEIGHT - 6.0

        p.setRenderHint(QPainter.Antialiasing, True)
        for i, seg in enumerate(self._segs):
            delta = seg[4]
            pa, pb = self._to_x(i, x0, w)
            pa, pb = max(x0, pa), min(x1, pb)
            if pb <= pa:
                continue
            # 段色（半透明压深底，不刺眼）
            col = self._seg_color(delta)
            picked = (self._picked == i)
            hovered = (self._hover == i)
            col.setAlpha(235 if picked else (215 if hovered else 175))
            # 圆角 4px（视觉上明显但不会变成胶囊）。段变窄时半径要跟着
            # 缩：半径取「段宽/2 - 0.5」和「格子高/2」的较小值，
            # 否则窄段的圆角会吃掉整个格子，看起来像一条虚化的细线
            # （10x 放大时靠边的段只有几像素宽）。
            r = min(self.CORNER_R, max(0.0, (pb - pa) / 2.0 - 0.5),
                    hgt / 2.0)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(pa, top, max(1.0, pb - pa), hgt), r, r)
            # 选中段：加一圈亮边框，一眼看出"曲线现在缩放在这一段"
            if picked:
                p.setPen(QPen(QColor(C["text"]), 1.4))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(
                    QRectF(pa + 0.7, top + 0.7,
                           max(1.0, pb - pa) - 1.4, hgt - 1.4), r, r)
            # 分隔线：太密时省略，避免糊成一片
            if pb - pa > 6:
                p.setPen(QPen(QColor(C["plotbg"]), 1))
                p.drawLine(int(pb), int(top + 2), int(pb), int(top + hgt - 2))

        # 扇区边界（S1/S2/S3 分界）画通高线，便于对上下面那条 sector 条
        p.setPen(QPen(QColor(C["text_dim"]), 1))
        prev_sec = None
        for i, seg in enumerate(self._segs):
            sec = seg[2]
            if prev_sec is not None and sec != prev_sec:
                pa, _ = self._to_x(i, x0, w)
                if x0 - 1 <= pa <= x1 + 1:
                    p.drawLine(int(pa), 0, int(pa), self.HEIGHT)
            prev_sec = sec

    def mouseMoveEvent(self, ev) -> None:                   # noqa: N802
        """悬停高亮（tooltip 文字由 PlotPanel 的 _info 承担）。"""
        x0, x1 = self._left, self._right
        w = max(1.0, x1 - x0)
        mx = ev.position().x()
        hit = None
        for i in range(len(self._segs)):
            a, b = self._to_x(i, x0, w)
            if a <= mx <= b:
                hit = i
                break
        if hit != self._hover:
            self._hover = hit
            self.update()
            owner = self.parentWidget()
            if owner is not None and hasattr(owner, "_on_mini_hover"):
                owner._on_mini_hover(hit)

    def leaveEvent(self, ev) -> None:                       # noqa: N802
        if self._hover is not None:
            self._hover = None
            self.update()
            owner = self.parentWidget()
            if owner is not None and hasattr(owner, "_on_mini_hover"):
                owner._on_mini_hover(None)

    def segment_at(self, px: float) -> int | None:
        """控件像素 x → 段序号（供外部做 tooltip）。"""
        x0, x1 = self._left, self._right
        w = max(1.0, x1 - x0)
        for i in range(len(self._segs)):
            a, b = self._to_x(i, x0, w)
            if a <= px <= b:
                return i
        return None

    def mousePressEvent(self, ev) -> None:                  # noqa: N802
        """
        点击某段 → 发 `segmentClicked(i)`；点空白 → 发 -1（还原）。

        为什么要点击（2026-12-08 用户要求）
        ----------------------------------
        原来只有悬停高亮 + 信息栏文字，用户看到"这一段慢了 0.4 s"却
        没法直接去看那一段的曲线。点击后曲线缩放到该段，配合赛道图
        定位，就是"发现问题 → 立刻看细节"的完整链路。

        ⚠ 只响应左键：右键在 pyqtgraph 里是菜单，这里不该抢。
        """
        if ev.button() != Qt.LeftButton:
            return
        x0, x1 = self._left, self._right
        w = max(1.0, x1 - x0)
        hit = self.segment_at(ev.position().x())
        # 点已选中的段 → 取消（与弯道表"再点同一行恢复整圈"同一手感）
        if hit is not None and hit == self._picked:
            self._picked = None
            self.update()
            self.segmentClicked.emit(-1)
            return
        self._picked = hit
        self.update()
        self.segmentClicked.emit(hit if hit is not None else -1)


def fmt_segment(i: int, dur: float, delta: float | None,
                sec: int) -> str:
    """一段的说明文字，如 `S2 · 第11段  3.241s (＋0.083)`。"""
    name = f"S{sec + 1} · 第{i + 1}段"
    txt = f"{name}  {dur:.3f}s"
    if delta is None:
        return txt + "  （无历史）"
    return txt + f"  ({delta:+.3f})"
