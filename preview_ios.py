"""
iOS 风格 GUI 展示版（**只做静态外观，不接任何数据/功能**）。

目的
----
先把新视觉风格画出来给人看，确认后再改真正的界面。
这个文件不导入 `core/`、不读遥测数据，纯 Qt 控件摆版。

iOS 深色模式的几个关键特征（与现有 Windows 深灰风格的区别）
----------------------------------------------------------
1. **纯黑底 + 分层卡片**：`#000000` 底 / `#1c1c1e` 一级卡片 /
   `#2c2c2e` 二级（输入框、分段控件）。Windows 深色是蓝灰系，
   iOS 是中性黑灰，卡片靠"亮度差"而不是"边框"区分。
2. **大圆角**：卡片 12pt、按钮 10pt、输入框 8pt。iOS 从不用直角。
3. **无边框**：靠底色差和圆角分隔，不画 1px 线。
4. **系统色**：蓝 `#0a84ff`（强调/选中）、绿 `#30d158`、红 `#ff453a`、
   橙 `#ff9f0a`、紫 `#bf5af2`、青 `#64d2ff`、灰字 `#8e8e93`。
5. **分段控件（Segmented Control）**：一排并列选项，选中项是凸起的
   深灰圆角块 —— iOS 的 Tab 就是这个形态，不是下方带下划线的标签。
6. **留白更大**：iOS 的行高和内边距比 Windows 桌面应用宽松。

运行
----
    python preview_ios.py

会弹出一个窗口，`--shot 路径` 可直接截图退出。
"""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame,
                               QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

# ---------------------------------------------------------------- iOS 配色
IOS = {
    # 背景层次（靠亮度差分层，不画边框）
    "bg":       "#000000",     # 窗口底
    "card":     "#1c1c1e",     # 一级卡片（顶栏、侧栏、绘图区面板）
    "card2":    "#2c2c2e",     # 二级（输入框、分段控件底座、按钮）
    "card3":    "#3a3a3c",     # 三级（悬停、选中块的边框感）
    # 文字
    "text":     "#ffffff",
    "text2":    "#ebebf5",     # 次级文字（iOS 的 label 用 99% 白）
    "text3":    "#8e8e93",     # 三级 / 说明文字
    # 系统色
    "blue":     "#0a84ff",
    "green":    "#30d158",
    "red":      "#ff453a",
    "orange":   "#ff9f0a",
    "purple":   "#bf5af2",
    "cyan":     "#64d2ff",
    "yellow":   "#ffd60a",
    # 分隔线（iOS 的 hairline 很淡）
    "sep":      "#38383a",
}

# 字体：Windows 上用 Segoe UI（最接近 SF Pro 的系统字体）
UI_FONT = "Segoe UI"
MONO_FONT = "Consolas"

# 圆角（pt）
R_CARD = 12
R_BTN = 10
R_INPUT = 8
R_SEG = 9


