"""
PySide6 + pyqtgraph 版曲线面板：主曲线 / 轮胎 / G-G / 赛道俯视。

数据层完全复用 core/。

pyqtgraph 双 Y 轴的唯一正确做法
------------------------------
不能 `setParentItem()` + `addItem()`，那会把 X 轴算成 -60000 这类错乱值。
必须：新建独立 ViewBox → 挂到同一个 scene → `linkToView` → 每次
ViewBox 尺寸变化时手动同步几何（见 `_RightAxis.sync`）。
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter,
                           QPainterPath)
from PySide6.QtWidgets import (QGraphicsPathItem, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from core.session import (Lap, Session, fmt_laptime, interp_at_progress,
                          lap_sectors)
from .common import (ers_power_kw, fill_zero, gear_text, quantize_colors,
                     steps_post)
from .mini_sector_bar import MiniSectorBar, fmt_segment
from .sector_bar import SectorBar
from .theme import C, LAP_COLORS

pg.setConfigOptions(background=C["plotbg"], foreground=C["text_dim"],
                    antialias=True)


def refresh_pg_config() -> None:
    """
    重设 pyqtgraph 的全局背景/前景（切主题时调）。

    ⚠ 只做这一件事**不够** —— 已经建好的 `GraphicsLayoutWidget` 的背景是
    它**创建那一刻**从 `setConfigOptions` 读的快照，之后再改全局配置对它
    没有任何影响。结果就是"外壳换成深色、图表区还是白的"（用户截图指出）。
    所以每个面板还要调 `apply_plot_theme(glw)` 显式刷背景。
    """
    pg.setConfigOptions(background=C["plotbg"], foreground=C["text_dim"],
                        antialias=True)


def apply_plot_theme(glw) -> None:
    """
    把某个 pyqtgraph 画布的背景刷成当前主题。

    必须在两处调用：面板 `__init__` 建完 glw 之后、以及 `restyle()` 里。
    """
    if glw is None:
        return
    try:
        glw.setBackground(C["plotbg"])
        glw.update()
    except Exception:
        pass

UI_FONT = "Microsoft YaHei UI"
TICK_FONT = QFont(UI_FONT, 8)
LABEL_FONT = QFont(UI_FONT, 8)
TITLE_FONT = QFont(UI_FONT, 9)

TYRE_NAMES = ["左前", "右前", "左后", "右后"]
TYRE_COLORS = ["#4fc3f7", "#ffb74d", "#81c784", "#e57373"]

_TURBO = None


def turbo():
    """pyqtgraph 自带的 turbo colormap（惰性初始化）。"""
    global _TURBO
    if _TURBO is None:
        _TURBO = pg.colormap.get("turbo")
    return _TURBO


# ---------------------------------------------------------------- 基础工具

def _pen(color: str, width: float = 1.0, alpha: float = 1.0,
         style=Qt.SolidLine):
    c = QColor(color)
    c.setAlphaF(alpha)
    p = pg.mkPen(c, width=width)
    if style != Qt.SolidLine:
        p.setStyle(style)
    return p


def _brush(color: str, alpha: float = 1.0):
    c = QColor(color)
    c.setAlphaF(alpha)
    return pg.mkBrush(c)


def _is_double_click(ev) -> bool:
    """
    判断是不是双击（三个面板共用）。

    ⚠ pyqtgraph 0.14 的 MouseClickEvent 里，`double` 是**方法**不是属性。
    写成 `getattr(ev, "double", False)` 拿到的是绑定方法对象，永远为真，
    于是所有点击都被当成双击丢掉 —— 点击放大完全不响应（实测踩到，
    排查花了很久：`sigMouseClicked` 明明收到了事件，`_on_click` 也进了，
    却在第一行就 return）。必须调用它。
    """
    d = getattr(ev, "double", False)
    try:
        return bool(d() if callable(d) else d)
    except Exception:
        return False


def _style_plot(pi: pg.PlotItem, hide_x: bool = False,
                show_x_label: bool = False, xlabel: str = "") -> None:
    """统一的坐标轴样式（颜色/网格透明度都跟随当前主题）。"""
    # 网格 alpha 走主题：浅色底上 0.16 等于看不见参考线
    pi.showGrid(x=True, y=True, alpha=float(C.get("grid_alpha", 0.16)))
    pi.setMenuEnabled(False)
    pi.hideButtons()
    pi.setContentsMargins(0, 0, 0, 0)
    for name in ("left", "bottom", "right", "top"):
        ax = pi.getAxis(name)
        ax.setPen(pg.mkPen(C["border"]))
        ax.setTextPen(pg.mkPen(C["text_dim"]))
        ax.setStyle(tickFont=TICK_FONT)
    pi.getAxis("left").setWidth(46)
    pi.getAxis("bottom").setHeight(24)
    if hide_x:
        pi.getAxis("bottom").setStyle(showValues=False)
        pi.getAxis("bottom").setHeight(6)
    if show_x_label:
        pi.setLabel("bottom", xlabel, color=C["text_dim"],
                    **{"font-size": "8pt"})


def _set_left_label(pi: pg.PlotItem, text: str, color: str | None = None):
    pi.setLabel("left", text, color=color or C["text_dim"],
                **{"font-size": "8pt"})


class _RightAxis:
    """一个 PlotItem 右侧的第二个 Y 轴（独立 ViewBox）。"""

    def __init__(self, pi: pg.PlotItem, label: str, color: str):
        self.pi = pi
        self.vb = pg.ViewBox()
        pi.showAxis("right")
        pi.scene().addItem(self.vb)
        ax = pi.getAxis("right")
        ax.linkToView(self.vb)
        ax.setLabel(label, color=color, **{"font-size": "8pt"})
        ax.setPen(pg.mkPen(color))
        ax.setTextPen(pg.mkPen(color))
        ax.setStyle(tickFont=TICK_FONT)
        ax.setWidth(52)
        self.vb.setXLink(pi.vb)
        pi.vb.sigResized.connect(self.sync)
        self.sync()

    def sync(self) -> None:
        self.vb.setGeometry(self.pi.vb.sceneBoundingRect())
        self.vb.linkedViewChanged(self.pi.vb, self.vb.XAxis)

    def detach(self) -> None:
        """
        从 scene 里摘掉右轴 ViewBox。

        `glw.clear()` 只清 PlotItem，我们手动 addItem 到 scene 的 ViewBox
        不会被清掉 —— 不摘掉就会在重建后叠一层，表现为重复的右轴刻度
        和错乱的 X 轴范围。
        """
        try:
            self.pi.vb.sigResized.disconnect(self.sync)
        except Exception:
            pass
        try:
            sc = self.pi.scene()
            if sc is not None:
                sc.removeItem(self.vb)
        except Exception:
            pass


def _break_time_gaps(x, y, min_gap: float = 0.5, ratio: float = 50.0):
    """时间轴曲线在「数据被过滤造成的大时间空洞」处断开（2026-12-26）。

    加载层过滤掉 ncp 不正常归零段后（见 core/session._ncp_filter_mask），
    帧时刻会从 7.6s 直接跳到 68.1s。曲线按顺序连线会把空洞两端的点连成
    一条斜线 —— 看起来像数据，其实中间没有数据。这里在跳变处插入一个
    NaN 点让 pyqtgraph 断线。

    只对**单调不减的 X** 且**相对跳变巨大**（> max(min_gap, ratio×中位
    正步长)）生效：G-G 图（x=加速度，非单调）、进度轴（0..100 均匀步长）
    和赛道图坐标不受影响。
    """
    try:
        xa = np.asarray(x, dtype=float)
        ya = np.asarray(y, dtype=float)
    except Exception:
        return x, y
    if xa.ndim != 1 or ya.ndim != 1 or len(xa) != len(ya) or len(xa) < 3:
        return x, y
    if not np.all(np.isfinite(xa)):
        return x, y
    dx = np.diff(xa)
    if not np.all(dx >= 0):
        return x, y
    pos = dx[dx > 0]
    if len(pos) == 0:
        return x, y
    med = float(np.median(pos))
    thr = max(min_gap, ratio * med)
    big = np.flatnonzero(dx > thr)
    if len(big) == 0:
        return x, y
    breaks = big + 1
    return np.insert(xa, breaks, np.nan), np.insert(ya, breaks, np.nan)


class _PlotBox:
    """一个绘图区（可带右轴）+ 它上面所有 item 的登记簿。"""

    def __init__(self, glw: pg.GraphicsLayoutWidget, row: int, col: int = 0,
                 right: tuple[str, str] | None = None):
        # ⚠ 用 `PlotItem(menuEnabled=False)` + `addItem`，**不要**用
        # `glw.addPlot()` 之后再 `setMenuEnabled(False)`（2026-12-05 优化）。
        #
        # `addPlot()` 在**构造 PlotItem 时**就建好了整套右键菜单
        # （`plotConfigTemplate.setupUi`）和轴控件
        # （`axisCtrlTemplate.setupUi`：一堆 QLineEdit / QSpinBox /
        # Signal.connect）—— 事后再 `setMenuEnabled(False)` 只是把它藏起来，
        # 该建的一次没省。
        #
        # 实测（4 个 PlotItem，含 processEvents）：
        #   addPlot + 事后 setMenuEnabled(False)  203 ms
        #   PlotItem(menuEnabled=False) + addItem  103 ms
        #   ＋hideButtons                           93 ms
        #
        # 每次 `_build_axes()` 要重建 4~6 个，被调用的场景很多
        # （切文件、切页签、切主题、缩放重绘）—— 这一项就能省 ~110 ms/次。
        # profile 里 15 次 `plotConfigTemplate.setupUi` + 34 次
        # `axisCtrlTemplate.setupUi` 全部来自这里。
        self.pi = pg.PlotItem(menuEnabled=False)
        glw.addItem(self.pi, row=row, col=col)
        self.pi.hideButtons()
        self._items: list[tuple] = []
        self.right: _RightAxis | None = None
        if right is not None:
            self.right = _RightAxis(self.pi, right[0], right[1])

    @property
    def vb(self):
        return self.pi.vb

    @property
    def rvb(self):
        return self.right.vb if self.right else None

    def add(self, vb, item):
        vb.addItem(item)
        self._items.append((vb, item))
        return item

    def plot(self, x, y, pen, vb=None, connect="all", z=None,
             antialias: bool | None = None):
        """画一条曲线；antialias=None 用全局设置，False 可关掉该曲线的抗锯齿
        （2026-12-26：高频/密集曲线在 Qt 抗锯齿描边下很慢，见 AttitudePanel 滑移率）。"""
        kw = {"pen": pen, "connect": connect}
        if antialias is not None:
            kw["antialias"] = antialias
        x2, y2 = _break_time_gaps(x, y)
        if x2 is not x:
            # 插入了 NaN 断点必须用 connect="finite"，否则 pyqtgraph 会把
            # NaN 两侧的点直接连起来（实测 connect="all" 仍连成一段）
            kw["connect"] = "finite"
        it = pg.PlotDataItem(x2, y2, **kw)
        if z is not None:
            it.setZValue(z)
        return self.add(vb or self.vb, it)

    def freeze_y(self, lo: float, hi: float, right: bool = False) -> None:
        """
        固定 Y 范围并锁死，避免后续 addItem 触发 autoRange 把它改掉。

        pyqtgraph 的 autoRange 默认是开启的，每加一个 item 就重算一次；
        主曲线的踏板/电量轴必须锁死，否则新曲线会把范围撑变形。

        **同时禁用 Y 轴的鼠标缩放**（`mouseEnabled[1] = False`）：
        autoRange=False 只挡自动缩放，滚轮/拖拽照样能手动把 Y 拉飞
        —— 实测截图出现过 Y 轴变成 150000 / -15000 的鬼值，
        正是因为 Y 还能被滚轮缩放。Y 范围由代码按数据定，用户不该改。
        """
        target = self.rvb if right else self.vb
        if target is None:
            return
        target.setYRange(lo, hi, padding=0)
        target.enableAutoRange(axis=pg.ViewBox.YAxis, enable=False)
        # 禁掉 Y 的滚轮缩放与拖拽：只允许缩放 X
        try:
            target.setMouseEnabled(x=True, y=False)
        except Exception:
            pass

    def lock_y(self, right: bool = False) -> None:
        """
        只禁用 Y 轴鼠标缩放，不改当前 Y 范围。

        用于 Y 范围已经由别处算好的场景（如胎温、胎压按数据自适应）。
        """
        target = self.rvb if right else self.vb
        if target is None:
            return
        target.enableAutoRange(axis=pg.ViewBox.YAxis, enable=False)
        try:
            target.setMouseEnabled(x=True, y=False)
        except Exception:
            pass

    def freeze_x(self, lo: float, hi: float) -> None:
        """
        锁定 X 范围为 lo~hi，并清掉**上一次**留下的缩放限制。

        ⚠ 必须清 limits（2026-12-05 修回归）
        ------------------------------------
        坐标轴改为复用 PlotItem/ViewBox 之后（见 6.58），
        `setLimits()` 设下的 `xLimits` **会留到下一次**。上一个文件是
        短圈（如 6.1 s → xLimits=[0, 1.015]）时，再打开 500 s 的长圈：

            X 可见范围 = 0.0000 ~ 1.0150      ← 被旧 limits 夹死
            曲线 X 数据范围 = 0.00 ~ 504.96

        表现就是"旧数据曲线显示不出来 / 只看到一条 0~1 秒的线"
        （用户实测截图 2026-12-05）。

        修法：设范围前先 `setLimits()` 清空（无参）。`limit_zoom()`
        会在需要时再设新限制。

        ⚠ 还要清**联动轴**的限制：主曲线四行 XLink 到 pedal，
        四行的 `xLimits` 各自独立。只在 pedal 上设新范围时，
        从属轴若还带着旧的 `minXRange`，`linkedXChanged` 会把 pedal
        又拉回旧窗口（实测：pedal 设 504.96，最终又变回 1.015）。
        """
        for vb in (self.vb, self.rvb):
            if vb is None:
                continue
            try:
                vb.setLimits()             # 清空旧限制（含 xLimits/xRange）
            except Exception:
                pass
        self.vb.setXRange(lo, hi, padding=0)
        self.vb.enableAutoRange(axis=pg.ViewBox.XAxis, enable=False)

    def limit_zoom(self, lo: float, hi: float,
                   min_ratio: float = 1.0, max_ratio: float = 10.0) -> None:
        """
        约束 X 轴缩放范围（用户要求：最小 1x、最大 10x）。

        语义：1x = 当前完整视图（lo~hi 全宽），10x = 放大到全宽的 1/10。
        所以可见宽度的允许区间是 [全宽/10, 全宽]。
        pyqtgraph 用 minXRange / maxXRange 表达这个约束，
        滚轮缩放和拖拽都会自动被它夹住，不用自己拦 wheelEvent。

        同时锁住 X 的平移边界，避免放大后把视图拖出数据范围。
        """
        span = hi - lo
        if span <= 0:
            return
        min_span = span / max(1.0, max_ratio)      # 放大 10x 时的可见宽度
        max_span = span / max(1.0, min_ratio)      # 1x 时的可见宽度
        # 只允许缩放/拖动 X；Y 范围由代码按数据定，不许用户改
        try:
            self.vb.setMouseEnabled(x=True, y=False)
        except Exception:
            pass
        try:
            self.vb.setLimits(xMin=lo, xMax=hi,
                              minXRange=min_span, maxXRange=max_span)
        except Exception:
            # 老版本 pyqtgraph 没有 minXRange，退化为只限制平移
            try:
                self.vb.setLimits(xMin=lo, xMax=hi)
            except Exception:
                pass
        # ⚠ 设完 limits **必须再设一次范围**（2026-12-05 修回归）
        # ----------------------------------------------------
        # `setLimits()` 内部会在值变化时调 `updateViewRange()`，它拿
        # **当时的 viewRange** 去和新 `maxXRange` 校验，可能把范围夹到
        # 一个中间值。实测：传 (0, 338.8) 进 freeze_x，出来却是
        # 0~302.476（302.476 = 上一个 limits 的 maxXRange，残留值）。
        # `check_axis_align_zoom` 因此报"限幅值应为 7.0710..70.7099"、
        # 12x/30x 只夹到 9.49x。
        # 设完 limits 再显式把范围设回去，最终状态就以这里的参数为准。
        try:
            self.vb.setXRange(lo, hi, padding=0)
            self.vb.enableAutoRange(axis=pg.ViewBox.XAxis, enable=False)
        except Exception:
            pass

    def fill(self, x, y, base, color, alpha=0.2, vb=None, z=-10):
        """
        填充到 base 水平线。

        用 pyqtgraph 原生的 PlotDataItem(fillLevel=...) 而不是
        FillBetweenItem：后者每次 setData 都要重算多边形，实测 2 ms/条，
        六条填充就是 12 ms，实时页会被它拖垮；原生填充 0.056 ms，快 40 倍。

        **alpha 会乘主题系数 `C["fill_mul"]`**（2026-12-05 加浅色主题）：
        深色底上 0.20 的填充刚好，同样的值在白色绘图区上会变成整片实色，
        把网格和线条全盖住（实测截图：油门/刹车糊成两大块绿红色）。
        浅色主题把系数设成 0.30，得到淡淡的水彩效果。
        """
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        if len(x) < 2:
            return None
        a = float(alpha) * float(C.get("fill_mul", 1.0))
        it = pg.PlotDataItem(
            x, y, pen=pg.mkPen(None), brush=_brush(color, a),
            fillLevel=float(base))
        it.setZValue(z)
        return self.add(vb or self.vb, it)

    def clear(self) -> None:
        """彻底拆掉：摘右轴 + 清图元。只在**真的要销毁**这个绘图区时用。"""
        if self.right is not None:
            self.right.detach()
        for vb, it in self._items:
            try:
                vb.removeItem(it)
            except Exception:
                pass
        self._items.clear()

    def clear_items(self) -> None:
        """
        只清曲线图元，**保留 PlotItem / ViewBox / 右轴**（复用路径用）。

        ⚠ 复用模式下不能用 `clear()`（2026-12-05 踩到）：
        它会调 `self.right.detach()` 把右轴 ViewBox 从 scene 摘掉并断开
        `sigResized`。但下一轮还要用同一个 PlotItem，
        于是出现两类报错：
          - `Failed to disconnect (_RightAxis.sync) from sigResized`
          - 退出时 `Internal C++ object (ViewBox) already deleted`
        而且右轴被摘走后，四行宽度对齐也就失效了（那正是 6.32 修好的东西）。
        """
        for vb, it in self._items:
            try:
                vb.removeItem(it)
            except Exception:
                pass
        self._items.clear()

    def set_shown(self, on: bool) -> None:
        """
        显示/隐藏整个绘图区（聚焦单图时用）。

        右轴 ViewBox 是手动 addItem 到 scene 的，**不受 PlotItem 的
        setVisible 影响**，必须单独隐藏 —— 否则主图藏起来了、
        右边那套刻度还挂在 scene 上，表现为一条孤零零的 Y 轴刻度留在原地
        （实测确认：只藏 pi 时 `right.vb.isVisible()` 仍为 True）。
        """
        self.pi.setVisible(on)
        if self.right is not None:
            self.right.vb.setVisible(on)


class _ColorBar(QWidget):
    """竖直色标条：顶部是最大值，底部是最小值。"""

    def __init__(self, label: str = "km/h", parent=None):
        super().__init__(parent)
        self._lo = 0.0
        self._hi = 1.0
        self._label = label
        self.setFixedWidth(58)
        self.setMinimumHeight(60)

    def set_range(self, lo: float, hi: float) -> None:
        if not np.isfinite(lo) or not np.isfinite(hi) or hi - lo < 1e-9:
            hi = lo + 1.0
        self._lo, self._hi = float(lo), float(hi)
        self.update()

    def paintEvent(self, ev) -> None:                      # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        bar = QRectF(r.left() + 6, r.top() + 16, 12, max(20, r.height() - 34))

        lut = turbo().getLookupTable(0.0, 1.0, 64)
        grad = QLinearGradient(bar.topLeft(), bar.bottomLeft())
        for i in range(64):
            c = QColor(int(lut[i][0]), int(lut[i][1]), int(lut[i][2]))
            grad.setColorAt(1.0 - i / 63.0, c)
        p.fillRect(bar, grad)
        p.setPen(QColor(C["border"]))
        p.drawRect(bar)

        p.setPen(QColor(C["text_dim"]))
        p.setFont(QFont(UI_FONT, 7))
        x = int(bar.right() + 4)
        p.drawText(x, int(bar.top()) + 4, f"{self._hi:.0f}")
        mid = (self._hi + self._lo) / 2
        p.drawText(x, int(bar.center().y()) + 4, f"{mid:.0f}")
        p.drawText(x, int(bar.bottom()) + 4, f"{self._lo:.0f}")
        p.drawText(int(bar.left()) - 2, r.height() - 2, self._label)


def _speed_scatter(vb, x, y, speed, size=4.0, alpha=0.75, levels=24):
    """
    按速度着色的散点。

    逐点设 brush 会建上万个 QBrush；先量化成 levels 档，
    每档只建一个 ScatterPlotItem，几千点也能瞬间画完。
    """
    idx = quantize_colors(speed, levels)
    lut = turbo().getLookupTable(0.0, 1.0, levels)
    out = []
    for k in range(levels):
        m = idx == k
        if not m.any():
            continue
        c = lut[k]
        sp = pg.ScatterPlotItem(
            x=np.asarray(x)[m], y=np.asarray(y)[m], size=size, pen=None,
            brush=pg.mkBrush(int(c[0]), int(c[1]), int(c[2]),
                             int(255 * alpha)))
        vb.addItem(sp)
        out.append(sp)
    return out


class _Overlay(QLabel):
    """
    盖在绘图区上的提示层。

    只覆盖 target（默认就是 parent 本身），不覆盖工具栏/仪表 ——
    实时页早期版本把整个面板盖住，连「连接游戏」按钮都点不到了。
    """

    def __init__(self, parent: QWidget, target: QWidget | None = None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setObjectName("EmptyHint")
        # 颜色走 QSS（`QLabel#EmptyHint`），不写死内联样式 ——
        # 内联样式在切主题时不会更新，深色底的白字会留在浅色界面上。
        self.setStyleSheet("")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._target = target or parent
        self._target.installEventFilter(self)
        parent.installEventFilter(self)

    def _sync(self) -> None:
        t = self._target
        if t is self.parent():
            self.setGeometry(self.parent().rect())
        else:
            # 把 target 的位置换算到父控件坐标系
            tl = t.mapTo(self.parent(), t.rect().topLeft())
            self.setGeometry(tl.x(), tl.y(), t.width(), t.height())

    def eventFilter(self, obj, ev) -> bool:                # noqa: N802
        if ev.type() == ev.Type.Resize and obj in (self.parent(), self._target):
            self._sync()
        return False

    def showEvent(self, ev) -> None:                       # noqa: N802
        # 重新显示时也要按 target 对齐（2026-12-19 修）：
        # 之前 `_empty_hint()` 只把几何设成 parent 全尺寸，等下一次 Resize
        # 事件才 `_sync()` → 右键关闭悬浮窗、切回曲线页时，提示层盖住整个
        # LivePanel（包括工具栏按钮），改变窗口大小才恢复。
        super().showEvent(ev)
        try:
            self._sync()
        except Exception:
            pass


def _empty_hint(widget: QWidget, text: str = "未选中圈次",
                target: QWidget | None = None) -> None:
    """
    空态提示。

    target 指定覆盖范围（例如实时页只盖绘图区，别盖住工具栏），
    不传就盖住整个 widget。
    """
    lbl = getattr(widget, "_empty", None)
    if lbl is None or getattr(lbl, "_target", None) is not (target or widget):
        if lbl is not None:
            lbl.deleteLater()
        lbl = _Overlay(widget, target)
        widget._empty = lbl
    lbl.setText(text)
    # 有 target 时必须立刻按 target 对齐（别先铺满整个 widget 等 Resize）
    try:
        lbl._sync()
    except Exception:
        lbl.setGeometry(widget.rect())
    lbl.show()
    lbl.raise_()


def _hide_hint(widget: QWidget) -> None:
    lbl = getattr(widget, "_empty", None)
    if lbl is not None:
        lbl.hide()


# ==================================================================== 主曲线

class PlotPanel(QWidget):
    """四联主曲线：油门/刹车、挡位/速度、电量、ERS 档位/放电功率。"""

    # X 轴最大放大倍数（滚轮/拖拽）：1x = 完整一圈，10x = 放大到 1/10 宽度
    MAX_ZOOM = 10.0
    MIN_ZOOM = 1.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sess: Session | None = None
        self._laps: list[Lap] = []
        self._best: Lap | None = None
        self._solo: Lap | None = None
        self._xmode = "time"
        self._boxes: dict[str, _PlotBox] = {}
        # 设置页（2026-12-19）：被隐藏的子图 key / 色块填充开关
        self._hidden_keys: set[str] = set()
        self._fill_enabled: bool = True
        self._vlines: list[pg.InfiniteLine] = []
        self._kw_range = 0.0
        self._records: dict = {}      # 历史最快记录，由主窗口注入
        self._focus: str | None = None   # 聚焦的单图 key，None = 四联全显
        self._focus_prev: str | None = None
        self._mini_ref_lap = None        # mini sector 的基准圈（最快有效圈）
        # 跨文件对比时，同一赛道布局下的全部有效圈（空 = 关掉跨文件）
        self._cross_valid: list = []
        # 弯道底纹（2026-12-08 新增，见 HANDOVER 第 8 节 ②）
        self._corners: list = []         # 当前赛道的弯道（由主窗口注入）
        self._shade_corners = True       # 是否在四联图上打弯道底色
        self._corner_regions: list = []  # 已画的 LinearRegionItem（重绘前清）

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(2)

        self.glw = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw)
        self.glw.ci.layout.setVerticalSpacing(10)
        lay.addWidget(self.glw, 1)

        # 底部 sector 条：显示分段划分与和历史最快的秒差
        # mini sector 条放在它**上方**（25 段，更细的对照）
        self.mini_bar = MiniSectorBar()
        lay.addWidget(self.mini_bar)
        self.sector_bar = SectorBar()
        lay.addWidget(self.sector_bar)
        # 点 mini 段 → 曲线缩放到该段 + 赛道图定位（2026-12-08 新增）
        self.mini_bar.segmentClicked.connect(self._on_mini_clicked)
        # 外部回调：主窗口挂上去做赛道图联动
        self.on_zoom_to_ncp = None      # callable(ncp_lo, ncp_hi, label) | None
        # 绘图区尺寸/位置变化时要重新对齐 sector 条
        self.glw.installEventFilter(self)

        # 圈次图例按钮条（点一下单独显示该圈）
        self._legend_host = QWidget()
        self._legend_bar = QHBoxLayout(self._legend_host)
        self._legend_bar.setContentsMargins(2, 0, 2, 0)
        self._legend_bar.setSpacing(6)
        lay.addWidget(self._legend_host)

        # 信息栏 + 「还原缩放」按钮（2026-12-08）
        # ----------------------------------------
        # 点弯道行 / 点 mini 段会把 X 轴缩放到很窄的区间（一个弯在时间轴上
        # 只有 0.5~2 s），滚轮要滚很多次才能退回整圈。给一个显式按钮，
        # 并且只在"手动缩放过"时出现，不占平时的地方。
        info_row = QHBoxLayout()
        info_row.setContentsMargins(0, 0, 0, 0)
        info_row.setSpacing(8)
        self._info = QLabel("把鼠标移到图上查看数值　·　双击任意曲线图放大该图")
        self._info.setStyleSheet(f"color:{C['text_dim']};font-size:8pt;")
        info_row.addWidget(self._info, 1)
        self.btn_reset_zoom = QPushButton("还原缩放")
        self.btn_reset_zoom.setObjectName("DimSmall")
        self.btn_reset_zoom.setMinimumHeight(20)
        self.btn_reset_zoom.setMaximumWidth(84)
        self.btn_reset_zoom.setVisible(False)
        self.btn_reset_zoom.setToolTip(
            "把曲线 X 轴退回整圈视图（点弯道行或 mini 段之后出现）")
        self.btn_reset_zoom.clicked.connect(self._on_reset_zoom_clicked)
        info_row.addWidget(self.btn_reset_zoom, 0)
        lay.addLayout(info_row)

        self._empty = None
        self._build_axes()
        self.glw.scene().sigMouseMoved.connect(self._on_move)
        self.glw.scene().sigMouseClicked.connect(self._on_click)

    # --------------------------------------------------------- 坐标轴
    def _build_axes(self, rebuild: bool = False) -> None:
        """
        建/复用四联图的坐标轴。

        ⚠ **PlotItem 必须复用，不能每次重建**（2026-12-05 性能修复）
        -----------------------------------------------------------
        `pyqtgraph.PlotItem.__init__` 会**无条件**构建整套右键菜单：
        `plotConfigTemplate_generic.setupUi()` 实测 **22.6 ms/个**
        （一堆 QWidget / QLineEdit / QSpinBox + 几十个 Signal.connect），
        而且这段跟 `menuEnabled` 参数**无关** —— 传 `False` 也照样建，
        只是 `ctrlMenu` 不返回而已（读了 pyqtgraph 源码确认）。

        四联图 = 4 个 PlotItem ≈ **90 ms**，`_draw_lap` 里还会再建，
        一次 `_draw_all` 实测 **700+ ms**。而切文件、切页签、切主题、
        甚至切一圈都会走这条路 —— 用户体感就是"点一下卡一下"。

        现在：首次建好就留着，后续只 `box.clear()` 掉曲线 item，
        重设标题/标签/样式（这些才是随数据变化的）。实测效果见 6.58。

        `rebuild=True` 时强制重建（只在真的需要换布局时用）。
        """
        have = bool(getattr(self, "_boxes", None)) and not rebuild
        if have:
            # 复用已有坐标轴：只清**图元**，不动 PlotItem / ViewBox / 右轴
            # （用 clear() 会 detach 右轴 → 断连警告 + 右轴消失，见 clear_items）
            for box in self._boxes.values():
                box.clear_items()
            # 弯道底纹的 LinearRegionItem 也是通过 box.add() 登记的，
            # 已被 clear_items 一并移除 —— 这里同步清引用，否则下一轮
            # `_apply_corner_shade` 会对着已移除的 item 再 removeItem 一次
            # （有 try 兜着不会报错，但引用会越攒越多）。
            self._corner_regions = []
            # ⚠ 不在这里清 `_vlines`：准线是直接 addItem 到 vb 的，
            # 没有被登记进 `_items`，clear_items 不会删它 —— 下面的
            # "按需补"逻辑会看到它已存在而跳过，不会重复叠线。
        else:
            # 先摘掉旧右轴 ViewBox，否则重建后会在 scene 里叠出第二套刻度
            for box in getattr(self, "_boxes", {}).values():
                box.clear()
            self.glw.clear()
            self._boxes = {}
            self._vlines = []
            self._corner_regions = []

            b_pedal = _PlotBox(self.glw, 0)
            b_gear = _PlotBox(self.glw, 1, right=("km/h", C["speed"]))
            b_ers = _PlotBox(self.glw, 2)
            b_pwr = _PlotBox(self.glw, 3, right=("kW", C["ers_out"]))
            self._boxes = {"pedal": b_pedal, "gear": b_gear,
                           "ers": b_ers, "pwr": b_pwr}

            # ⚠ 四行的绘图区宽度必须一致，否则横轴对不齐（用户实测反馈）：
            # 有右轴的行（gear/pwr）右边界比无右轴的行内缩 52~53 px，
            # 四条曲线的 X 轴刻度位置互相错开，没法纵向对照同一时刻。
            #
            # 做法：**所有行都挂一个右轴**，没数据的行把刻度值和刻度线隐藏，
            # 只保留 52 px 的占位宽度。这样四行 ViewBox 的左右边界完全相等
            # （实测宽度极差 0 px），且不影响原有排版。
            for key in ("pedal", "ers"):
                b = self._boxes[key]
                b.pi.showAxis("right")
                ax = b.pi.getAxis("right")
                ax.setWidth(52)                    # 与 _RightAxis 一致
                ax.setStyle(showValues=False)       # 不画刻度值
                ax.setPen(pg.mkPen(None))           # 不画轴线
                ax.setTextPen(pg.mkPen(None))

            for i, h in enumerate((115, 115, 72, 78)):
                self.glw.ci.layout.setRowStretchFactor(i, h)

            # 四行共享 X
            for key in ("gear", "ers", "pwr"):
                self._boxes[key].pi.setXLink(b_pedal.pi)

        # ---- 十字准线：按"每个 box 是否已有"来补，两条路径都成立 ----
        # 不能在 rebuild 分支里无脑 append：复用路径不清 `_vlines` 里已有的，
        # 若这里再 new 一条，行上会叠两根白线（实测过）。
        for key in ("pedal", "gear", "ers", "pwr"):
            box = self._boxes[key]
            if not any(getattr(vl, "_owner_key", None) == key
                       for vl in self._vlines):
                vl = pg.InfiniteLine(angle=90, movable=False,
                                     pen=_pen("#ffffff", 0.7, 0.30))
                vl.setZValue(99)
                vl._owner_key = key          # 标记归属，供上面查重
                box.vb.addItem(vl)
                self._vlines.append(vl)

        # ---- 以下每轮都要重设（随 xmode / 主题 / 数据变化）----
        b_pedal, b_gear = self._boxes["pedal"], self._boxes["gear"]
        b_ers, b_pwr = self._boxes["ers"], self._boxes["pwr"]

        xlabel = "赛道进度 (%)" if self._xmode == "progress" else "圈内时间 (s)"

        _style_plot(b_pedal.pi, hide_x=True)
        _set_left_label(b_pedal.pi, "踏板 %")
        b_pedal.pi.setTitle("油门 / 刹车", color=C["text_dim"], size="9pt")

        _style_plot(b_gear.pi, hide_x=True)
        _set_left_label(b_gear.pi, "挡位")
        b_gear.pi.setTitle("挡位 / 速度", color=C["text_dim"], size="9pt")

        _style_plot(b_ers.pi, hide_x=True)
        _set_left_label(b_ers.pi, "电量 %")
        b_ers.pi.setTitle("电量", color=C["text_dim"], size="9pt")

        _style_plot(b_pwr.pi, show_x_label=True, xlabel=xlabel)
        _set_left_label(b_pwr.pi, "档位", C["ers"])
        b_pwr.pi.setTitle("ERS 档位（青） / 放电功率（红=放电 橙=充电）",
                          color=C["text_dim"], size="9pt")

        # ⚠ XLink 与十字准线**只在 rebuild 分支建**（上面），这里不能重复做 ——
        # 复用模式下再加一次会叠出第二条准线（视觉上像"两条并排的白线"）。

        # 重建后把聚焦状态重新应用一遍，否则一旦重绘就退回四联
        self._apply_focus()

        # X 范围变化（滚轮缩放/拖拽）时，让 sector 条跟着走。
        # 只连 pedal：其余三行 XLink 到它，范围一定同步。
        try:
            b_pedal.vb.sigRangeChanged.connect(self._on_x_range_changed)
        except Exception:
            pass

    # --------------------------------------------------------- 聚焦单图
    def _on_click(self, ev) -> None:
        """
        点击曲线图 → 放大该图（其它隐藏）；再点同一张 → 还原四联。

        为什么不响应拖拽：pyqtgraph 在 `mouseReleaseEvent` 里只有
        `clickEvents` 存在时才 sendClickEvent，拖动/缩放后该列表已被清空，
        所以缩放后松手不会误触发 —— 已核对 pyqtgraph 0.14 源码。
        """
        if self._sess is None or not self._laps:
            return
        if _is_double_click(ev):
            return
        key = None
        for k, box in self._boxes.items():
            if box.pi.vb.sceneBoundingRect().contains(ev.scenePos()):
                key = k
                break
        if key is None:
            return
        self.set_focus(None if self._focus == key else key)

    def set_focus(self, key: str | None) -> None:
        """聚焦某一张图（key 见 self._boxes），None 恢复四联全显。"""
        key = key if key in self._boxes else None
        if key in getattr(self, "_hidden_keys", set()):
            key = None
        if key == self._focus:
            return
        self._focus = key
        # 线宽随聚焦状态变化（放大后加粗提亮），必须重绘一次
        if self._sess is not None and self._laps:
            self.draw(self._sess, self._laps, self._best)
        else:
            self._apply_focus()

    def _apply_focus(self) -> None:
        """按 self._focus 与设置页的隐藏列表显示/隐藏各绘图区。"""
        if not self._boxes:
            return
        f = self._focus
        hidden = getattr(self, "_hidden_keys", set())
        if f in hidden:
            f = None
        order = ("pedal", "gear", "ers", "pwr")
        show_keys = ([f] if f is not None else
                     [k for k in order if k not in hidden])
        if not show_keys:
            show_keys = list(order)            # 兜底：一个都不显示时全显
        for k, box in self._boxes.items():
            box.set_shown(k in show_keys)
        # ⚠ 光 setVisible(False) 不够：pyqtgraph 的 QGraphicsGridLayout 会给
        # 隐藏项保留一个最小行高（实测 50.5 px），聚焦后底下仍留一条空白。
        # 必须同时把该行 setRowMaximumHeight(0)，才能压到 0.5 px。
        try:
            lay = self.glw.ci.layout
            for i, k in enumerate(order):
                if k not in self._boxes:
                    continue
                if k in show_keys:
                    lay.setRowMaximumHeight(i, 16777215)   # QWIDGETSIZE_MAX
                    if f is not None:
                        lay.setRowStretchFactor(i, 100)
                    else:
                        lay.setRowStretchFactor(i, (115, 115, 72, 78)[i])
                else:
                    lay.setRowMaximumHeight(i, 0)
                    lay.setRowStretchFactor(i, 0)
        except Exception:
            pass
        # 两个条只在整体视图下有意义；聚焦单图时隐藏，避免占位错位。
        # ⚠ mini 条还有第二个条件：至少两个有效圈（用户要求）。
        # 这里不能简单写成 `setVisible(f is None)` —— 那样会把
        # _update_mini_sectors 算好的"不足两圈就隐藏"又推翻掉。
        self.sector_bar.setVisible(f is None)
        if f is None:
            self.mini_bar.setVisible(len(self._mini_valid_laps()) >= 2)
            self._sync_sector_bar()
        else:
            self.mini_bar.setVisible(False)
        # 标题提示当前聚焦了哪张图
        if f is not None:
            title = {
                "pedal": "油门 / 刹车",
                "gear": "挡位 / 速度",
                "ers": "电量",
                "pwr": "ERS 档位 / 放电功率",
            }.get(f, f)
            self._info.setText(f"已放大：{title}　·　再点一下该图还原四联视图")

    # ------------------------------------------------- 设置页（2026-12-19）
    def set_hidden_items(self, keys) -> None:
        """设置页：隐藏指定的子图 key（pedal/gear/ers/pwr）。"""
        ks = {k for k in (keys or ()) if k in ("pedal", "gear", "ers", "pwr")}
        if ks == getattr(self, "_hidden_keys", set()):
            return
        self._hidden_keys = ks
        if self._focus in ks:
            self._focus = None
        self._apply_focus()
        if self._sess is not None and self._laps:
            try:
                self.draw(self._sess, self._laps, self._best)
            except Exception:
                pass

    def set_fill_enabled(self, on: bool) -> None:
        """设置页：主曲线色块填充开关（关闭后只画线）。"""
        on = bool(on)
        if on == getattr(self, "_fill_enabled", True):
            return
        self._fill_enabled = on
        if self._sess is not None and self._laps:
            try:
                self.draw(self._sess, self._laps, self._best)
            except Exception:
                pass

    def set_xmode(self, mode: str) -> None:
        if mode == self._xmode:
            return
        self._xmode = mode
        if self._sess is not None:
            self.draw(self._sess, self._laps)

    # --------------------------------------------------------- sector 条
    def eventFilter(self, obj, ev) -> bool:                # noqa: N802
        """绘图区尺寸变化时重新对齐 sector 条。"""
        if obj is self.glw and ev.type() in (ev.Type.Resize,
                                             ev.Type.Show):
            QTimer.singleShot(0, self._sync_sector_bar)
        return False

    def _sync_sector_bar(self) -> None:
        """
        让两个条（mini sector / sector）的左右边界与 pedal 图 ViewBox 一致。

        两条必须用**同一个** left/right，否则缩放后上下会错位。
        """
        hidden = getattr(self, "_hidden_keys", set())
        b = next((box for k, box in self._boxes.items()
                  if k not in hidden), None)
        if b is None:
            b = self._boxes.get("pedal")
        if b is None:
            return
        try:
            vb_rect = b.pi.vb.sceneBoundingRect()      # 在 scene 坐标系
            # scene 坐标 → 控件像素
            view = self.glw.scene().views()[0]
            tl = view.mapFromScene(vb_rect.topLeft())
            br = view.mapFromScene(vb_rect.bottomRight())
            # glw 在本控件里的偏移
            off = self.glw.geometry().topLeft() - self.rect().topLeft()
            left = tl.x() + off.x()
            right = br.x() + off.x()
            self.sector_bar.set_alignment(left, right)
            self.mini_bar.set_alignment(left, right)
        except Exception:
            pass

    def _sync_sector_range(self) -> None:
        """
        把当前 X 可见范围同步给两个条，让它们跟随缩放。

        缩放曲线时分段条要跟着拉伸/裁剪，否则下方条还停在
        全圈视图，和上方曲线对不上（用户截图反馈）。
        """
        b = self._boxes.get("pedal")
        if b is None:
            return
        try:
            xlo, xhi = b.vb.viewRange()[0]
            # 数据完整范围：优先用锁 X 时记下的 limits
            lim = b.vb.state.get("limits") or {}
            xl = (lim.get("xLimits") or [None, None])[0]
            xh = (lim.get("xLimits") or [None, None])[1]
            if xl is None or xh is None or xh <= xl:
                xl, xh = xlo, xhi

            # ⚠ 时间轴下"数据完整范围"不能直接用 X 轴上限。
            #
            # X 轴按**最长圈**设（74.5s），但当前显示的圈可能只有 69.7s
            # —— 曲线画到 69.7s 就结束，右边留白。若 bar 还按 74.5s
            # 换算比例，末段会一直画到 X 轴尽头，比曲线多出 68 px
            # （用户反馈："圈内时间下要与曲线左右对齐"）。
            #
            # ⚠ **终点不能用游戏圈速**（2026-12-05 修）。
            # 起终点不重合 / 强制过维修区的赛道（纽北 touristenfahrten），
            # 一圈墙钟时长比游戏圈速长 30+ 秒（实测 334.709 vs 298.006，
            # 那段路本来就不计时，见 HANDOVER 6.43）。而曲线画的是**帧时刻**
            # （墙钟）—— 拿圈速当终点，bar 会短 108 px，界面上表现为
            # "分段条比曲线早收尾一大截"。
            #
            # 正确基准是**曲线数据的实际 X 终点**：与曲线同源，任何赛道形态
            # 都成立（进度轴下曲线铺满 0~100，用 100 即可）。
            cur = self._solo or self._best or (
                self._laps[0] if self._laps else None)
            if self._xmode != "progress":
                end = self._curve_x_end(cur)
                if end is not None and end > 0:
                    xh = min(float(xh), float(end))
            else:
                xh = 100.0
                xl = 0.0
            self.sector_bar.set_view_range(xlo, xhi, float(xl), float(xh))
            self.mini_bar.set_view_range(xlo, xhi, float(xl), float(xh))
        except Exception:
            pass

    def _curve_x_end(self, lap: "Lap | None") -> float | None:
        """
        曲线数据在本圈的**实际 X 终点**（秒）。

        取 pedal 行里已画 item 的 `xData` 末值 —— 那就是曲线真正画到的
        位置，与曲线严格同源。取不到时退回帧时刻跨度，最后才退圈速。
        """
        xs: list[float] = []
        b = self._boxes.get("pedal")
        if b is not None:
            for _vb, it in b._items:
                xd = getattr(it, "xData", None)
                if xd is not None and len(xd):
                    try:
                        xs.append(float(xd[-1]))
                    except (TypeError, ValueError):
                        pass
        if xs:
            return max(xs)
        # 兜底：用帧时刻（墙钟），不是游戏圈速
        if lap is not None and lap.frames:
            try:
                return float(lap.frames[-1].t - lap.frames[0].t)
            except Exception:
                pass
        return None

    def _on_x_range_changed(self, *args) -> None:
        """ViewBox 的 X 范围变化（滚轮/拖拽/程序设置）→ 刷新 sector 条。"""
        if self.sector_bar.isVisible():
            self._sync_sector_range()

    # --------------------------------------------------------- 缩放到区间
    def x_span_for_ncp(self, ncp_lo: float, ncp_hi: float,
                       pad_frac: float = 0.15) -> tuple[float, float] | None:
        """
        把赛道进度区间 [ncp_lo, ncp_hi] 换算成**当前 X 轴**上的时刻/百分比区间。

        为什么需要它
        ------------
        弯道表和 mini sector 条拿到的都是 **ncp**（0..1），而曲线的 X 轴
        有两种模式：时间轴（秒）和进度轴（ncp×100）。要让曲线跟着缩放到
        某个弯/某段，必须先把 ncp 换算成当前 X 轴的坐标。

        ⚠ 时间轴下**不能用 `ncp × 圈速` 换算**（2026-12-08）
        ------------------------------------------------
        实测圣保罗基准圈：ncp=0.75 处真实时刻比线性换算晚 3.98 s（+5.7%），
        ncp=0.5 处早 2.85 s（-4.1%）—— 弯道慢、直道快，时间与进度严重
        非线性（`mini_sector_bar._to_x` 已经踩过同一个坑）。
        必须按**当前显示圈的帧数据**插值：把 (展开 ncp, 帧时刻) 建表查值。

        返回 None 表示算不出来（没数据 / 区间不落在本圈范围内）。
        """
        lap = self._solo or self._best or (
            self._laps[0] if self._laps else None)
        if lap is None or len(lap.frames) < 3:
            return None
        if ncp_hi <= ncp_lo:
            return None

        if self._xmode == "progress":
            # 进度轴：X 就是 ncp×100，直接换算（与 _draw_lap 同口径）
            pad = (ncp_hi - ncp_lo) * pad_frac
            lo = max(0.0, (ncp_lo - pad) * 100.0)
            hi = min(100.0, (ncp_hi + pad) * 100.0)
            return (lo, hi) if hi > lo else None

        # 时间轴：按帧插值
        fs = lap.frames
        ncp = np.asarray([f.ncp for f in fs], dtype=float)
        t = np.asarray([f.t - fs[0].t for f in fs], dtype=float)
        # 展开回绕（与 core/session._unroll_ncp 同口径）
        base = 0.0
        xs = np.empty_like(ncp)
        prev = ncp[0]
        xs[0] = ncp[0]
        for i in range(1, len(ncp)):
            if ncp[i] < prev - 0.5:
                base += 1.0
            xs[i] = base + ncp[i]
            prev = ncp[i]
        keep = np.concatenate(([True], np.diff(xs) > 1e-9))
        xs, t = xs[keep], t[keep]
        if len(xs) < 3:
            return None
        lo_d, hi_d = float(xs[0]), float(xs[-1])

        # 弯的 ncp 是绝对 0..1，当前圈的展开进度可能是 0.99~1.99，
        # 试整数偏移让区间落进数据范围（见 _corner_spans 的同款处理）
        pick = None
        for off in (0, -1, 1, -2, 2):
            if lo_d - 1e-9 <= ncp_lo + off and ncp_hi + off <= hi_d + 1e-9:
                pick = off
                break
        if pick is None:
            return None
        a, b = ncp_lo + pick, ncp_hi + pick
        x0 = float(np.interp(a, xs, t))
        x1 = float(np.interp(b, xs, t))
        if x1 <= x0:
            return None
        pad = (x1 - x0) * pad_frac
        return (max(0.0, x0 - pad), x1 + pad)

    def zoom_to_range(self, lo: float, hi: float,
                      label: str = "") -> bool:
        """
        把四联图的 X 轴缩放到 [lo, hi]（2026-12-08 新增）。

        用于：点弯道表的行 → 曲线缩放到那个弯；点 mini sector 段 → 缩放到那段。

        ⚠ 必须**临时放宽 `minXRange`**（2026-12-08 实测）
        ----------------------------------------------
        `limit_zoom()` 按用户要求把最小可见宽度限制为"全宽/10"
        （monza 单圈 85 s → 最小 8.5 s）。但一个弯在时间轴上通常只有
        0.5~2 s，mini 段更短 —— 直接 `setXRange` 会被 `xRange`
        下限夹回去：实测想设 0.8 s，实际得到 9.54 s 宽，
        等于"点了没反应"。

        做法：设范围前把 limits 的 `minXRange` 临时改成本次要用的宽度，
        滚轮再缩时仍受新下限约束（不会无限放大），点「还原」时
        `reset_zoom()` 把 10x 的限制装回去。

        返回是否真的设进去了。
        """
        b = self._boxes.get("pedal")
        if b is None or hi <= lo:
            return False
        span = hi - lo
        # 数据完整范围：用于 xLimits 的平移边界
        lim = b.vb.state.get("limits") or {}
        xl = (lim.get("xLimits") or [None, None])[0]
        xh = (lim.get("xLimits") or [None, None])[1]
        if xl is None or xh is None or xh <= xl:
            xl, xh = 0.0, max(hi, 1.0)
        try:
            b.vb.setLimits(xMin=float(xl), xMax=float(xh),
                           minXRange=max(1e-6, span * 0.5),
                           maxXRange=max(float(xh - xl), span))
            b.vb.setXRange(float(lo), float(hi), padding=0)
            b.vb.enableAutoRange(axis=pg.ViewBox.XAxis, enable=False)
        except Exception:
            return False
        self._zoomed_manual = True
        btn = getattr(self, "btn_reset_zoom", None)
        if btn is not None:
            btn.setVisible(True)
        if label:
            self._info.setText(f"{label}　·　点「还原缩放」或滚轮恢复")
        # 条要立刻跟上（sigRangeChanged 也会触发，但显式刷一次更稳）
        self._sync_sector_range()
        return True

    def _on_reset_zoom_clicked(self) -> None:
        """
        点「还原缩放」按钮（2026-12-08）。

        除了把曲线退回整圈，**也要让赛道图和弯道表选中态一起还原** ——
        否则会出现"曲线是整圈、地图还锁在某个弯"的不一致状态。
        """
        self.reset_zoom()
        # mini 段的高亮也清掉
        try:
            self.mini_bar.set_picked(None)
        except Exception:
            pass
        # 通知主窗口还原赛道图（与 _on_mini_clicked 的还原路径同一套）
        cb = getattr(self, "on_zoom_to_ncp", None)
        if callable(cb):
            try:
                cb(None, None, "")
            except Exception:
                pass

    def reset_zoom(self) -> None:
        """
        还原到整圈视图（2026-12-08 新增，配合 `zoom_to_range`）。

        把 `limit_zoom` 的 1x~10x 限制装回去，并把范围设回完整一圈。
        """
        b = self._boxes.get("pedal")
        if b is None:
            return
        self._zoomed_manual = False
        btn = getattr(self, "btn_reset_zoom", None)
        if btn is not None:
            btn.setVisible(False)
        try:
            lap = self._solo or self._best or (
                self._laps[0] if self._laps else None)
            if self._xmode == "progress":
                lo, hi = 0.0, 100.0
            else:
                end = self._curve_x_end(lap)
                if end is None or end <= 0:
                    end = max((l.lap_time_s for l in self._laps), default=1.0)
                lo, hi = 0.0, max(1.0, end * 1.015)
            b.limit_zoom(lo, hi, 1.0, self.MAX_ZOOM)
            self._sync_sector_range()
            self._info.setText("已还原整圈视图　·　把鼠标移到图上查看数值")
        except Exception:
            pass

    @property
    def is_zoomed(self) -> bool:
        """当前是否是"手动缩放到某个区间"的状态（供主窗口决定按钮可见性）。"""
        return bool(getattr(self, "_zoomed_manual", False))


    def _update_sectors(self, laps: list[Lap], prog: bool) -> None:
        """
        计算并显示分段条。

        段的边界从帧的 sector 号推出来：
        找每段在本圈 x 轴上的起止比例，用时取游戏给的 lastSectorTime。
        与历史最快的差值从 records 里读。
        """
        self._sync_sector_bar()
        if not laps:
            self.sector_bar.clear()
            return

        # 只看当前显示的那一圈：solo 优先 → 最快圈 → 第一圈
        lap = None
        if self._solo in laps:
            lap = self._solo
        elif self._best in laps:
            lap = self._best
        elif laps:
            lap = laps[0]
        if lap is None or len(lap.frames) < 10:
            self.sector_bar.clear()
            return
        fs = lap.frames

        # 历史分段
        hist: list[float] = []
        if self._sess is not None:
            try:
                from core.records import get_record, session_key
                rec = get_record(self._records, session_key(self._sess))
                hist = [float(v) for v in (rec.get("sectors") or [])]
            except Exception:
                hist = []
        while len(hist) < 3:
            hist.append(0.0)

        # 每段在 x 轴上的范围
        if prog:
            # 进度轴：按**真实的 sector 边界**切，不能用 k/3 均分
            #
            # 2026-12-04 修：原来写死 `k/3.0`，而纽北的分段边界是
            # ncp 0.47 / 0.78（不是 0.33 / 0.66）。均分出来的三段
            # 与曲线上的实际分段对不上，视觉上只看到 S1
            # （用户实测：左边表格有三段，右边图表只有 S1）。
            from core.mini_sector import sector_bounds
            bnd = sector_bounds(lap, self._sess.static.track
                                if self._sess else "")
            if bnd and len(bnd) >= 4:
                spans = [(bnd[k] * 100.0, bnd[k + 1] * 100.0)
                         for k in range(3)]
            else:
                spans = [(k * 100.0 / 3.0, (k + 1) * 100.0 / 3.0)
                         for k in range(3)]
            x_min, x_max = 0.0, 100.0
        else:
            # 时间轴：按 sector 号变化的帧时刻切
            #
            # 注意：一圈里 sector 号可能因为圈末/圈首的边界帧出现一次
            # "回绕"（2→0），那一次不能当成 S3 的结束点，否则 S1 会被
            # 压成 0 宽度。做法是只认"朝后走"的切换（0→1、1→2）。
            t0 = fs[0].t
            t_end = lap.lap_time_s

            # 老存档没有 sector 字段（全是 0），这时按 ncp 固定边界切
            has_sector_data = len({f.sector for f in fs}) > 1
            if not has_sector_data:
                from core.session import _SECTOR_BOUNDS, _SECTOR_BOUNDS_DEFAULT
                track = (self._sess.static.track or "").lower() \
                    if self._sess else ""
                lo, hi = _SECTOR_BOUNDS_DEFAULT
                for key, bnd2 in _SECTOR_BOUNDS.items():
                    if key in track:
                        lo, hi = bnd2
                        break
                # **边界时刻必须与 `lap_sectors` 的算法同源**（2026-12-04 修）
                #
                # `lap_sectors` 的老存档回退走 `_sectors_from_ncp()`，
                # 它是**逐帧累加**：每帧的 `dt` 归到"该帧 ncp 所在的段"。
                # 这里如果用 `np.interp` 找 ncp 越过边界的时刻，会得到
                # 另一套数值 —— 实测纽北圈2 的 S1 用时 108.338s，
                # 而 interp 算出的边界在 118.130s，差 9.8s，
                # 界面上"分段条位置"和"显示用时"自相矛盾。
                #
                # 所以这里也逐帧累加，得到每个段的**累计结束时刻**。
                ends: list[float] = [0.0, 0.0, 0.0]
                acc = 0.0
                # ncp 要展开：圈首不一定在 0（纽北是 0.8692）
                from core.session import _unroll_ncp
                xs, _ = _unroll_ncp(fs)
                base = xs[0]
                prev_x = base                  # 上一帧的归零进度
                for i in range(1, len(fs)):
                    dt = fs[i].t - fs[i - 1].t
                    # 这一帧的 dt 归到"上一帧所在段"（与 _sectors_from_ncp
                    # 的 `out[seg] += dt` 保持同一归属规则）
                    rel = prev_x
                    seg = 0 if rel < lo else (1 if rel < hi else 2)
                    acc += dt
                    ends[seg] = acc
                    prev_x = xs[i] - base
                # 补齐各段结束时刻（某段没帧时沿用上一段）
                for k in range(1, 3):
                    if ends[k] <= 0:
                        ends[k] = ends[k - 1]
                marks = [0.0, ends[0], max(ends[1], ends[0]), t_end]
            else:
                marks = [0.0]
                prev = fs[0].sector
                for f in fs[1:]:
                    cur = f.sector
                    if cur != prev and cur == (prev + 1) % 3:
                        tt = f.t - t0
                        if tt > marks[-1] + 0.05:      # 至少 50ms 才算一段
                            marks.append(tt)
                    prev = cur
                marks.append(t_end)

            marks = sorted(set(round(m, 3) for m in marks))
            spans = []
            for k in range(len(marks) - 1):
                if marks[k + 1] - marks[k] > 0.05:
                    spans.append((marks[k], marks[k + 1]))
            x_min, x_max = 0.0, max(1.0, t_end)

        # 分段时间：必须带下一圈开头几帧，否则圈末那段（通常 S3）取不到
        # （游戏把最后一段的用时写在下一圈第 1~2 帧，见 core.session 的说明）
        sec_dur: list[float] = []
        if self._sess is not None:
            all_laps = self._sess.laps
            try:
                idx = all_laps.index(lap)
            except ValueError:
                idx = -1
            tail = (all_laps[idx + 1].frames[:8]
                    if 0 <= idx < len(all_laps) - 1 else None)
            sec_dur = lap_sectors(lap, tail, self._sess.static.track)

        segs = []
        span_x = max(1e-6, x_max - x_min)
        for k, (a, b) in enumerate(spans[:3]):
            dur = sec_dur[k] if k < len(sec_dur) else 0.0
            h = hist[k] if k < len(hist) else 0.0
            delta = (dur - h) if (dur > 0 and h > 0) else None
            segs.append((f"S{k+1}", (a - x_min) / span_x,
                         (b - x_min) / span_x, dur, delta))

        # 维修区区间
        pit_spans = []
        if not prog:
            t0 = fs[0].t
            start = None
            for f in fs:
                inpit = bool(f.inPit or f.inPitLane)
                tt = (f.t - t0) / span_x
                if inpit and start is None:
                    start = tt
                elif not inpit and start is not None:
                    pit_spans.append((start, tt))
                    start = None
            if start is not None:
                pit_spans.append((start, 1.0))

        self.sector_bar.set_segments(segs, pit_spans)
        self._sync_sector_bar()
        # 让 sector 条跟随当前 X 缩放
        self._sync_sector_range()

    # --------------------------------------------------------- mini sector
    def _update_mini_sectors(self, laps: list[Lap], prog: bool) -> None:
        """
        计算并显示 25 段 mini sector 条。

        **只在至少两个有效圈时显示**（用户要求）。一圈的时候没有对照
        对象，mini sector 只是一排同色方块，没有信息量，不如不占地方。

        对照基准取**本次会话最快有效圈**的各段用时 —— 不是历史记录：
        mini 段太细（每段 2~7 s），跨会话的历史值受天气/胎温/赛道路面
        状态影响大，拿它当基准会让几乎所有段都染成黄色，反而看不出东西。
        """
        if self._sess is None:
            self.mini_bar.clear()
            self.mini_bar.setVisible(False)
            return

        m, best = self._mini_context(laps)
        if m is None or best is None:
            # 不足两个有效圈：隐藏
            self.mini_bar.clear()
            self.mini_bar.setVisible(False)
            return

        lap, data = m
        self.mini_bar.setVisible(True)
        self._mini_ref_lap = best

        prog = self._xmode == "progress"
        # 段数据：(ncp_lo, ncp_hi, sector, duration, delta, t_lo, t_hi)
        #
        # 时间轴要 t_lo/t_hi，进度轴用 ncp。**不能拿 ncp 乘圈速当时间**：
        # 实测圣保罗基准圈 ncp=0.75 处真实时刻晚 3.98s（+5.7%），
        # 弯道慢直道快，时间与赛道进度严重非线性（见 mini_sector_bar）。
        deltas = data.deltas()
        segs = [(s.ncp_lo, s.ncp_hi, s.sector, s.duration,
                 (deltas[i] if i < len(deltas) else None),
                 s.t_lo, s.t_hi)
                for i, s in enumerate(data.segments)]
        self.mini_bar.set_axis_mode(
            use_time=not prog,
            full_lo=0.0,
            full_hi=(100.0 if prog else max(1e-6, lap.lap_time_s)))
        self.mini_bar.set_segments(segs)
        self._sync_sector_bar()
        self._sync_sector_range()

    def _on_mini_hover(self, idx: int | None) -> None:
        """鼠标悬停在 mini 段上时，在信息栏显示该段详情。"""
        if idx is None:
            return
        try:
            seg = self.mini_bar._segs[idx]
            lo, hi, sec, dur, delta, t_lo, t_hi = seg
            txt = fmt_segment(idx, dur, delta, sec)
            # 附上该段的赛道位置范围（占全长百分比）
            txt += f"　位置 {lo * 100:.1f}%~{hi * 100:.1f}%"
            if self._mini_ref_lap is not None:
                txt += f"　基准=第{self._mini_ref_lap.index}圈"
            txt += "　·　点击缩放到该段"
            self._info.setText(txt)
        except Exception:
            pass

    def _on_mini_clicked(self, idx: int) -> None:
        """
        点 mini sector 段（2026-12-08 新增，用户要求）。

        - 点某段：曲线缩放到该段，并让赛道图也定位到该段的 ncp 区间
        - 点已选中的段 / 点空白（idx=-1）：还原整圈

        ⚠ 时间轴和进度轴都要能缩（见 `x_span_for_ncp`）：
        时间轴用帧插值，进度轴直接 ncp×100。
        """
        if idx is None or idx < 0:
            self.reset_zoom()
            try:
                self.mini_bar.set_picked(None)
            except Exception:
                pass
            cb = getattr(self, "on_zoom_to_ncp", None)
            if callable(cb):
                cb(None, None, "")          # 通知赛道图还原
            return
        try:
            seg = self.mini_bar._segs[idx]
        except (IndexError, TypeError):
            return
        ncp_lo, ncp_hi, sec, dur, delta, _t_lo, _t_hi = seg
        label = fmt_segment(idx, dur, delta, sec)
        # 同步选中高亮：`_picked` 正常由 mousePressEvent 设，
        # 但外部（自检、快捷键）也可能直接调本方法，这里兜一次，
        # 保证"缩放到哪一段"和"哪一段高亮"永远一致。
        try:
            self.mini_bar.set_picked(idx)
        except Exception:
            pass
        rng = self.x_span_for_ncp(ncp_lo, ncp_hi)
        if rng is None:
            self._info.setText(f"{label}　·　该段没有可用的帧数据")
            return
        if self.zoom_to_range(rng[0], rng[1], label):
            # 赛道图联动：传 ncp 区间，主窗口转给 TrackPanel
            cb = getattr(self, "on_zoom_to_ncp", None)
            if callable(cb):
                try:
                    cb(float(ncp_lo), float(ncp_hi), label)
                except Exception:
                    pass

    def zoom_to_corner(self, corner, label: str = "") -> bool:
        """
        曲线缩放到某个弯（2026-12-08 新增，弯道表点击用）。

        `corner` 是 `core.corners.Corner`；用它的 ncp 区间换算到当前 X 轴。
        返回是否成功（没有帧数据 / 区间落在本圈之外时返回 False，
        调用方可以据此不改赛道图，避免两边状态不一致）。
        """
        try:
            lo, hi = float(corner.ncp_start), float(corner.ncp_end)
        except Exception:
            return False
        if not label:
            try:
                label = (f"T{corner.index} · {corner.grade_name} · "
                         f"R{corner.radius_min:.0f}m")
            except Exception:
                label = ""
        rng = self.x_span_for_ncp(lo, hi)
        if rng is None:
            return False
        return self.zoom_to_range(rng[0], rng[1], label)

    def _mini_valid_laps(self, laps: list[Lap] | None = None) -> list[Lap]:
        """
        有效圈（圈速 > 5s 且 valid + 通过完整性校验）：mini sector 的生效条件。

        **跨文件对比时**（`self._cross_valid` 非空）返回的是**同一赛道布局
        下所有文件的有效圈**，不只是当前文件的。原因：起终点不重合的赛道
        （纽北 touristenfahrten 等）一次采集只跑完一圈，单文件永远只有
        1 个有效圈，mini sector 永远不显示 —— 而那正是最需要分段对照的场景。
        """
        if self._cross_valid:
            return list(self._cross_valid)
        src = laps if laps is not None else self._laps
        out = []
        for l in src:
            if not l.valid or l.lap_time_s <= 5:
                continue
            if self._sess is not None and l.integrity(self._sess.track_length):
                continue
            out.append(l)
        return out

    def set_cross_valid_laps(self, laps: list[Lap]) -> None:
        """
        设置跨文件的"同赛道布局有效圈"集合（主窗口调用）。

        传空列表表示关掉跨文件模式，回到"只看当前会话"的判据。
        `_mini_valid_laps` 会优先用它 —— 这样 mini sector 的触发条件
        就从"单次记录 ≥2 个有效圈"变成"该赛道布局累计 ≥2 个有效圈"。
        """
        self._cross_valid = list(laps or [])

    def _mini_context(self, laps: list[Lap]):
        """
        组装 mini sector 数据：返回 ((当前圈, MiniSectorSet), 基准圈) 或 (None, None)。

        基准 = 有效圈里最快的；当前圈 = 正在显示的那圈
        （solo 优先 → 最快圈 → 第一圈），与 sector 条的选择逻辑一致。
        """
        from core.mini_sector import N_MINI, build, reference_from

        if not laps:
            return None, None
        valid = self._mini_valid_laps(laps)
        # 至少两个有效圈才生效（跨文件时可来自不同文件）
        if len(valid) < 2:
            return None, None

        track = (self._sess.static.track or "") if self._sess else ""
        best = min(valid, key=lambda l: l.lap_time_s)
        best_set = build(best, N_MINI, track=track)
        if best_set is None:
            return None, None
        ref = reference_from(best_set)

        cur = None
        if self._solo in laps:
            cur = self._solo
        elif self._best in laps:
            cur = self._best
        else:
            cur = laps[0]
        if cur is None:
            return None, None

        data = build(cur, N_MINI, ref=ref, track=track)
        if data is None:
            return None, None
        return (cur, data), best

    # --------------------------------------------------------- 绘制
    def restyle(self) -> None:
        """
        主题切换后重绘（保留当前数据与缩放/聚焦状态）。

        **必须重绘**而不是只改样式：pyqtgraph 的坐标轴笔、标题颜色、
        网格透明度、曲线填充色都是建轴/画图时**写死**在 PlotItem 上的，
        外面 `setStyleSheet` 管不到它们。只改 QSS 会得到"白窗口 + 黑图"。

        沿用 `draw()` 的完整重绘路径（它会重建 axes），数据本身没变
        所以视觉结果与切换前一致，只换了配色。
        """
        self._info.setObjectName("PlotHint")
        self._info.setStyleSheet("")       # 让 QSS 接管
        refresh_pg_config()
        apply_plot_theme(self.glw)         # 画布背景是创建时快照，必须显式刷
        if self._sess is not None:
            self.draw(self._sess, self._laps, self._best)
        else:
            self._build_axes()
        apply_plot_theme(self.glw)         # _build_axes 里 glw.clear() 会重置
        self.update()

    def draw(self, sess: Session, laps: list[Lap],
             best: Lap | None = None) -> None:
        self._sess = sess
        self._laps = laps
        if best is not None:
            self._best = best if best in laps else None
        elif len(laps) > 1:
            cand = [l for l in laps if l.valid and l.lap_time_s > 5]
            self._best = min(cand, key=lambda l: l.lap_time_s) if cand else laps[0]
        else:
            self._best = None

        self._build_axes()
        b = self._boxes
        prog = self._xmode == "progress"

        if not sess.is_hybrid:
            has_ers = False
        elif not laps:
            has_ers = True
        else:
            has_ers = any((f.ersCharge > 0.001 or f.ersCharging)
                          for l in laps for f in l.frames)

        shown = [self._solo] if (self._solo in laps) else laps
        self._kw_range = 0.0
        self._rec_levels: set[tuple[int, ...]] = set()
        for lap in shown:
            self._draw_lap(lap, laps.index(lap), prog)

        if not has_ers:
            b["ers"].pi.setTitle("电量 —— 该车无 ERS/KERS 数据",
                                 color=C["text_dim"], size="9pt")
            b["ers"].freeze_y(0, 1)
            b["ers"].pi.getAxis("left").setStyle(showValues=False)
            b["pwr"].pi.setTitle("ERS 档位 / 放电功率 —— 无数据",
                                 color=C["text_dim"], size="9pt")
            b["pwr"].freeze_y(0, 1)
            b["pwr"].pi.getAxis("left").setStyle(showValues=False)
            if b["pwr"].right:
                b["pwr"].right.pi.getAxis("right").setStyle(showValues=False)
        else:
            b["ers"].freeze_y(-3, 105)
            lvmax = max((max(f.ersPowerLevel, f.ersRecoveryLevel)
                         for l in laps for f in l.frames), default=0)
            top = max(3, lvmax + 1)
            b["pwr"].freeze_y(-0.5, top + 0.5)
            kwr = max(50.0, self._kw_range * 1.15)
            b["pwr"].freeze_y(-kwr, kwr, right=True)

        # 踏板轴固定 0..100：数据永远是百分比，不需要 autoRange
        b["pedal"].freeze_y(-3, 108)

        if prog:
            x_tmax = 100.0
            b["pedal"].freeze_x(0, x_tmax)
        else:
            # ⚠ 基准要取**实际显示的那些圈**，不是入参 `laps` 全量
            # （2026-12-05 修）：solo（只看单圈）时 `shown` 只有 1 圈，
            # 若仍按全量 `laps` 的最大圈速设 X 轴和限幅，会出现
            # "可见范围 70.71s、但 limits.xRange 是 74.50s"——
            # 1x 等于没铺满、10x 夹出 9.49x（`check_axis_align_zoom` 抓到）。
            x_base = shown if shown else laps
            tmax = max((l.lap_time_s for l in x_base), default=1.0)
            x_tmax = max(1.0, tmax * 1.015)
            b["pedal"].freeze_x(0, x_tmax)

        # 滚轮/拖拽缩放限制在 1x~10x（用户要求）。
        #
        # ⚠ **用刚算出的目标值，不要回头读 `viewRange()`**（2026-12-05 修回归）
        # ------------------------------------------------------------------
        # `setXRange()` 之后 `viewRange()` 不一定立刻反映新值（尤其走 XLink
        # 联动时）。原来这里写 `xlo, xhi = b["pedal"].vb.viewRange()[0]`，
        # 实测读到的仍是**上一个文件**的范围：切到 504 s 的长圈后，
        # 这里读到 1.015 → `limit_zoom` 把 xLimits 设成 [0, 1.015]
        # → 新范围被自己的 limits 夹死，曲线只剩一条 0~1 秒的竖线
        # （用户报"旧数据曲线显示不出来"）。
        #
        # 现在直接用上面算好的 `x_tmax`，不再回读。
        #
        # 另外**只给 pedal 设 limits**：四行 XLink 到 pedal，可见范围自动
        # 同步；但 `xLimits` 各自独立，逐行都设时后设的会在 linkedXChanged
        # 里按自己的旧 limits 反向覆盖。
        b["pedal"].limit_zoom(0.0, x_tmax, 1.0, self.MAX_ZOOM)
        # ⚠ 重绘会把 X 范围重置成整圈（freeze_x / limit_zoom 都设了范围），
        # 所以**手动缩放状态必须一起清掉**（2026-12-08）：
        # 否则切圈/切主题后界面显示整圈，但「还原缩放」按钮还挂着，
        # 点它等于什么都不做，用户会以为按钮坏了。
        # 这是"重绘即重置缩放"的设计选择 —— 切了圈之后原来那个弯的
        # 时刻位置也变了，保留缩放反而对不上。
        self._zoomed_manual = False
        btn = getattr(self, "btn_reset_zoom", None)
        if btn is not None:
            btn.setVisible(False)
        # mini 段的选中高亮同样要清：它标记的是"当前缩放对应的那一段"，
        # 缩放没了高亮还留着，会让人以为曲线还停在那一段（2026-12-08）。
        try:
            if self.mini_bar.picked is not None:
                self.mini_bar.set_picked(None)
        except Exception:
            pass
        for key in ("gear", "ers", "pwr"):
            try:
                b[key].vb.setLimits()      # 联动轴清空旧限制，只跟随
            except Exception:
                pass
            try:
                b[key].vb.setMouseEnabled(x=True, y=False)
            except Exception:
                pass

        if laps:
            vmax = max((max((f.kmh for f in l.frames), default=0)
                        for l in laps), default=0)
            b["gear"].freeze_y(0, max(60, vmax * 1.08), right=True)
            gmax = max((max((f.gear for f in l.frames), default=0)
                        for l in laps), default=8)
            b["gear"].freeze_y(-0.5, max(4, min(12, gmax + 1)) + 0.5)

        # 回收档标注：挂在 ERS 档位图的标题里，不占绘图区
        if self._rec_levels and has_ers:
            lv = sorted(self._rec_levels)[0]
            b["pwr"].pi.setTitle(
                f"ERS 档位（青） / 放电功率（红=放电 橙=充电）"
                f"    回收档 {','.join(str(v) for v in lv)}",
                color=C["text_dim"], size="9pt")

        self._build_legend()
        self._update_sectors(laps, prog)
        self._update_mini_sectors(laps, prog)
        # 弯道底纹：必须在曲线画完之后（否则会被 clear_items 清掉），
        # 且要在 _apply_focus 之后（聚焦时只显示一行，多画的 region
        # 挂在隐藏的 vb 上不影响，但清/建要成对，所以放最后统一做）
        self._apply_corner_shade()

        # ⚠ 再延迟对齐一次。
        #
        # draw() 里调 _sync_sector_bar 时，`glw` 的布局还没结算完
        # （PlotItem 刚重建、Y 轴标签宽度刚变），读到的 ViewBox 位置是
        # 旧值。实测切换"赛道进度/圈内时间"后条形偏移 +11/+52 px，
        # 而且一直不恢复 —— 因为切模式只触发重绘、没有 Resize 事件，
        # eventFilter 那条补偿路径不生效。
        #
        # 用 singleShot(0) 把对齐推到本轮事件处理之后，此时布局已稳。
        QTimer.singleShot(0, self._sync_sector_bar)
        QTimer.singleShot(0, self._sync_sector_range)

        if not laps:
            _empty_hint(self)
        else:
            _hide_hint(self)

    def _draw_lap(self, lap: Lap, k: int, prog: bool) -> None:
        fs = lap.frames
        if len(fs) < 2:
            return
        b = self._boxes
        single = len(self._laps) == 1
        is_best = (not single) and (lap is self._best)
        color = LAP_COLORS[k % len(LAP_COLORS)]
        # 聚焦单图时线条加粗、非最快圈也提亮：放大后画面更空旷，
        # 原来是 lw=0.9/alpha=0.30，9 圈叠加时淡到几乎看不见（实测截图为证）
        zoomed = self._focus is not None
        if single:
            lw, alpha = (1.6, 1.0) if zoomed else (1.25, 1.0)
        elif is_best:
            lw, alpha = (2.2, 1.0) if zoomed else (1.7, 1.0)
        else:
            lw, alpha = (1.3, 0.55) if zoomed else (0.9, 0.30)
        hi = single or is_best

        maxj = self._sess.static.ersMaxJ if self._sess else 0.0
        if maxj <= 0:
            maxj = 4e6

        if prog:
            d = interp_at_progress(lap, 600)
            if not d:
                return
            t = d["ncp"] * 100
            gas, brk = d["gas"], d["brake"]
            gear, kmh, chg = d["gear"], d["kmh"], d["ers"]
            plc = d.get("ers_pwr_lv", np.zeros_like(t))
            rlc = d.get("ers_rec_lv", np.zeros_like(t))
            kw = None
            pit = None
        else:
            t0 = fs[0].t
            t = np.asarray([f.t - t0 for f in fs], dtype=float)
            gas = np.asarray([f.gas * 100 for f in fs], dtype=float)
            brk = np.asarray([f.brake * 100 for f in fs], dtype=float)
            gear = np.asarray([f.gear for f in fs], dtype=float)
            kmh = np.asarray([f.kmh for f in fs], dtype=float)
            chg = np.asarray([f.ersCharge * 100 for f in fs], dtype=float)
            plc = np.asarray([f.ersPowerLevel for f in fs], dtype=float)
            rlc = np.asarray([f.ersRecoveryLevel for f in fs], dtype=float)
            kw = ers_power_kw(fs, maxj)
            pit = np.asarray([1 if f.inPitLane else 0 for f in fs], dtype=float)
            if pit.max() > 0:
                self._shade(t, pit)

        if kw is not None and len(kw) > 2:
            mx = float(np.percentile(np.abs(kw), 95))
            if mx > self._kw_range:
                self._kw_range = mx

        # ---- 油门 / 刹车 ----
        if hi and self._fill_enabled:
            b["pedal"].fill(t, gas, 0, C["gas"], 0.20, z=-10)
            b["pedal"].fill(t, brk, 0, C["brake"], 0.20, z=-10)
        b["pedal"].plot(t, gas, _pen(C["gas"], lw, alpha), z=5)
        b["pedal"].plot(t, brk, _pen(C["brake"], lw, alpha), z=5)

        # ---- 速度（先画，在下层） / 挡位（后画，在上层） ----
        spd_col = C["speed"] if hi else C["speed_dim"]
        svb = b["gear"].rvb
        if hi and svb is not None and self._fill_enabled:
            b["gear"].fill(t, kmh, 0, spd_col, 0.10, vb=svb, z=1)
        if svb is not None:
            b["gear"].plot(t, kmh, _pen(spd_col, lw, alpha), vb=svb, z=2)
        gx, gy = steps_post(t, fill_zero(gear))
        b["gear"].plot(gx, gy, _pen(C["gear_line"], lw * 0.9,
                                    min(1.0, alpha + 0.25)), z=3)

        # ---- 电量 ----
        if chg.max() > 0.5:
            if hi and self._fill_enabled:
                # **基线用 0，与油门/刹车/速度一致**（2026-12-05 修）
                #
                # 原来填到 `min(chg) - 2`，理由是"从 0 填会糊住整块底"。
                # 但那样填充区是「曲线下方到最低电量」，读起来像一条
                # 悬空的带子，和图里其它曲线（都填到 0 轴）不一致，
                # 用户截图指出"色块填充是以最低电量为下界"。
                #
                # 电量轴本来就是 0~105%，从 0 填是有意义的（表示剩余量），
                # 糊的问题靠 alpha 解决即可（fill_mul 已按主题调过）。
                b["ers"].fill(t, chg, 0.0, color, 0.14, z=-10)
            b["ers"].plot(t, chg, _pen(color, lw, alpha), z=5)

        # ---- ERS 档位 ----
        if plc.max() > 0 or rlc.max() > 0:
            px, py = steps_post(t, fill_zero(plc))
            b["pwr"].plot(px, py, _pen(C["ers"], lw * 1.3, alpha), z=5)
            rv = sorted(set(int(v) for v in rlc if v >= 0))
            if rv and len(rv) <= 4:
                # 只在最高一层的圈上加标注，多圈叠加时不会叠出好几行
                self._rec_levels.add(tuple(rv))

        # ---- 放电功率（右轴） ----
        if kw is not None and len(kw) > 2:
            kvb = b["pwr"].rvb
            if kvb is None:
                return
            if hi and self._fill_enabled:
                # 基线是 0：不满足条件的点置 0，填充高度为 0 自然看不见
                b["pwr"].fill(t, np.where(kw > 0, kw, 0.0), 0,
                              C["ers_reg"], 0.22, vb=kvb, z=-10)
                b["pwr"].fill(t, np.where(kw < 0, kw, 0.0), 0,
                              C["ers_out"], 0.22, vb=kvb, z=-10)
            b["pwr"].plot(t, kw, _pen(C["ers_out"] if hi else C["speed_dim"],
                                      lw * 0.8, alpha), vb=kvb, z=5)

    def _shade(self, t: np.ndarray, mask: np.ndarray) -> None:
        spans = []
        start = None
        for i in range(len(mask)):
            if mask[i] and start is None:
                start = t[i]
            elif not mask[i] and start is not None:
                spans.append((start, t[i]))
                start = None
        if start is not None:
            spans.append((start, t[-1]))
        for s, e in spans:
            for key in ("pedal", "gear", "ers"):
                reg = pg.LinearRegionItem(
                    values=(s, e), movable=False,
                    brush=_brush(C["ers_reg"], 0.09), pen=pg.mkPen(None))
                reg.setZValue(-50)
                self._boxes[key].add(self._boxes[key].vb, reg)

    # --------------------------------------------------------- 弯道底纹
    # 弯区间的分级色 —— 与 TrackPanel.CORNER_COLORS 同一套口径，
    # 这样"赛道图上哪个颜色"和"曲线上哪块底纹"能对上号。
    CORNER_SHADE = {
        "hairpin": "#ff3b30",     # 红
        "slow": "#ff9500",        # 橙
        "medium": "#ffcc00",      # 黄
        "fast": "#34c759",        # 绿
        "sweeper": "#5ac8fa",     # 浅蓝
    }

    def set_corners(self, corners) -> None:
        """
        注入当前赛道的弯道（由主窗口从 `corners_for_session()` 拿到）。

        空列表 = 该赛道没有 AI 线（60 个赛道里 59 个有），
        此时不打底纹，也不报错 —— 界面上只是没有色块。
        """
        self._corners = list(corners or [])

    def set_corner_shade(self, on: bool) -> None:
        """弯道底纹开关（用户勾选）。"""
        on = bool(on)
        if on == self._shade_corners:
            return
        self._shade_corners = on
        if self._sess is not None and self._laps:
            self.draw(self._sess, self._laps, self._best)
        else:
            self._apply_corner_shade()

    def _corner_spans(self, lap: Lap, prog: bool
                      ) -> list[tuple[float, float, str]]:
        """
        把弯道的 ncp 区间换算成 X 轴上的 (x0, x1, grade) 列表。

        ⚠ 两个坑
        --------
        ① **圈首不一定在 ncp=0**（2026-12-04 摩纳哥实测 0.9985）。
           弯的 ncp 是 AI 线的绝对进度 0..1，而当前这圈数据的展开进度
           可能是 0.9985~1.9985。直接拿弯的 0.5 去插值会落到数据范围外。
           做法：给弯的 ncp 试加整数偏移（0 / ±1），取落在数据范围内的那个。

        ② **时间轴要用帧插值，不能按比例换算**。
           X 轴是"圈内时间"，弯在哪个时刻取决于车速 —— 直道和弯道的
           时间/进度比例完全不同，按比例换算会把底纹整体错位。
        """
        if lap is None or len(lap.frames) < 3:
            return []
        fs = lap.frames
        ncp = np.asarray([f.ncp for f in fs], dtype=float)
        t = np.asarray([f.t - fs[0].t for f in fs], dtype=float)

        # 展开回绕（与 core/session._unroll_ncp 同口径：后值比前值小 0.5 以上算回绕）
        base = 0.0
        xs = np.empty_like(ncp)
        prev = ncp[0]
        xs[0] = ncp[0]
        for i in range(1, len(ncp)):
            if ncp[i] < prev - 0.5:
                base += 1.0
            xs[i] = base + ncp[i]
            prev = ncp[i]
        # 去掉重复 x（停车时 ncp 不变），否则 np.interp 会取到首值
        keep = np.concatenate(([True], np.diff(xs) > 1e-9))
        xs, t = xs[keep], t[keep]
        if len(xs) < 3:
            return []
        lo, hi = float(xs[0]), float(xs[-1])

        out: list[tuple[float, float, str]] = []
        for c in self._corners:
            a, b = float(c.ncp_start), float(c.ncp_end)
            if b <= a:
                continue
            # 选偏移量，让区间落进数据范围
            pick = None
            for off in (0, -1, 1, -2, 2):
                if lo - 1e-9 <= a + off and b + off <= hi + 1e-9:
                    pick = off
                    break
            if pick is None:
                continue
            a2, b2 = a + pick, b + pick
            if prog:
                # 进度轴：X 就是 ncp×100（与 _draw_lap 的口径一致）
                x0, x1 = a2 * 100.0, b2 * 100.0
            else:
                x0 = float(np.interp(a2, xs, t))
                x1 = float(np.interp(b2, xs, t))
            if x1 <= x0:
                continue
            out.append((x0, x1, c.grade))
        return out

    def _clear_corner_shade(self) -> None:
        """移除上一轮弯道底纹（QGraphicsPathItem，2026-12-26 改轻量实现）。"""
        for ent in getattr(self, "_corner_regions", []):
            try:
                key, item = ent
            except Exception:
                continue
            box = self._boxes.get(key)
            if box is None:
                continue
            try:
                box.vb.removeItem(item)
            except Exception:
                pass
            try:
                box._items = [(vb, it) for (vb, it) in box._items
                              if it is not item]
            except Exception:
                pass
        self._corner_regions = []

    def _apply_corner_shade(self) -> None:
        """四联图弯道底纹（2026-12-26 重写：轻量 QGraphicsPathItem）。

        原实现每个 (弯 × 4 行) 都建一个 pg.LinearRegionItem（内部 2 条
        InfiniteLine + 几十个信号连接）—— pikes peak 108 个弯 = 432 个
        region / 864 条 InfiniteLine，每次 draw 重建/拆除各一次（实测
        pikes 单次 0.44s；跨文件+双圈文件一次加载触发 2~4 次 draw 时
        光底纹就 1.6s，且大量 QGraphicsItem 在真实窗口里反复触发
        itemChange/信号，是打开该目录卡顿甚至卡死的主因之一）。
        现在每个 (行 × 弯道分级色) 合成**一个 QGraphicsPathItem**（多个矩形
        子路径），最多 4 行 × 5 色 = 20 个图元，不再创建 LinearRegionItem /
        InfiniteLine。Y 范围取当前 ViewBox 可见范围上下留 5% 余量：draw()
        末尾调用时 Y 范围已由 freeze_y 定死，X 缩放/平移/聚焦时数据坐标
        自动跟着变，无需重建。
        """
        self._clear_corner_shade()
        if not self._shade_corners or not self._corners:
            return
        lap = self._solo or self._best or (
            self._laps[0] if self._laps else None)
        if lap is None:
            return
        prog = self._xmode == "progress"
        try:
            spans = self._corner_spans(lap, prog)
        except Exception:
            return
        if not spans:
            return
        by_grade: dict[str, list[tuple[float, float]]] = {}
        for x0, x1, grade in spans:
            by_grade.setdefault(grade, []).append((x0, x1))
        for key in ("pedal", "gear", "ers", "pwr"):
            box = self._boxes.get(key)
            if box is None:
                continue
            try:
                y0, y1 = box.vb.viewRange()[1]
            except Exception:
                y0, y1 = 0.0, 1.0
            if not (y1 > y0):
                y0, y1 = 0.0, 1.0
            pad = (y1 - y0) * 0.05
            y_top, y_h = y0 - pad, (y1 - y0) + 2.0 * pad
            for grade, ranges in by_grade.items():
                col = self.CORNER_SHADE.get(grade, "#ffcc00")
                path = QPainterPath()
                for x0, x1 in ranges:
                    w = max(1e-9, float(x1) - float(x0))
                    path.addRect(QRectF(float(x0), float(y_top),
                                        float(w), float(y_h)))
                item = QGraphicsPathItem(path)
                item.setBrush(_brush(col, 0.07))
                item.setPen(pg.mkPen(None))
                item.setZValue(-60)
                box.add(box.vb, item)
                self._corner_regions.append((key, item))

    # --------------------------------------------------------- 图例
    def _build_legend(self) -> None:
        while self._legend_bar.count():
            it = self._legend_bar.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

        laps = self._laps
        if len(laps) < 2:
            self._legend_host.setVisible(False)
            return
        self._legend_host.setVisible(True)

        order = sorted(range(len(laps)),
                       key=lambda i: (laps[i] is not self._best, i))
        for k in order:
            lap = laps[k]
            best_tag = "★ " if lap is self._best else ""
            text = f"{best_tag}第{lap.index}圈 {fmt_laptime(lap.lap_time_s)}"
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setChecked(lap is self._solo)
            btn.setCursor(Qt.PointingHandCursor)
            col = LAP_COLORS[k % len(LAP_COLORS)]
            btn.setStyleSheet(
                f"QPushButton{{color:{col};background:{C['panel2']};"
                f"border:1px solid {C['border']};border-radius:3px;"
                f"padding:2px 8px;font-family:'{UI_FONT}';font-size:8pt;}}"
                f"QPushButton:hover{{border-color:{col};}}"
                f"QPushButton:checked{{background:{col};color:#0d1015;"
                f"font-weight:bold;}}")
            btn.clicked.connect(lambda _=False, l=lap: self._toggle_solo(l))
            self._legend_bar.addWidget(btn)
        self._legend_bar.addStretch(1)

    def _toggle_solo(self, lap: Lap) -> None:
        self._solo = None if self._solo is lap else lap
        if self._sess is not None:
            self.draw(self._sess, self._laps, self._best)

    def solo(self, lap: Lap | None) -> None:
        self._solo = lap
        if self._sess is not None:
            self.draw(self._sess, self._laps, self._best)

    # --------------------------------------------------------- 交互
    def _on_move(self, pos) -> None:
        if not self._laps:
            return
        x = None
        for key in ("pedal", "gear", "ers", "pwr"):
            box = self._boxes[key]
            if not box.pi.isVisible():
                continue
            pi = box.pi
            if pi.vb.sceneBoundingRect().contains(pos):
                x = pi.vb.mapSceneToView(pos).x()
                break
        if x is None:
            return
        for vl in self._vlines:
            vl.setPos(x)

        parts = []
        prog = self._xmode == "progress"
        for lap in self._laps:
            fs = lap.frames
            if len(fs) < 2:
                continue
            if prog:
                d = interp_at_progress(lap, 600)
                if not d:
                    continue
                i = int(np.argmin(np.abs(d["ncp"] * 100 - x)))
                parts.append(
                    f"第{lap.index}圈 {x:.1f}% | {d['kmh'][i]:.0f}km/h "
                    f"{gear_text(d['gear'][i])}挡 "
                    f"油门{d['gas'][i]:.0f}% 刹车{d['brake'][i]:.0f}% "
                    f"用时{d['t'][i]:.2f}s")
            else:
                t0 = fs[0].t
                i = min(range(len(fs)), key=lambda j: abs((fs[j].t - t0) - x))
                f = fs[i]
                seg = (f"第{lap.index}圈 {x:.2f}s | {f.kmh:.0f}km/h "
                       f"{gear_text(f.gear)}挡 "
                       f"油门{f.gas*100:.0f}% 刹车{f.brake*100:.0f}%")
                if f.ersCharge > 0.001:
                    seg += f" 电量{f.ersCharge*100:.1f}%"
                if f.inPitLane:
                    seg += " [维修区]"
                parts.append(seg)
        self._info.setText("    ".join(parts) if parts else "")


# ==================================================================== 轮胎

class TyrePanel(QWidget):
    """六联图：胎温内/中/外、胎芯温度、胎压、磨损。"""

    MAX_ZOOM = 10.0       # X 轴最大放大倍数，与 PlotPanel 一致
    MIN_ZOOM = 1.0

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(2)

        self.glw = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw)
        self.glw.ci.layout.setHorizontalSpacing(14)
        self.glw.ci.layout.setVerticalSpacing(8)
        lay.addWidget(self.glw, 1)

        self._info = QLabel("")
        self._info.setStyleSheet(f"color:{C['text_dim']};font-size:8pt;")
        lay.addWidget(self._info)

        self._boxes: list[_PlotBox] = []
        self._focus: int | None = None
        self._hidden: set[int] = set()   # 设置页隐藏的子图下标（2026-12-19）
        self._empty = None
        self.draw(None, [])
        self.glw.scene().sigMouseClicked.connect(self._on_click)
        self._titles = ["胎温 内侧", "胎温 中部", "胎温 外侧",
                        "胎芯温度", "胎压", "磨损 %"]

    # --------------------------------------------------------- 聚焦单图
    def _on_click(self, ev) -> None:
        """点击某张图 → 放大它；再点同一张 → 还原 2×3 网格。"""
        if not self._boxes or not self._info.isVisible():
            return
        if _is_double_click(ev):
            return
        idx = None
        for i, box in enumerate(self._boxes):
            if box.pi.isVisible() and \
                    box.pi.vb.sceneBoundingRect().contains(ev.scenePos()):
                idx = i
                break
        if idx is None:
            return
        self.set_focus(None if self._focus == idx else idx)

    def set_focus(self, idx: int | None) -> None:
        self._focus = idx if (idx is not None and 0 <= idx < len(self._boxes)) \
            else None
        if self._focus in getattr(self, "_hidden", set()):
            self._focus = None
        self._apply_focus()

    def set_hidden_items(self, keys) -> None:
        """设置页：隐藏指定子图（keys 为下标字符串 '0'..'5'，或 int）。"""
        out: set[int] = set()
        for k in keys or ():
            try:
                i = int(k)
            except (TypeError, ValueError):
                continue
            if 0 <= i < len(self._boxes):
                out.add(i)
        if out == getattr(self, "_hidden", set()):
            return
        self._hidden = out
        if self._focus in out:
            self._focus = None
        self._apply_focus()
        if getattr(self, "_sess", None) is not None and getattr(self, "_laps", None):
            try:
                self.draw(self._sess, self._laps)
            except Exception:
                pass

    def _apply_focus(self) -> None:
        if not self._boxes:
            return
        f = self._focus
        hidden = getattr(self, "_hidden", set())
        if f in hidden:
            f = None
        visible = ({f} if f is not None
                   else set(range(len(self._boxes))) - hidden)
        if not visible:
            visible = set(range(len(self._boxes)))   # 兜底
        MAXH = 16777215           # QWIDGETSIZE_MAX
        MAXW = 16777215
        try:
            lay = self.glw.ci.layout
            for i, box in enumerate(self._boxes):
                box.set_shown(i in visible)
            # 行/列只要还有一张可见的图就保留（共享列/行，不能在循环里逐项设）
            rows = {i // 2 for i in visible}
            cols = {i % 2 for i in visible}
            for r in (0, 1, 2):
                lay.setRowMaximumHeight(r, MAXH if r in rows else 0)
                lay.setRowStretchFactor(r, 100 if r in rows else 0)
            for c in (0, 1):
                lay.setColumnMaximumWidth(c, MAXW if c in cols else 0)
                lay.setColumnStretchFactor(c, 100 if c in cols else 0)
        except Exception:
            pass
        if f is not None:
            # 放大的图 X 轴要重新铺满：否则仍是原来窄列的 X 范围，
            # 曲线挤在左边一条（实测踩到）
            try:
                self._boxes[f].vb.autoRange()
                b = self._boxes[f]
                xr = b.vb.viewRange()[0]
                b.freeze_x(xr[0], xr[1])
            except Exception:
                pass
            self._info.setText(f"已放大：{self._titles[f]}　·　再点一下还原网格")

    def _build_axes(self, rebuild: bool = False) -> None:
        """建/复用六联图坐标轴（2026-12-26：复用 PlotItem/ViewBox）。

        原实现每次 draw 都 `glw.clear()` 重建 6 个 PlotItem + 清空 scene
        （实测 0.44s/次，一次打开还重复调用 2~4 次），且大量图元反复创建/销毁。
        现在首次建好后只 `clear_items()` 清曲线并重设样式/标题，与主曲线
        `PlotPanel._build_axes(rebuild=False)` 同一策略。
        """
        titles = ["胎温 内侧", "胎温 中部", "胎温 外侧",
                  "胎芯温度", "胎压", "磨损 %"]
        units = ["℃", "", "℃", "℃", "psi", ""]
        have = bool(self._boxes) and not rebuild
        if have:
            for box in self._boxes:
                box.clear_items()
        else:
            for box in self._boxes:
                box.clear()
            self.glw.clear()
            self._boxes = []
            first = None
            for i in range(6):
                row, col = divmod(i, 2)
                box = _PlotBox(self.glw, row, col)
                if first is None:
                    first = box
                else:
                    box.pi.setXLink(first.pi)
                self._boxes.append(box)
            for r in range(3):
                self.glw.ci.layout.setRowStretchFactor(r, 100)
        first = self._boxes[0]
        for i, (box, title, unit) in enumerate(zip(self._boxes, titles, units)):
            last_row = (i >= 4)
            _style_plot(box.pi, hide_x=not last_row,
                        show_x_label=last_row, xlabel="圈内时间 (s)")
            box.pi.setTitle(title, color=C["text_dim"], size="9pt")
            if unit:
                _set_left_label(box.pi, unit)
        # 重建后重新应用聚焦，否则重绘会退回 2×3 网格
        self._apply_focus()

    def restyle(self) -> None:
        """主题切换后重绘（配色写在 PlotItem 上，QSS 管不到）。"""
        self._info.setObjectName("PlotHint")
        self._info.setStyleSheet("")
        refresh_pg_config()
        apply_plot_theme(self.glw)
        self.draw(getattr(self, "_sess", None), getattr(self, "_laps", []))
        apply_plot_theme(self.glw)
        self.update()

    def draw(self, sess: Session | None, laps: list[Lap]) -> None:
        self._build_axes()
        # 记住数据，供 restyle()（切主题）重绘用
        self._sess, self._laps = sess, laps
        if not sess or not laps:
            _empty_hint(self)
            self._info.setText("")
            return
        _hide_hint(self)

        frames = laps[0].frames
        if not frames:
            return
        t0 = frames[0].t
        t = np.asarray([f.t - t0 for f in frames], dtype=float)

        # 2026-12-26 优化：一次取整列矩阵 (n×4)，替代原来 6 框 × 4 轮 × n 帧
        # 的 getter 调用（20k 帧双圈文件 48 万次 Python 调用 → 6 次列表推导）。
        attrs = ("tyresTempI", "tyresTempM", "tyresTempO",
                 "tyresCoreTemp", "tyresPressure", "tyresWear")
        n = len(frames)
        series: list[list[np.ndarray]] = []
        nan_base = np.full(n, np.nan)
        for box, attr in zip(self._boxes, attrs):
            per_tyre = []
            mat = None
            try:
                mat = np.asarray([getattr(f, attr) for f in frames],
                                 dtype=float)
            except Exception:
                mat = None
            if mat is not None and mat.ndim == 2 and mat.shape[0] == n:
                cols = [mat[:, k] if k < mat.shape[1] else nan_base.copy()
                        for k in range(4)]
            else:
                # 老数据/不规则列：退回逐帧取（保持原语义）
                cols = []
                for k in range(4):
                    v = nan_base.copy()
                    for i, f in enumerate(frames):
                        arr = getattr(f, attr)
                        if len(arr) > k:
                            v[i] = arr[k]
                    cols.append(v)
            for k, v in enumerate(cols):
                per_tyre.append(v)
                if np.all(np.isnan(v)):
                    continue
                box.plot(t, v, _pen(TYRE_COLORS[k], 1.0, 0.9),
                         connect="finite")
            series.append(per_tyre)

        # 每张图的 Y 范围按实际数据定，并锁死（否则 autoRange 会来回变）
        for box, per_tyre in zip(self._boxes, series):
            vals = np.concatenate([v[np.isfinite(v)] for v in per_tyre]) \
                if any(np.isfinite(v).any() for v in per_tyre) else np.array([])
            if len(vals) == 0:
                continue
            lo, hi = float(np.min(vals)), float(np.max(vals))
            if hi - lo < 1e-6:
                lo, hi = lo - 1.0, hi + 1.0
            pad = (hi - lo) * 0.08
            box.freeze_y(lo - pad, hi + pad)

        # 胎压从 0 起更直观
        pres = np.concatenate([v[np.isfinite(v)] for v in series[4]]) \
            if any(np.isfinite(v).any() for v in series[4]) else np.array([])
        if len(pres):
            self._boxes[4].freeze_y(0, float(np.max(pres)) * 1.15)
        # 磨损固定到 100 顶部，才看得出下降趋势
        wear = np.concatenate([v[np.isfinite(v)] for v in series[5]]) \
            if any(np.isfinite(v).any() for v in series[5]) else np.array([])
        if len(wear):
            self._boxes[5].freeze_y(max(0.0, float(np.min(wear)) - 5), 101)

        self._boxes[0].freeze_x(0, float(t[-1]) if len(t) else 1.0)

        # 六张图缩放限制在 1x~10x（与主曲线一致）
        tmax = float(t[-1]) if len(t) else 1.0
        for b in self._boxes:
            b.limit_zoom(0.0, tmax, 1.0, self.MAX_ZOOM)

        # 四轮图例
        cols = "　".join(
            f"<span style='color:{TYRE_COLORS[k]}'>{TYRE_NAMES[k]}</span>"
            for k in range(4))
        self._info.setText(
            f"<span style='color:{C['text_dim']}'>四轮：</span> {cols}"
            f"　<span style='color:{C['text_dim']}'>"
            f"（第{laps[0].index}圈，{len(frames)} 帧）</span>"
            f"　<span style='color:{C['text_dim']}'>双击任意图放大</span>")
        self._info.setTextFormat(Qt.RichText)


# ==================================================================== G-G

class GGPanel(QWidget):
    """G-G 图：横向 vs 纵向加速度散点（速度着色）+ 加速度时序。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 2)
        lay.setSpacing(2)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.glw_gg = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw_gg)
        row.addWidget(self.glw_gg, 125)
        self.cbar = _ColorBar("km/h")
        row.addWidget(self.cbar, 0)
        self.glw_t = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw_t)
        row.addWidget(self.glw_t, 100)
        lay.addLayout(row, 1)

        self._info = QLabel("")
        self._info.setStyleSheet(f"color:{C['text_dim']};font-size:8pt;")
        lay.addWidget(self._info)

        self._empty = None
        self._pi = None
        self._pt = None
        self._focus: int | None = None      # 0=G-G 图, 1=加速度时序
        self._hidden: set[str] = set()      # 设置页隐藏：'gg' / 'time'（2026-12-19）
        self._gg_lim = 0.0                  # G-G 图当前的范围半径（g）
        self._refitting = False             # _refit_gg 防重入
        self.draw(None, [])
        self.glw_gg.scene().sigMouseClicked.connect(
            lambda ev: self._on_click(0, ev))
        self.glw_t.scene().sigMouseClicked.connect(
            lambda ev: self._on_click(1, ev))

    # --------------------------------------------------------- 聚焦单图
    def _on_click(self, which: int, ev) -> None:
        """点击左/右任意一张图 → 放大它；再点一次 → 还原左右并排。"""
        if self._pi is None or self._pt is None:
            return
        if _is_double_click(ev):
            return
        self.set_focus(None if self._focus == which else which)

    def set_focus(self, which: int | None) -> None:
        self._focus = which if which in (0, 1) else None
        if (self._focus == 0 and "gg" in getattr(self, "_hidden", set())) or \
                (self._focus == 1 and "time" in getattr(self, "_hidden", set())):
            self._focus = None
        self._apply_focus()

    def set_hidden_items(self, keys) -> None:
        """设置页：隐藏 G-G 图（'gg'）或加速度时序（'time'）。"""
        ks = {k for k in (keys or ()) if k in ("gg", "time")}
        if ks == getattr(self, "_hidden", set()):
            return
        self._hidden = ks
        if (self._focus == 0 and "gg" in ks) or \
                (self._focus == 1 and "time" in ks):
            self._focus = None
        self._apply_focus()

    def _apply_focus(self) -> None:
        if self._pi is None or self._pt is None:
            return
        f = self._focus
        hidden = getattr(self, "_hidden", set())
        if (f == 0 and "gg" in hidden) or (f == 1 and "time" in hidden):
            f = None
            self._focus = None
        # 0 → 只看 G-G 图，1 → 只看时序，None → 左右并排（再排除被隐藏的）
        show_gg = ("gg" not in hidden) and (f in (None, 0))
        show_t = ("time" not in hidden) and (f in (None, 1))
        if not show_gg and not show_t:
            show_gg = show_t = True          # 兜底：都隐藏时全显
        self.glw_gg.setVisible(show_gg)
        self.cbar.setVisible(show_gg)
        self.glw_t.setVisible(show_t)
        if f is not None:
            self._info.setText(
                f"已放大：{'G-G 图' if f == 0 else '加速度时序'}"
                f"　·　再点一下还原左右并排")
        # G-G 图锁了纵横比，窗格尺寸一变（放大/还原）范围就被重算，
        # 圆环会缩成一小团。这里按当前窗格重新定一次 ±lim。
        if show_gg:
            self._refit_gg()

    def _refit_gg(self) -> None:
        """
        重新设置 G-G 图范围，保住纵横比锁定。

        ⚠ 两个坑都实测踩过：

        ① 不要在绘制路径里调 `vb.boundingRect()`：它会触发 sizeHint →
           axis.boundingRect → linkedView.boundingRect 递归，而 _refit_gg
           又可能被这些路径间接调到 → 栈溢出刷屏
           （"Internal C++ object (ViewBox) already deleted"）。

        ② 不要自己按控件尺寸算 ratio 去扩展 X：`setAspectLocked(True)`
           本身就会按窗格比例扩展较窄的一维，手算等于扩两次，
           实测 X 从 ±3 一路扩到 ±10，散点被压成中间一小团。
           正确做法就是先设 ±lim，再锁纵横比，让 pyqtgraph 自己算。
        """
        lim = self._gg_lim
        if lim <= 0 or self._pi is None:
            return
        if self._refitting:
            return
        self._refitting = True
        try:
            vb = self._pi.getViewBox()
            # 顺序不能反：先设范围，再锁纵横比并关掉自动缩放
            vb.setRange(xRange=(-lim, lim), yRange=(-lim, lim),
                        padding=0, disableAutoRange=True)
            vb.setAspectLocked(True)
            vb.enableAutoRange(enable=False)
            # G-G 图的范围由 P99 定界 + 纵横比锁定，两个方向都不许用户缩放：
            # 放开的话量程会被滚轮拉飞，参考圆环和散点的比例就失真了
            vb.setMouseEnabled(x=False, y=False)
        except Exception:
            pass
        finally:
            self._refitting = False

    def _build_axes(self) -> None:
        self.glw_gg.clear()
        self.glw_t.clear()
        self._gg_lim = 0.0        # 重建后旧范围作废，draw() 末尾会重新算
        # 同 _PlotBox：构造时就禁菜单，别 addPlot 之后再关（省 ~50ms/个）
        self._pi = pg.PlotItem(menuEnabled=False)
        self.glw_gg.addItem(self._pi, row=0, col=0)
        self._pi.hideButtons()
        _style_plot(self._pi, show_x_label=True, xlabel="横向加速度 (g)")
        _set_left_label(self._pi, "纵向加速度 (g)")
        self._pi.setTitle("G-G 图", color=C["text_dim"], size="9pt")

        self._pt = pg.PlotItem(menuEnabled=False)
        self.glw_t.addItem(self._pt, row=0, col=0)
        self._pt.hideButtons()
        _style_plot(self._pt, show_x_label=True, xlabel="圈内时间 (s)")
        _set_left_label(self._pt, "g")
        self._pt.setTitle("加速度时序", color=C["text_dim"], size="9pt")
        # 重建后重新应用聚焦状态（此时还没数据，_refit_gg 会被 _gg_lim=0 跳过）
        self._apply_focus()

    def restyle(self) -> None:
        """
        主题切换后重绘。

        G-G 页有**两个**画布（`glw_gg` 散点图 + `glw_t` 时序图），两个都要刷
        背景 —— 只刷一个会得到"左黑右白"的半截效果。
        """
        self._info.setObjectName("PlotHint")
        self._info.setStyleSheet("")
        refresh_pg_config()
        for g in (self.glw_gg, self.glw_t):
            apply_plot_theme(g)
        self.draw(getattr(self, "_sess", None), getattr(self, "_laps", []))
        for g in (self.glw_gg, self.glw_t):
            apply_plot_theme(g)
        self.update()

    def draw(self, sess: Session | None, laps: list[Lap]) -> None:
        self._build_axes()
        # 记住数据，供 restyle()（切主题）重绘用
        self._sess, self._laps = sess, laps
        if not sess or not laps:
            _empty_hint(self)
            self._info.setText("")
            return
        _hide_hint(self)

        gx_all, gz_all, spd_all = [], [], []
        for lap in laps:
            fs = lap.frames
            if len(fs) < 3:
                continue
            gx = np.asarray([f.accGx for f in fs], dtype=float)
            gz = np.asarray([f.accGz for f in fs], dtype=float)
            kmh = np.asarray([f.kmh for f in fs], dtype=float)
            gx_all.append(gx)
            gz_all.append(gz)
            spd_all.append(kmh)

        if not gx_all:
            return
        gx_c = np.concatenate(gx_all)
        gz_c = np.concatenate(gz_all)
        spd_c = np.concatenate(spd_all)

        _speed_scatter(self._pi.vb, gx_c, gz_c, spd_c, size=3.4, alpha=0.6)
        self.cbar.set_range(float(np.nanmin(spd_c)), float(np.nanmax(spd_c)))

        # 用 P99 定界：accG 在碰撞/路肩/坡顶有远超物理的尖刺（实测 8.8g）
        mx = max(float(np.percentile(np.abs(gx_c), 99)),
                 float(np.percentile(np.abs(gz_c), 99)))
        lim = max(1.0, float(np.ceil(mx * 10) / 10 + 0.2))
        self._gg_lim = lim
        th = np.linspace(0, 2 * np.pi, 200)
        # 半径间隔 0.5g 一直画到 lim：原来只写死到 3.0g，
        # 一旦 lim > 3（撞车/上路肩的数据很常见）外圈就没有参考环了。
        #
        # ⚠ z 必须高于散点：散点和圆环默认都是 z=0，散点后加到 scene，
        # 会把圆环整条盖住 —— 表现为"参考圆环消失了"（实测踩到）。
        r = 0.5
        while r <= lim + 1e-9:
            self._pi.plot(r * np.cos(th), r * np.sin(th),
                          pen=_pen(C["border"], 0.7, 0.65, Qt.DashLine), z=10)
            r += 0.5
        # 范围交给 _refit_gg()：它按当前窗格宽高比算，放大/还原都保持正圆
        self._refit_gg()

        n_out = int(np.sum((np.abs(gx_c) > lim) | (np.abs(gz_c) > lim)))

        # 右图：第一圈的加速度时序
        fs = laps[0].frames
        if len(fs) > 2:
            t0 = fs[0].t
            t = np.asarray([f.t - t0 for f in fs])
            gx = np.asarray([f.accGx for f in fs])
            gz = np.asarray([f.accGz for f in fs])
            tx, gx_p = _break_time_gaps(t, gx)
            _, gz_p = _break_time_gaps(t, gz)
            self._pt.plot(tx, gx_p, pen=_pen(C["accent"], 0.9),
                          connect="finite")
            self._pt.plot(tx, gz_p, pen=_pen(C["speed"], 0.9),
                          connect="finite")
            self._pt.addLine(y=0, pen=_pen(C["border"], 0.6))
            self._pt.setXRange(0, float(t[-1]) if len(t) else 1.0, padding=0)
            # Y 轴按 P99 定界，避免碰撞尖刺把正常区间压扁
            ym = max(float(np.percentile(np.abs(gx), 99)),
                     float(np.percentile(np.abs(gz), 99)))
            ym = max(0.5, float(np.ceil(ym * 10) / 10 + 0.1))
            self._pt.setYRange(-ym, ym, padding=0)
            # Y 由 P99 定界，不许用户滚轮改（否则量程被拉飞）
            tvb = self._pt.getViewBox()
            tvb.enableAutoRange(axis=pg.ViewBox.YAxis, enable=False)
            tvb.setMouseEnabled(x=True, y=False)

        self._info.setText(
            f"坐标轴按 P99 定界 ±{lim:.1f}g    "
            f"横向 {gx_c.min():.2f} .. {gx_c.max():.2f} g    "
            f"纵向 {gz_c.min():.2f} .. {gz_c.max():.2f} g    "
            f"超出显示范围 {n_out} 点（碰撞/路肩尖刺）"
            f"    时序：青=横向 紫=纵向")


# ==================================================================== 赛道俯视