def qss() -> str:
    """全局 QSS。iOS 风格的关键：无边框 + 大圆角 + 亮度分层。"""
    return f"""
    QWidget {{
        background:{IOS['bg']};
        color:{IOS['text']};
        font-family:'{UI_FONT}';
        font-size:9pt;
    }}
    QLabel {{ background:transparent; }}

    /* 卡片：靠 #1c1c1e 与纯黑底的亮度差区分，无边框 */
    QFrame#Card {{
        background:{IOS['card']};
        border:none;
        border-radius:{R_CARD}px;
    }}
    QFrame#Card2 {{
        background:{IOS['card2']};
        border:none;
        border-radius:{R_INPUT}px;
    }}

    /* 按钮：iOS 填充按钮（蓝底白字）和次要按钮（灰底白字） */
    QPushButton {{
        background:{IOS['card2']};
        color:{IOS['text']};
        border:none;
        border-radius:{R_BTN}px;
        padding:6px 14px;
        font-size:9pt;
        font-weight:500;
    }}
    QPushButton:hover {{ background:{IOS['card3']}; }}
    QPushButton:pressed {{ background:{IOS['blue']}; color:#ffffff; }}
    QPushButton:disabled {{ color:{IOS['text3']}; background:{IOS['card']}; }}

    QPushButton#Primary {{
        background:{IOS['blue']};
        color:#ffffff;
        font-weight:600;
    }}
    QPushButton#Primary:hover {{ background:#409cff; }}

    /* 输入框 / 下拉：iOS 用略亮的灰，圆角 8 */
    QComboBox {{
        background:{IOS['card2']};
        color:{IOS['text']};
        border:none;
        border-radius:{R_INPUT}px;
        padding:5px 10px;
        font-size:9pt;
        min-height:20px;
    }}
    QComboBox:hover {{ background:{IOS['card3']}; }}
    QComboBox::drop-down {{ border:none; width:18px; }}
    QComboBox QAbstractItemView {{
        background:{IOS['card2']};
        color:{IOS['text']};
        border:none;
        border-radius:{R_INPUT}px;
        padding:4px;
        selection-background-color:{IOS['blue']};
        selection-color:#ffffff;
        outline:none;
    }}

    /* 复选框：iOS 开关式（圆角胶囊）
       ⚠ indicator 尺寸设太大（36x22）会把文字挤掉（实测"跨文件"被裁成"跨"）。
       iOS 的开关样式是「文字在左、开关在右」，用 RightToLeft 布局方向
       把 indicator 翻到右边，同时给文字留足空间。 */
    QCheckBox {{
        color:{IOS['text2']};
        font-size:9pt;
        spacing:8px;
        background:transparent;
        padding:0px 2px;
    }}
    QCheckBox::indicator {{
        width:34px; height:20px;
        border-radius:10px;
        background:{IOS['card3']};
    }}
    QCheckBox::indicator:checked {{
        background:{IOS['green']};
    }}

    /* 表：去掉网格线，靠行底色交替 */
    QTreeWidget {{
        background:{IOS['card']};
        color:{IOS['text']};
        border:none;
        border-radius:{R_CARD}px;
        outline:none;
        font-family:'{MONO_FONT}';
        font-size:9pt;
    }}
    QTreeWidget::item {{ height:28px; padding-left:6px; }}
    QTreeWidget::item:selected {{
        background:{IOS['blue']};
        color:#ffffff;
        border-radius:6px;
    }}
    QHeaderView::section {{
        background:{IOS['card']};
        color:{IOS['text3']};
        border:none;
        padding:6px 4px;
        font-family:'{UI_FONT}';
        font-size:8pt;
        font-weight:600;
    }}

    QMenu {{
        background:{IOS['card2']};
        color:{IOS['text']};
        border:none;
        border-radius:{R_BTN}px;
        padding:4px;
    }}
    QMenu::item {{ padding:6px 20px; font-size:9pt; border-radius:6px; }}
    QMenu::item:selected {{ background:{IOS['blue']}; color:#ffffff; }}

    QScrollBar:vertical {{
        background:transparent; width:8px; margin:2px;
    }}
    QScrollBar::handle:vertical {{
        background:{IOS['card3']};
        border-radius:4px; min-height:24px;
    }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
    QScrollBar:horizontal {{ background:transparent; height:8px; margin:2px; }}
    QScrollBar::handle:horizontal {{
        background:{IOS['card3']}; border-radius:4px; min-width:24px;
    }}
    """


class SegmentControl(QWidget):
    """
    iOS 分段控件（Segmented Control）。

    一排并列的文字选项，选中项是凸起的浅色圆角块。
    这是 iOS 的 Tab 形态 —— 不是下方带下划线的标签栏。
    """

    def __init__(self, items: list[str], current: int = 0,
                 parent=None) -> None:
        super().__init__(parent)
        self._items = items
        self._cur = current
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def set_current(self, i: int) -> None:
        if 0 <= i < len(self._items):
            self._cur = i
            self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        n = len(self._items)
        if n == 0:
            return
        # 底座：一枚深灰胶囊
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(IOS["card2"]))
        p.drawRoundedRect(0, 0, w, h, R_SEG, R_SEG)

        seg_w = w / n
        # 选中块：略亮的灰 + 细边框（iOS 的"凸起"感）
        x = self._cur * seg_w
        p.setBrush(QColor(IOS["card3"]))
        p.setPen(QPen(QColor("#48484a"), 0.5))
        p.drawRoundedRect(int(x) + 2, 2, int(seg_w) - 4, h - 4,
                          R_SEG - 2, R_SEG - 2)

        # 文字
        p.setPen(QColor(IOS["text"]))
        f = QFont(UI_FONT, 9)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        for i, s in enumerate(self._items):
            col = QColor(IOS["text"]) if i == self._cur else QColor(IOS["text3"])
            p.setPen(col)
            rr = int(i * seg_w)
            p.drawText(rr, 0, int(seg_w), h, Qt.AlignCenter, s)
        p.end()


class MiniPlot(QWidget):
    """
    图表占位：画出 iOS 风格的曲线 + 半透明填充。

    纯绘制的示意曲线（正弦叠加），展示版不读遥测数据 ——
    但要有形状，否则看不出配色和圆角是否合适。
    """

    def __init__(self, kind: str = "pedal", title: str = "",
                 parent=None) -> None:
        super().__init__(parent)
        self._kind = kind
        self.setMinimumHeight(150)

    def paintEvent(self, _ev) -> None:
        import math

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        pad_l, pad_r = 8, 8
        pad_t, pad_b = 8, 8
        pw = max(1, w - pad_l - pad_r)
        ph = max(1, h - pad_t - pad_b)

        # 极淡的水平网格（iOS 图表用很淡的参考线）
        p.setPen(QPen(QColor("#2c2c2e"), 1))
        for k in range(1, 4):
            y = pad_t + ph * k / 4
            p.drawLine(pad_l, int(y), w - pad_r, int(y))

        n = 260
        if self._kind == "pedal":
            # 油门（绿）+ 刹车（红）两条，带填充
            for col, fmt, phase in ((IOS["green"], None, 0.0),
                                    (IOS["red"], None, 2.0)):
                pts = []
                for i in range(n + 1):
                    u = i / n
                    v = 0.5 + 0.42 * math.sin(u * math.pi * 4 + phase)
                    if col == IOS["red"]:
                        v = max(0.0, v - 0.45) * 2.4
                    v = max(0.0, min(1.0, v))
                    pts.append((pad_l + pw * u, pad_t + ph * (1 - v)))
                # 填充到基线
                path = QPainterPath()
                path.moveTo(pts[0][0], pad_t + ph)
                for x, y in pts:
                    path.lineTo(x, y)
                path.lineTo(pts[-1][0], pad_t + ph)
                path.closeSubpath()
                c = QColor(col)
                c.setAlpha(40)
                p.fillPath(path, c)
                # 曲线
                p.setPen(QPen(QColor(col), 1.6))
                for i in range(len(pts) - 1):
                    p.drawLine(int(pts[i][0]), int(pts[i][1]),
                               int(pts[i + 1][0]), int(pts[i + 1][1]))
        else:
            # 速度曲线（紫）+ 半透明填充
            pts = []
            for i in range(n + 1):
                u = i / n
                v = (0.55 + 0.30 * math.sin(u * math.pi * 2.2 - 0.4)
                     + 0.10 * math.sin(u * math.pi * 7.0))
                v = max(0.05, min(1.0, v))
                pts.append((pad_l + pw * u, pad_t + ph * (1 - v)))
            path = QPainterPath()
            path.moveTo(pts[0][0], pad_t + ph)
            for x, y in pts:
                path.lineTo(x, y)
            path.lineTo(pts[-1][0], pad_t + ph)
            path.closeSubpath()
            c = QColor(IOS["purple"])
            c.setAlpha(46)
            p.fillPath(path, c)
            p.setPen(QPen(QColor(IOS["purple"]), 1.8))
            for i in range(len(pts) - 1):
                p.drawLine(int(pts[i][0]), int(pts[i][1]),
                           int(pts[i + 1][0]), int(pts[i + 1][1]))
        p.end()


def card(widget: QWidget | None = None, name: str = "Card") -> QFrame:
    """套一枚 iOS 卡片。"""
    f = QFrame()
    f.setObjectName(name)
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)
    if widget is not None:
        lay.addWidget(widget)
    return f


def label(text: str, size: int = 9, color: str = None,
          bold: bool = False) -> QLabel:
    lb = QLabel(text)
    f = QFont(UI_FONT, size)
    if bold:
        f.setWeight(QFont.DemiBold)
    lb.setFont(f)
    lb.setStyleSheet(f"color:{color or IOS['text2']};background:transparent;")
    return lb


def build() -> QMainWindow:
    win = QMainWindow()
    win.setWindowTitle("AC 遥测分析 —— iOS 风格预览")
    win.resize(1560, 960)
    win.setStyleSheet(qss())

    root = QWidget()
    win.setCentralWidget(root)
    outer = QVBoxLayout(root)
    outer.setContentsMargins(14, 14, 14, 14)
    outer.setSpacing(12)

    # ============================================================ 顶栏
    top = QFrame()
    top.setObjectName("Card")
    tl = QHBoxLayout(top)
    tl.setContentsMargins(16, 12, 16, 12)
    tl.setSpacing(16)

    # 左：筛选 + 文件选择（同一行，按你要求）
    left = QVBoxLayout()
    left.setSpacing(6)
    left.addWidget(label("数据文件", 8, IOS["text3"], bold=True))
    row1 = QHBoxLayout()
    row1.setSpacing(8)

    cmb_track = QComboBox()
    cmb_track.addItems(["全部赛道", "ks_nordschleife", "monaco_2020",
                        "ks_nurburgring", "lemans_2017"])
    cmb_track.setFixedWidth(150)
    row1.addWidget(cmb_track)

    cmb_car = QComboBox()
    cmb_car.addItems(["全部车辆", "cim_2008_ferrari", "cf_ferrari_296_gt3"])
    cmb_car.setFixedWidth(160)
    row1.addWidget(cmb_car)

    cmb_file = QComboBox()
    cmb_file.setMinimumWidth(340)
    cmb_file.setFont(QFont(MONO_FONT, 9))
    # 限制下拉列表最多显示 15 条（超出滚动）—— 这正是需求之一
    cmb_file.setMaxVisibleItems(15)
    cmb_file.addItems([
        "ks_nordschleife_touristenfahrten_cim_2008_ferrari / live_20261204_170814",
        "ks_nordschleife_endurance_cf_ferrari_296_gt3 / live_20261204_142811",
        "monaco_2020_monaco_f1_2025_cim_2008_ferrari / live_20261204_212711",
        "monza_ks_ferrari_sf70h / monza_raw.json",
    ])
    row1.addWidget(cmb_file, 1)

    # 复选框要显式给宽度，否则指示器把它们挤掉
    ck_cross = QCheckBox("跨文件")
    ck_cross.setMinimumWidth(84)
    row1.addWidget(ck_cross)
    ck_car = QCheckBox("同车型")
    ck_car.setMinimumWidth(84)
    ck_car.setChecked(True)
    row1.addWidget(ck_car)
    btn_rescan = QPushButton("重新扫描")
    row1.addWidget(btn_rescan)
    btn_export = QPushButton("导出")
    btn_export.setObjectName("Primary")
    row1.addWidget(btn_export)
    left.addLayout(row1)
    tl.addLayout(left, 1)

    # 中：大数字（iOS 的信息块，数字用大号白字 + 小号灰标签）
    stats = QHBoxLayout()
    stats.setSpacing(22)
    for name, val, color in (
        ("赛道", "ks_nordschleife / touristenfahrten", IOS["blue"]),
        ("车辆", "cim_2008_ferrari", IOS["text"]),
        ("赛道长度", "20801 m", IOS["text"]),
        ("完整圈", "3/3", IOS["text"]),
        ("最快圈", "4:58.006", IOS["green"]),
    ):
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(name, 8, IOS["text3"], bold=True))
        v = label(val, 9, color, bold=True)
        if name in ("赛道", "车辆"):
            v.setMaximumWidth(200)
            v.setWordWrap(False)
        box.addWidget(v)
        box.addStretch(1)
        stats.addLayout(box)
    tl.addLayout(stats, 2)

    outer.addWidget(top)

    # ============================================================ 主体
    body = QHBoxLayout()
    body.setSpacing(12)

    # 左：圈次表
    side = QFrame()
    side.setObjectName("Card")
    sl = QVBoxLayout(side)
    sl.setContentsMargins(12, 12, 12, 12)
    sl.setSpacing(10)
    sl.addWidget(label("圈次", 10, IOS["text"], bold=True))

    # 表头 + 几行（用 QLabel 网格模拟，展示版不接真实表格）
    hdr = QHBoxLayout()
    hdr.setSpacing(0)
    for txt, wdt in (("圈", 34), ("用时", 84), ("S1", 62), ("S2", 62),
                     ("S3", 62), ("状态", 70)):
        h = label(txt, 8, IOS["text3"], bold=True)
        h.setFixedWidth(wdt)
        hdr.addWidget(h)
    hdr.addStretch(1)
    sl.addLayout(hdr)

    rows = [
        ("1圈", "5:03.445", "1:52.7", "1:48.5", "1:50.7", "维修区", IOS["cyan"]),
        ("2圈", "4:58.006", "1:48.3", "1:48.7", "1:57.6", "★ 最快", IOS["green"]),
        ("3圈", "5:33.789", "1:48.0", "1:47.8", "1:57.9", "维修区", IOS["cyan"]),
        ("2圈", "4:58.006", "1:48.3", "1:48.7", "1:57.6", "有效", IOS["text2"]),
    ]
    for i, (a, b, c1, c2, c3, st, stc) in enumerate(rows):
        r = QHBoxLayout()
        r.setSpacing(0)
        sel = (i == 1)
        cells = [a, b, c1, c2, c3]
        widths = [34, 84, 62, 62, 62]
        roww = QFrame()
        roww.setFixedHeight(30)
        roww.setStyleSheet(
            f"background:{IOS['blue'] if sel else 'transparent'};"
            f"border-radius:7px;")
        rl = QHBoxLayout(roww)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        for t, wdt in zip(cells, widths):
            lb = label(t, 9, "#ffffff" if sel else IOS["text2"])
            lb.setFont(QFont(MONO_FONT, 9))
            lb.setFixedWidth(wdt)
            rl.addWidget(lb)
        lb = label(st, 9, "#ffffff" if sel else stc, bold=True)
        lb.setFixedWidth(70)
        rl.addWidget(lb)
        rl.addStretch(1)
        sl.addWidget(roww)
    sl.addStretch(1)

    # 底部三个动作按钮（iOS 常用"文字按钮"）
    acts = QHBoxLayout()
    acts.setSpacing(8)
    for t in ("全选", "仅最快圈", "清空"):
        bt = QPushButton(t)
        bt.setMinimumHeight(34)
        acts.addWidget(bt)
    sl.addLayout(acts)
    side.setFixedWidth(470)
    body.addWidget(side)

    # 右：图表区
    right = QFrame()
    right.setObjectName("Card")
    rl2 = QVBoxLayout(right)
    rl2.setContentsMargins(14, 12, 14, 14)
    rl2.setSpacing(10)

    # 顶部：分段控件（Tab）+ X 轴选项，同一行
    tabrow = QHBoxLayout()
    tabrow.setSpacing(14)
    seg_tabs = SegmentControl(
        ["主曲线", "轮胎", "G-G", "赛道俯视", "差值", "实时"], 0)
    seg_tabs.setFixedWidth(520)
    tabrow.addWidget(seg_tabs)
    tabrow.addSpacing(10)
    tabrow.addWidget(label("X 轴", 8, IOS["text3"], bold=True))
    seg_x = SegmentControl(["圈内时间", "赛道进度"], 1)
    seg_x.setFixedWidth(190)
    tabrow.addWidget(seg_x)
    tabrow.addStretch(1)
    tabrow.addWidget(label("多圈已按赛道进度对齐", 8, IOS["text3"]))
    rl2.addLayout(tabrow)

    # 四联图（iOS 风格的圆角面板 + 曲线）
    for title, kind, h in (("油门 / 刹车", "pedal", 190),
                           ("挡位 / 速度", "speed", 190),
                           ("电量 —— 该车无 ERS/KERS 数据", None, 96),
                           ("ERS 档位 / 放电功率 —— 无数据", None, 96)):
        panel = QFrame()
        panel.setObjectName("Card2")
        panel.setFixedHeight(h)
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(12, 8, 12, 10)
        pl.setSpacing(4)
        pl.addWidget(label(title, 8, IOS["text3"], bold=True))
        if kind:
            pl.addWidget(MiniPlot(kind), 1)
        else:
            pl.addStretch(1)
        rl2.addWidget(panel)

    # 底部：sector 条（三色胶囊）+ 秒差
    segrow = QHBoxLayout()
    segrow.setSpacing(8)
    for nm, dur, dl, col in (("S1", "1:58.106", "+0.000", IOS["cyan"]),
                             ("S2", "1:45.765", "+0.000", IOS["purple"]),
                             ("S3", "1:50.838", "-0.000", IOS["orange"])):
        chip = QFrame()
        chip.setObjectName("Card2")
        chip.setFixedHeight(38)
        cl = QHBoxLayout(chip)
        cl.setContentsMargins(12, 0, 12, 0)
        cl.setSpacing(10)
        n = label(nm, 9, col, bold=True)
        n.setFixedWidth(24)
        cl.addWidget(n)
        cl.addWidget(label(dur, 9, IOS["text"], bold=True))
        cl.addWidget(label(dl, 8, IOS["text3"]))
        segrow.addWidget(chip, 1)
    rl2.addLayout(segrow)

    body.addWidget(right, 1)
    outer.addLayout(body, 1)

    # ============================================================ 底栏提示
    outer.addWidget(label(
        "★ 这是 iOS 风格预览版，不接任何数据。确认后替换真实界面。",
        8, IOS["text3"]))
    return win


def main() -> int:
    app = QApplication(sys.argv)
    w = build()
    shot = None
    for i, a in enumerate(sys.argv):
        if a == "--shot" and i + 1 < len(sys.argv):
            shot = sys.argv[i + 1]
    w.show()
    for _ in range(30):
        app.processEvents()
    if shot:
        for _ in range(20):
            app.processEvents()
        ok = w.grab().save(shot)
        print(f"--shot {'写入成功' if ok else '写入失败'}: {shot}")
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
