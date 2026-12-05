"""
PySide6 主窗口：顶部信息卡 + 左侧圈次列表（含 S1/S2/S3）+ 右侧 Tab 页。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QIcon, QPainter, QPainterPath,
                           QPalette, QPen)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox,
                               QComboBox,
                               QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMenu, QPushButton, QRadioButton,
                               QSizePolicy, QStackedWidget, QTabWidget,
                               QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from core.cross_file import SessionCache, sessions_for
from core.records import (best_file_for, get_record, load_records,
                          load_ui_state, save_records, session_key,
                          update_record, update_ui_state, write_best_lap)
from core.session import (Lap, Session, app_root, data_dir, fmt_laptime,
                          fmt_sector, lap_sectors, load_session)
from .delta_panel import DeltaPanel
from .qt_live_panel import LivePanel
from .qt_plots import GGPanel, PlotPanel, TyrePanel
from .theme import (C, MODE_DARK, MODE_LIGHT, MODE_NAMES, MODE_AUTO,
                    effective_light, get_mode, next_mode, set_mode)
from .track_panel import TrackPanel

DATA_DIR = data_dir()
EXPORT_DIR = app_root() / "exports"

UI_FONT = "Segoe UI"
MONO_FONT = "Consolas"

# iOS 风格圆角（pt）。iOS 从不用直角，卡片 12 / 按钮 10 / 输入框 8。
R_CARD = 12
R_BTN = 10
R_INPUT = 8


def _qss() -> str:
    """
    全局样式 —— iOS 风格（2026-12-05 重绘，2026-12-05 加浅色主题）。

    与旧版（Windows 蓝灰 + 1px 边框）的区别：
      1. **不画边框**，靠背景亮度差分层
      2. **大圆角**：卡片 12pt、按钮 10pt、输入框 8pt
      3. **复选框改 iOS 胶囊开关**（选中绿色）
      4. 表格选中行是蓝色圆角块，不是整行方块
      5. **彩色文字全部走 objectName + 这里**，不再用内联 `setStyleSheet`
         —— 内联样式在切换主题时不会自动更新（要在每个控件上调一次），
         而 QSS 只要重新 `setStyleSheet(_qss())` 就全部换掉。
         深色/浅色对同一 objectName 给不同颜色，切换只需重算这一段。
    """
    return f"""
    QWidget {{ background:{C['bg']}; color:{C['text']};
               font-family:'{UI_FONT}'; font-size:9pt; }}
    QLabel {{ background:transparent; }}

    /* 卡片：纯靠亮度差分，无边框无阴影 */
    QFrame#Card {{
        background:{C['panel']};
        border:none;
        border-radius:{R_CARD}px;
    }}

    /* ---- 文字分级（替代内联 color）---- */
    QLabel#SectionTitle {{ color:{C['accent']}; font-size:10pt;
                          font-weight:bold; }}
    QLabel#Dim {{ color:{C['text_dim']}; font-size:8pt; }}
    QLabel#DimSmall {{ color:{C['text_dim']}; font-size:7pt; }}
    QLabel#DimBold {{ color:{C['text_dim']}; font-size:8pt;
                      font-weight:600; }}
    QLabel#Warn {{ color:{C['ers_reg']}; font-size:7pt; }}
    QLabel#MonoDetail {{ color:{C['text_dim']};
                        font-family:'{MONO_FONT}'; font-size:9pt; }}
    QLabel#BigValue {{ color:{C['text']};
                      font-family:'{MONO_FONT}'; font-size:10pt;
                      font-weight:bold; }}
    QLabel#BigSpeed {{ color:{C['speed']};
                      font-family:'{MONO_FONT}'; font-size:10pt;
                      font-weight:bold; }}
    QLabel#Legend {{ font-size:7pt; }}
    QLabel#RecordBanner {{ color:{C['col_hist']}; font-size:8pt;
                          font-weight:bold; }}
    QLabel#PlotHint {{ color:{C['text_dim']}; font-size:8pt; }}
    QLabel#EmptyHint {{ color:{C['text_dim']}; background:{C['plotbg']};
                        font-size:11pt; }}

    /* 状态 badge：小圆角胶囊 */
    QLabel#Badge {{ background:{C['panel2']}; color:{C['text_dim']};
                   border-radius:3px; padding:3px 8px; }}

    /* 实时页：仪表卡 + 大号数字（原来全是内联样式，切主题不会更新） */
    QWidget#StatCard {{ background:{C['panel']}; border-radius:4px; }}
    QLabel#StatLabel {{ color:{C['text_dim']}; font-size:7pt;
                        background:transparent; }}
    QLabel#StatSpeed, QLabel#StatGear, QLabel#StatRpm, QLabel#StatGas,
    QLabel#StatBrake, QLabel#StatErs, QLabel#StatLap, QLabel#StatBest {{
        font-family:'{MONO_FONT}'; font-size:16pt; font-weight:bold;
        background:transparent;
    }}
    QLabel#StatSpeed {{ color:{C['speed']}; }}
    QLabel#StatGear  {{ color:{C['gear_line']}; }}
    QLabel#StatRpm   {{ color:{C['rpm']}; }}
    QLabel#StatGas   {{ color:{C['gas']}; }}
    QLabel#StatBrake {{ color:{C['brake']}; }}
    QLabel#StatErs   {{ color:{C['ers']}; }}
    QLabel#StatLap   {{ color:{C['accent']}; }}
    QLabel#StatBest  {{ color:{C['ers_reg']}; }}

    /* 按钮：iOS 次要按钮（灰底白字）+ 主按钮（蓝底） */
    QPushButton {{ background:{C['panel2']}; color:{C['text']};
                   border:none; border-radius:{R_BTN}px;
                   padding:6px 14px; font-size:9pt; font-weight:500; }}
    QPushButton:hover {{ background:{C['border']}; }}
    QPushButton:pressed {{ background:{C['accent']}; color:{C['on_accent']}; }}
    QPushButton:disabled {{ color:{C['text_dim']}; background:{C['panel']}; }}
    QPushButton#Primary {{ background:{C['accent']}; color:{C['on_accent']};
                           font-weight:600; }}
    QPushButton#Primary:hover {{ background:{C['accent_hover']}; }}

    /* 单选：iOS 小圆点 */
    QRadioButton {{ color:{C['text']}; font-size:9pt; spacing:8px;
                    background:transparent; }}
    QRadioButton::indicator {{ width:16px; height:16px;
                              border:none;
                              border-radius:8px; background:{C['panel2']}; }}
    QRadioButton::indicator:checked {{ background:{C['accent']}; }}

    /* 复选框：iOS 胶囊开关（选中绿） */
    QCheckBox {{ color:{C['text']}; font-size:9pt; spacing:8px;
                 background:transparent; padding:0px 2px; }}
    QCheckBox::indicator {{ width:34px; height:20px; border-radius:10px;
                           border:none; background:{C['border']}; }}
    QCheckBox::indicator:checked {{ background:{C['gas']}; }}
    QCheckBox:disabled {{ color:{C['text_dim']}; }}

    /* 下拉框：iOS 灰底圆角，无边框 */
    QComboBox {{ background:{C['panel2']}; color:{C['text']};
                border:none; border-radius:{R_INPUT}px;
                padding:5px 10px; font-size:9pt; min-height:20px; }}
    QComboBox:hover {{ background:{C['border']}; }}
    QComboBox::drop-down {{ border:none; width:18px; }}
    QComboBox QAbstractItemView {{ background:{C['panel2']};
                                  color:{C['text']};
                                  border:none;
                                  border-radius:{R_INPUT}px;
                                  padding:4px;
                                  selection-background-color:{C['accent']};
                                  selection-color:{C['on_accent']};
                                  outline:none; }}

    /* Tab：iOS 分段控件形态。真控件是 SegmentControl（自绘），
       这里的 QTabBar 样式只是兜底（部分地方仍用 QTabWidget）。 */
    QTabWidget::pane {{ border:none; background:{C['bg']}; }}
    QTabBar {{ background:transparent; }}
    QTabBar::tab {{ background:transparent; color:{C['text_dim']};
                   padding:7px 18px; margin-right:2px;
                   border:none; border-radius:{R_BTN}px;
                   font-size:9pt; font-weight:500; }}
    QTabBar::tab:selected {{ background:{C['panel2']}; color:{C['text']}; }}
    QTabBar::tab:hover:!selected {{ color:{C['text']}; }}

    /* 表：去网格线。选中行是**整行一枚圆角矩形** —— 背景由
       RoundRowTree 自绘（QSS 的 ::item 是按单元格渲染的，
       每个 cell 各套圆角会变成几枚分开的小圆角块，实测踩到）。 */
    QTreeWidget {{ background:{C['panel']}; color:{C['text']};
                  border:none; border-radius:{R_CARD}px;
                  outline:none;
                  font-family:'{MONO_FONT}'; font-size:9pt; }}
    QTreeWidget::item {{ height:28px; padding-left:4px;
                         border:none; background:transparent; }}
    /* 选中行：**必须在这里给背景色**（2026-12-05 用户截图）
       ----------------------------------------------------------
       浅色主题下选中行整行消失 —— 像素证据：选中后该行变成纯白、
       连文字都没了（未选中时该行有 184px 文字像素，选中后 0px）。

       根因不是"自绘写错颜色"，而是 `RoundRowTree.drawRow()` **根本没被
       调用**（实测计数器恒为 0；加不加 QSS 都一样 —— Qt 在 QTreeWidget
       存在 `::item` 样式规则时走自己的委托路径，不进入子类 drawRow）。
       也就是说行背景**一直**是由这条 QSS 画的，子类那段 drawRow 是死代码。

       原来这里写 `background:transparent` + 白色文字（反色）：
       浅色主题的 `on_accent` 是白色 → **白字压白底，整行看不见**。
       深色下底色本就黑、白字显眼，所以只有浅色主题暴露。

       修法：选中行背景直接给 accent 蓝、文字给反色。

       ⚠ **不要加 border-radius**（2026-12-05 用户截图）：
       QSS 的 `::item` 是**按单元格**渲染的，一行 7 列就是 7 个独立矩形。
       给 `::item:selected` 加圆角后，每个单元格各自画成一枚小圆角块，
       相邻格之间留出白色缝 —— 截图里正是"只有圈次那一格变蓝"的样子。
       不加圆角时各格底色无缝拼接，视觉上就是整行一条连续色带。
       想要"整行一枚圆角"只能自绘整行，而 QTreeWidget 带 `::item` 规则时
       不会进入子类 `drawRow()`（实测计数器恒为 0），所以退而求其次取连续色带。 */
    QTreeWidget::item:selected {{ background:{C['accent']};
                                 color:{C['on_accent']}; }}
    /* 悬停：浅一档灰，与深色/浅色都协调（同样不加圆角，理由同上） */
    QTreeWidget::item:hover {{ background:{C['panel2']}; }}
    QHeaderView::section {{ background:{C['panel']}; color:{C['text_dim']};
                           border:none; padding:6px 4px;
                           font-family:'{UI_FONT}'; font-size:8pt;
                           font-weight:600; }}
    QHeaderView {{ background:{C['panel']}; }}

    QMenu {{ background:{C['panel2']}; color:{C['text']};
            border:none; border-radius:{R_BTN}px; padding:4px; }}
    QMenu::item {{ padding:6px 20px; font-size:9pt; border-radius:6px; }}
    QMenu::item:selected {{ background:{C['accent']}; color:{C['on_accent']}; }}

    QScrollBar:vertical {{ background:transparent; width:8px; margin:2px; }}
    QScrollBar::handle:vertical {{ background:{C['border']};
                                  border-radius:4px; min-height:24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
    QScrollBar:horizontal {{ background:transparent; height:8px; margin:2px; }}
    QScrollBar::handle:horizontal {{ background:{C['border']};
                                    border-radius:4px; min-width:24px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width:0; }}
    """


def _read_static_hex(path: Path, head_bytes: int = 200_000) -> str:
    """
    只读文件头部，抠出 json 里的 `static_hex` 原始十六进制串。

    为什么不用 `json.loads`：文件是 20~28 MB 的遥测，整份解析每个要
    ~126 ms（实测），41 个文件就是 4.3 秒 —— 而这里只需要一个字符串。
    实测「读前 200 KB + 正则」单文件 0.26 ms，快约 500 倍。

    `static_hex` 位于 json 靠前的字段（record 脚本与 live 保存都把它写在
    前几个键），200 KB 足够覆盖。读不到返回空串（调用方自行兜底）。
    """
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            head = f.read(head_bytes)
        m = re.search(r'"static_hex"\s*:\s*"([0-9a-fA-F]+)"', head)
        return m.group(1) if m else ""
    except Exception:
        return ""


class SegmentControl(QWidget):
    """iOS 分段控件（Segmented Control）—— 用来替代 QTabBar 做页签。

    一排并列的文字选项，选中项是凸起的浅灰圆角块。这是 iOS 原生 Tab 的
    形态，不是 Windows 那种"下方带下划线的标签"。

    为什么不直接用 QTabBar：Qt 的 QTabBar 无法画出"胶囊里嵌一枚凸起块"
    的效果（QSS 不支持在 tab 内部再画圆角背景）。自绘最直接。

    接口刻意做成与 QTabBar 接近（`currentIndex` / `setCurrentIndex` /
    `currentChanged` 信号），这样主窗口里原有的 Tab 逻辑改动最小。
    """

    currentChanged = Signal(int)

    def __init__(self, items: list[str], parent=None) -> None:
        super().__init__(parent)
        self._items = list(items)
        self._cur = 0
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    # ---- 与 QTabBar 兼容的接口
    def currentIndex(self) -> int:
        return self._cur

    def currentText(self) -> str:
        return self._items[self._cur] if self._items else ""

    def setCurrentIndex(self, i: int) -> None:
        if 0 <= i < len(self._items) and i != self._cur:
            self._cur = i
            self.update()
            self.currentChanged.emit(i)

    def count(self) -> int:
        return len(self._items)

    def setItems(self, items: list[str]) -> None:
        self._items = list(items)
        self._cur = min(self._cur, max(0, len(self._items) - 1))
        self.update()

    # ---- 交互
    def mousePressEvent(self, ev) -> None:
        n = len(self._items)
        if n == 0:
            return
        seg_w = self.width() / n
        i = int(ev.position().x() / seg_w)
        self.setCurrentIndex(max(0, min(n - 1, i)))

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        n = len(self._items)
        if n == 0:
            p.end()
            return

        # 底座：一枚深灰胶囊
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["panel2"]))
        p.drawRoundedRect(0, 0, w, h, 9, 9)

        # 选中块：略亮的灰 + 极细边框（iOS 的"凸起"感）
        seg_w = w / n
        x = int(self._cur * seg_w)
        p.setBrush(QColor(C["border"]))
        p.setPen(QPen(QColor(C["seg_knob"]), 0.5))
        p.drawRoundedRect(x + 2, 2, int(seg_w) - 4, h - 4, 7, 7)

        # 文字
        f = QFont(UI_FONT, 9)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        for i, s in enumerate(self._items):
            p.setPen(QColor(C["text"]) if i == self._cur
                     else QColor(C["text_dim"]))
            p.drawText(int(i * seg_w), 0, int(seg_w), h,
                       Qt.AlignCenter, s)
        p.end()


class ThemeButton(QWidget):
    """
    主题切换按钮 —— iOS 风格的圆形图标按钮，三态**循环**。

    三态顺序（`theme.MODES`）：浅色 → 深色 → 跟随系统 → 浅色 …

    为什么自绘：三个图标（太阳 / 月亮 / 半调）是矢量线条，
    Windows 没有对应字符（用 emoji 会变成彩色圆形、字体依赖太重），
    用 QPainter 画最可控，而且能跟着主题自动换描边色。

    坐标按 34×34 的按钮内区设计，所有尺寸都以 `s = 尺寸/34` 缩放，
    这样小尺寸下线条不会糊在一起。
    """

    clicked = Signal()

    SIZE = 34

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._mode = get_mode()
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.PointingHandCursor)
        self._update_tip()

    # ---- 状态
    def set_mode(self, mode: str) -> None:
        """外部同步模式（不是点自己触发时用）。"""
        if mode != self._mode:
            self._mode = mode
            self._update_tip()
            self.update()

    def mode(self) -> str:
        return self._mode

    def _update_tip(self) -> None:
        self.setToolTip(
            f"主题：{MODE_NAMES.get(self._mode, self._mode)}"
            f"（点击切换：浅色 → 深色 → 跟随系统）")

    # ---- 交互
    def mousePressEvent(self, ev) -> None:                  # noqa: N802
        if ev.button() == Qt.LeftButton:
            self.clicked.emit()

    def paintEvent(self, _ev) -> None:                      # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        w, h = self.width(), self.height()
        s = w / float(self.SIZE)

        # 圆形底座（iOS 工具按钮：灰底圆形）
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["panel2"]))
        p.drawEllipse(0.5, 0.5, w - 1.0, h - 1.0)

        # 图标描边色：主文字色，在两种主题下都够对比
        col = QColor(C["text"])
        pen = QPen(col, max(1.2, 1.6 * s))
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        cx, cy = w / 2.0, h / 2.0
        if self._mode == MODE_LIGHT:
            self._paint_sun(p, cx, cy, s)
        elif self._mode == MODE_DARK:
            self._paint_moon(p, cx, cy, s)
        else:
            self._paint_auto(p, cx, cy, s)
        p.end()

    # ---- 三个图标
    @staticmethod
    def _paint_sun(p: QPainter, cx: float, cy: float, s: float) -> None:
        """太阳：中心圆 + 8 条放射线（用户给的图标）。"""
        r = 4.6 * s
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        import math
        for k in range(8):
            ang = math.radians(k * 45.0)
            x0 = cx + math.cos(ang) * (r + 2.6 * s)
            y0 = cy + math.sin(ang) * (r + 2.6 * s)
            x1 = cx + math.cos(ang) * (r + 5.2 * s)
            y1 = cy + math.sin(ang) * (r + 5.2 * s)
            p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

    @staticmethod
    def _paint_moon(p: QPainter, cx: float, cy: float, s: float) -> None:
        """月牙 + 星：用两个圆的差集裁出月牙，右侧点两颗星。"""
        outer = QRectF(cx - 6.2 * s, cy - 6.2 * s, 12.4 * s, 12.4 * s)
        path = QPainterPath()
        path.addEllipse(outer)
        # 减去一个偏移圆 → 月牙
        cut = QPainterPath()
        cut.addEllipse(QRectF(cx - 3.2 * s, cy - 7.4 * s,
                              12.0 * s, 12.0 * s))
        crescent = path.subtracted(cut)

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["text"]))
        p.drawPath(crescent)
        p.setBrush(Qt.NoBrush)

        # 星星（小十字光芒）
        pen = QPen(QColor(C["text"]), max(1.0, 1.2 * s))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        sx, sy, sr = cx + 4.2 * s, cy - 4.0 * s, 2.4 * s
        p.drawLine(QPointF(sx - sr, sy), QPointF(sx + sr, sy))
        p.drawLine(QPointF(sx, sy - sr), QPointF(sx, sy + sr))
        sx2, sy2, sr2 = cx + 6.0 * s, cy + 3.4 * s, 1.5 * s
        p.drawLine(QPointF(sx2 - sr2, sy2), QPointF(sx2 + sr2, sy2))
        p.drawLine(QPointF(sx2, sy2 - sr2), QPointF(sx2, sy2 + sr2))

    @staticmethod
    def _paint_auto(p: QPainter, cx: float, cy: float, s: float) -> None:
        """半调（跟随系统）：左半月实心 + 右半月描边 + 斜线。"""
        r = 5.6 * s
        full = QRectF(cx - r, cy - r, r * 2, r * 2)

        # 右半：描边圆（空心）
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(full)

        # 左半：实心半圆
        left = QPainterPath()
        left.addEllipse(full)
        clip = QPainterPath()
        clip.addRect(QRectF(cx - r, cy - r, r, r * 2))
        half = left.intersected(clip)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["text"]))
        p.drawPath(half)

        # 斜线（把"半调"的意思点出来）
        pen = QPen(QColor(C["text"]), max(1.2, 1.5 * s))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - 6.6 * s, cy + 6.6 * s),
                   QPointF(cx + 6.6 * s, cy - 6.6 * s))


class ComboLimit(QComboBox):
    """
    弹窗最多显示 N 行的下拉框。

    为什么需要子类（2026-12-05 实测）
    --------------------------------
    `setMaxVisibleItems(15)` **在应用了 QSS 的 QComboBox 上完全无效**。
    实测（45 项、行高 23px）：
      - 原生 maxVisibleItems=15 → 弹窗 **1053 px**（45 行全展开，截图里
        文件菜单铺满整个窗口就是这个现象）
      - 只在 showPopup 前设 `view().setFixedHeight()` → 视图 353px，
        但**外层弹出窗口仍是 1053 px**（空白一片）
      - **`showPopup()` 之后给 `view().window()` 设固定高度 → 353 px ✓**

    原因是 QSS 让 QComboBox 走 `QStyleSheetStyle`，它算出的
    `SH_ComboBox_Popup` 尺寸提示绕过了 `maxVisibleItems`；真正的容器是
    视图的 `window()`（一个独立的 Qt 弹出容器），必须对它设高度。

    行高不写死，用 `sizeHintForRow(0)`（主题/字号变了自动跟着变）。
    """

    MAX_ROWS = 15

    def showPopup(self) -> None:                            # noqa: N802
        super().showPopup()
        self._limit_popup_height()
        # ⚠ 设一次不够：`showPopup()` 返回后 Qt 还会按视图的 sizeHint
        # 再调整一次弹窗尺寸，把刚设的高度覆盖掉（实测：立刻设成 368px，
        # 稳下来又回到 1002px）。推到本轮事件处理之后补设一次才稳。
        QTimer.singleShot(0, self._limit_popup_height)

    def _limit_popup_height(self) -> None:
        v = self.view()
        rows = self.count()
        if rows <= 0:
            return
        rh = v.sizeHintForRow(0)
        if rh <= 0:
            return                       # 还没有布局信息，下一轮再说
        n = min(rows, self.MAX_ROWS)
        # 高度公式（**实测定标，不要凭感觉写**）
        # ------------------------------------
        # 二分实测"装下 n 行不出现滚动条"的最低高度：
        #   n=2 → 70   n=3 → 90   n=5 → 139   n=15 → 381   (行高 24)
        # 即 `rh*n + 约 21`。QSS 给视图了 `padding:4px`，加上 frame 与
        # item margin，这些都不在 `sizeHintForRow` 里 —— 所以只写
        # `rh*n + 2*frameWidth` 会**少 13 px**，第 15 行被压住、需要滚一下
        # 或移动鼠标才显示（用户截图反馈的正是这个）。
        # 取 EXTRA=22 留 1 px 余量。
        EXTRA = 2 * max(1, v.frameWidth()) + 22
        want = rh * n + EXTRA
        try:
            v.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        except Exception:
            pass
        # 真正的容器是视图的 `window()`（一个独立的 QFrame 弹出层），
        # 不是视图本身：只设 v.setMaximumHeight 会让外层框留着大片空白
        # （实测视图 348 / 外层 1002）。
        #
        # ⚠ 别加 `win is not v.parent()` 这类"判断" —— v 的 parent 正是
        # 那个 QFrame，条件恒为假，整段限高等于没写（实测踩到：代码看着
        # 正确、41 项仍全展开）。
        win = v.window()
        if win is None:
            return
        win.setFixedHeight(want)

        # 自校正：字体/DPI 变化会让上面的定标常量失准。设完若**本该
        # 装得下却仍需滚动**，按行高补足（最多补 3 次，避免死循环）。
        #
        # ⚠ 只有 `rows <= MAX_ROWS` 时才自校正（2026-12-05 踩到）：
        # 项数超过 15 行时**本来就该有滚动条**，若无条件补高，循环会把
        # 高度一路加到 462 px（显示 18 行），限行形同虚设。
        if rows <= self.MAX_ROWS:
            for _ in range(3):
                if v.verticalScrollBar().maximum() <= 0:
                    break
                want += rh
                win.setFixedHeight(want)


class RoundRowTree(QTreeWidget):
    """
    QTreeWidget 子类：把**选中行绘制成一枚整行圆角矩形**。

    为什么不能用 QSS
    ----------------
    `QTreeWidget::item { border-radius: Npx; }` 是**按单元格**渲染的 ——
    一行有 7 列就画 7 枚小圆角块，看起来像一串分开的胶囊
    （2026-12-05 用户截图指出）。

    Qt 没有"整行背景"的样式钩子（`::item` 永远是 cell 级），
    所以这里接管 `drawRow()`：先用 QPainter 把整行画成一枚圆角矩形，
    再让父类画文字。

    - 选中行：iOS 系统蓝填充 + 白字
    - 悬停行：略亮的灰
    - 其余：不画背景（露出卡片的 `#1c1c1e`）
    """

    ROW_RADIUS = 7          # 圆角半径（pt）
    ROW_INSET = 3           # 左右内缩，让圆角不贴边
    ROW_HEIGHT = 28         # 行高（pt）

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        # 自绘时 QSS 的 `::item { height }` 只影响内容矩形，
        # 行高由 sizeHint 决定 —— 所以这里显式抬高每一行。
        self.setUniformRowHeights(True)

    def sizeHintForRow(self, row: int) -> int:
        return self.ROW_HEIGHT

    def drawRow(self, painter, option, index) -> None:
        """
        自绘整行圆角背景（选中=蓝、悬停=浅灰），再让父类只画文字。

        ⚠ 浅色主题下"选中行整行消失"（2026-12-05 用户截图）
        --------------------------------------------------
        原来画完蓝底就直接 `super().drawRow()`，指望 QSS 的
        `::item:selected { color: white }` 只改文字色。实测**整行变纯白、
        连文字都没了** —— 像素扫描证据（选中第 0 行后 y=16~28）：

            未选中: 白 400px 其它 184px   （有文字）
            已选中: 白 604px 其它   0px   （全白，文字也没了）

        pyqtgraph/Qt 的委托在 `drawRow` 里会按 option 的 palette 再刷一遍
        背景（浅色主题下 Highlight 被 QSS 抹成白色），把我们画的蓝底和
        文字一起盖掉。深色主题下背景本来就接近黑、对比没这么明显，
        所以这个 bug 只在浅色主题下暴露。

        修法：**不让父类碰背景**——把 option 的选中态从 state 里摘掉、
        清空 backgroundBrush，父类就只画前景文字；文字颜色由我们自己
        指定成白色（压在蓝底上）。
        """
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QBrush, QColor, QPainterPath
        from PySide6.QtWidgets import QStyle, QStyleOptionViewItem

        rect = option.rect
        # 整行矩形：左右各缩 ROW_INSET，上下各收 1px 让行间有细缝
        r = QRectF(rect.x() + self.ROW_INSET, rect.y() + 1,
                   rect.width() - self.ROW_INSET * 2, rect.height() - 2)
        path = QPainterPath()
        path.addRoundedRect(r, self.ROW_RADIUS, self.ROW_RADIUS)

        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)

        if selected or hovered:
            painter.save()
            painter.setRenderHint(painter.RenderHint.Antialiasing, True)
            painter.fillPath(
                path,
                QBrush(QColor(C["accent"] if selected else C["panel2"])))
            painter.restore()

        # 交给父类画文字，但**摘掉选中态与背景刷**：否则父类会再刷一层
        # 不透明背景（浅色主题下是白色）把刚画好的蓝底盖掉。
        opt = QStyleOptionViewItem(option)
        opt.backgroundBrush = QBrush()
        opt.state &= ~QStyle.State_Selected
        opt.state &= ~QStyle.State_MouseOver
        super().drawRow(painter, opt, index)

        # 选中行的文字重画成白色/主题反色（蓝底上原色看不清）。
        # 放在父类之后画，保证压在背景之上。
        if selected:
            painter.save()
            fg = QColor(C["on_accent"])
            painter.setPen(fg)
            painter.setFont(self.font())
            # 逐列按对齐方式重绘文字
            for col in range(self.columnCount()):
                if self.isColumnHidden(col):
                    continue
                cr = self.visualRect(self.model().index(
                    index.row(), col, index.parent()))
                if not cr.isValid() or cr.width() <= 0:
                    continue
                it = self.itemFromIndex(self.model().index(
                    index.row(), col, index.parent()))
                if it is None:
                    continue
                align = it.textAlignment(col) or (
                    Qt.AlignLeft | Qt.AlignVCenter)
                painter.drawText(
                    QRectF(cr.x() + 4, cr.y(), max(1, cr.width() - 8),
                           cr.height()),
                    int(align), it.text(col))
            painter.restore()


class App(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("AC 遥测分析")
        self._set_app_icon()
        # iOS 风格的留白比旧版大，顶栏一行控件也更多（筛选 2 + 文件 +
        # 重新扫描 + 开关 2 + 导出），所以默认窗口比原来宽一些。
        self.resize(1800, 1000)
        self.setMinimumSize(1280, 780)

        self._sess: Session | None = None
        self._sessions: dict[str, Session] = {}
        self._files: list[tuple[str, Path]] = []
        self._cur_path: Path | None = None
        self._sel_laps: list[Lap] = []
        self._quiet = False
        # 筛选（2026-12-05）：全部文件 + 每个文件的 (赛道, 车辆) 缓存
        self._all_files: list[tuple[str, Path]] = []
        self._meta_cache: dict[str, tuple[str, str]] = {}
        # 跨文件对比（2026-12-04）：缓存已解析会话 + 当前分组
        self._fcache = SessionCache()
        self._group = None              # SessionGroup | None
        self._lap_tags: dict[int, str] = {}   # id(lap) → 来源短标签
        # 历史最快记录（跨会话，存 records/records.json）
        self._records: dict = load_records()
        self._rec_key: str = ""
        self._session_new_record = False

        # 界面状态（主题 + 筛选）：**必须在 _build() 之前载入** ——
        # 主题决定 _qss() 的内容和各控件首次绘制用的色板；筛选决定
        # 首次 _scan_files() 后要恢复成哪条赛道/车辆。
        self._ui_state: dict = load_ui_state()
        set_mode(self._ui_state.get("theme") or get_mode())
        # ⚠ 载入主题后必须**立刻刷 pyqtgraph 全局配置**：
        # `ui/qt_plots.py` 在 import 时就用当时的色板调过一次
        # `setConfigOptions`（那时是默认浅色）。如果这里存的是深色，
        # 全局配置仍停在浅色 → 画布背景白、轴色浅，而 QSS 外壳已是深色，
        # 变成"深色窗口 + 浅色图表"的割裂画面（用户截图正是这个）。
        self._sync_app_palette()
        try:
            from .qt_plots import refresh_pg_config
            refresh_pg_config()
        except Exception:
            pass
        self._restore_filter_pref()

        self._build()
        self.setStyleSheet(_qss())
        QTimer.singleShot(80, self._autoload)

    # ------------------------------------------------------------ 主题
    @staticmethod
    def _sync_app_palette() -> None:
        """
        把 QPalette 也刷成当前主题。

        为什么必须做：QSS 管不到**被样式引擎忽略的部分** ——
        弹出菜单阴影、工具提示、以及自绘控件里读 `palette()` 的地方。
        深色主题下不刷 palette，切到浅色后那些地方仍是黑底，
        白字压在黑底上看起来像"没生效"。
        """
        app = QApplication.instance()
        if app is None:
            return
        pal = QPalette()
        pal.setColor(QPalette.Window, QColor(C["bg"]))
        pal.setColor(QPalette.WindowText, QColor(C["text"]))
        pal.setColor(QPalette.Base, QColor(C["panel"]))
        pal.setColor(QPalette.AlternateBase, QColor(C["panel2"]))
        pal.setColor(QPalette.Text, QColor(C["text"]))
        pal.setColor(QPalette.Button, QColor(C["panel2"]))
        pal.setColor(QPalette.ButtonText, QColor(C["text"]))
        pal.setColor(QPalette.Highlight, QColor(C["accent"]))
        pal.setColor(QPalette.HighlightedText, QColor(C["on_accent"]))
        pal.setColor(QPalette.ToolTipBase, QColor(C["panel2"]))
        pal.setColor(QPalette.ToolTipText, QColor(C["text"]))
        pal.setColor(QPalette.PlaceholderText, QColor(C["text_dim"]))
        app.setPalette(pal)

    def _on_theme_clicked(self) -> None:
        """主题按钮：三态循环 → 应用 → 持久化。"""
        self.apply_theme(next_mode())

    def apply_theme_quiet(self, mode: str) -> None:
        """
        应用主题但**不写盘**（自检 `--theme` 用）。

        为什么要有这个方法：`apply_theme()` 会持久化选择，而
        `--theme dark` 是验证用的临时参数 —— 跑一次自检就把用户偏好
        改成深色属于副作用，不该有。
        """
        self._suppress_state_write = True
        try:
            self.apply_theme(mode)
        finally:
            self._suppress_state_write = False

    def apply_theme(self, mode: str) -> None:
        """
        切换主题并立即重绘全部界面。

        顺序很关键：
          1. `set_mode()` 先改**色板数据**（C / LAP_COLORS 原地更新）
          2. `_sync_app_palette()` 刷 QPalette
          3. `setStyleSheet(_qss())` 重新生成全局 QSS（所有 objectName
             的颜色一次性换掉）
          4. 各面板重绘 —— pyqtgraph 的坐标轴笔、标题、网格、填充色都是
             **建轴时写死**在 PlotItem 上的，QSS 管不到，必须重建。
          5. 主题按钮图标跟着换

        ⚠ 第 4 步不能省：只重设 QSS 的话，曲线区仍是旧主题的底色和
        轴色（深色主题下切浅色，会得到"白窗口 + 黑图"的割裂画面）。
        """
        light = set_mode(mode)
        self._sync_app_palette()
        self.setStyleSheet(_qss())

        # pyqtgraph 全局配置：背景/前景是建图时读的，也要重设。
        # ⚠ 光设全局配置不够 —— 已建好的画布背景是**创建时快照**，
        # 各面板的 restyle() 里会调 apply_plot_theme() 显式刷。
        try:
            from .qt_plots import refresh_pg_config
            refresh_pg_config()
        except Exception:
            pass

        # 面板重绘（内部会重建坐标轴 → 用新色板重新上色）
        for w in (self.plots, self.tyres, self.gg, self.track, self.delta,
                  getattr(self, "live_panel", None)):
            if w is None:
                continue
            for name in ("restyle", "refresh_theme"):
                fn = getattr(w, name, None)
                if callable(fn):
                    try:
                        fn()
                        break
                    except Exception:
                        pass

        # 顶部信息块 / 圈次表 / 详情：颜色也是按主题算的
        if self._sess is not None:
            try:
                self._fill_info()
                self._fill_laps()
                self._on_select()
            except Exception:
                pass
        else:
            self._restore_legend()

        self.btn_theme.set_mode(get_mode())
        if not getattr(self, "_suppress_state_write", False):
            self._ui_state = update_ui_state({"theme": get_mode()})

        name = MODE_NAMES.get(get_mode(), get_mode())
        if light is False and get_mode() == MODE_AUTO:
            name += "（系统当前为深色）"
        self.lbl_hint.setText(f"主题：{name}")

    def _set_app_icon(self) -> None:
        """
        设置窗口 / 任务栏图标。

        `EXE(icon="assets/app.ico")` 只设置 **exe 文件本身**的图标（资源管理器
        里看到的那个）。程序运行起来后，任务栏和标题栏用的是 Qt 的
        窗口图标 —— 不显式设置的话那里会是 Qt 的默认图标。

        用 `QApplication.setWindowIcon()` 设一次即可让所有窗口继承。
        """
        try:
            from core.session import resource_path
            ico = resource_path("assets/app.ico")
            if not ico.exists():
                return
            icon = QIcon(str(ico))
            if icon.isNull():
                return
            app = QApplication.instance()
            if app is not None:
                app.setWindowIcon(icon)
            self.setWindowIcon(icon)
        except Exception:
            # 图标只是观感，缺了不影响功能，静默跳过
            pass

    def _restore_filter_pref(self) -> None:
        """
        读出上次保存的筛选条件（赛道 / 车辆 / 跨文件 / 同车型）。

        只**记**下来，真正生效要等 `_scan_files()` 建好候选之后
        （`_rebuild_filters()` 里会尝试选中它们）。候选里没有的赛道
        自动退回「全部赛道」—— 换了数据集之后旧偏好不该把列表筛空。

        ⚠ 设环境变量 `DSH_NO_PREF=1` 可跳过恢复（2026-12-05 加）。
        自检/回归脚本必须用它 —— 否则用户的筛选偏好（比如上次看的是
        lemans_2017）会把脚本能看到的文件砍到 1 个，
        `check_mini_sector.py` / `check_bar_alignment.py` 这类
        "需要 ≥3 个有效圈"的检查会误报失败（实测踩到）。
        """
        import os
        if os.environ.get("DSH_NO_PREF"):
            self._pref_track = ""
            self._pref_car = ""
            self._pref_cross = False
            self._pref_samecar = True
            return
        st = self._ui_state or {}
        self._pref_track = str(st.get("filter_track") or "")
        self._pref_car = str(st.get("filter_car") or "")
        self._pref_cross = bool(st.get("cross_file"))
        self._pref_samecar = st.get("same_car")
        if self._pref_samecar is None:
            self._pref_samecar = True
        # 跨文件 / 同车型开关的初值在这里设（_build 之后马上会被读取）
        if getattr(self, "chk_cross", None) is not None:
            self.chk_cross.setChecked(self._pref_cross)
        if getattr(self, "chk_samecar", None) is not None:
            self.chk_samecar.setChecked(bool(self._pref_samecar))

    def _save_filter_pref(self) -> None:
        """把当前筛选条件写进 ui_state.json（合并式，不覆盖主题等其它键）。"""
        try:
            self._ui_state = update_ui_state({
                "filter_track": self.cmb_track.currentText()
                if self.cmb_track.currentText() != "全部赛道" else "",
                "filter_car": self.cmb_car.currentText()
                if self.cmb_car.currentText() != "全部车辆" else "",
                "cross_file": bool(self.chk_cross.isChecked()),
                "same_car": bool(self.chk_samecar.isChecked()),
            })
        except Exception:
            pass

    def _restore_legend(self) -> None:
        """
        重画左侧的配色图例。

        图例是 RichText 拼的 HTML，颜色写死在字符串里 —— 切主题时
        QSS 改不了它，必须重新拼一次（否则浅色主题下图例还是深色的
        banner 那一行）。
        """
        legend = getattr(self, "lbl_legend", None)
        if legend is None:
            return
        legend.setText(
            f"<span style='color:{C['col_hist']}'>■</span> 历史最快　"
            f"<span style='color:{C['col_sess']}'>■</span> 本次最快　"
            f"<span style='color:{C['col_slow']}'>■</span> 未刷新　"
            f"<span style='color:{C['col_pit']}'>■</span> 维修区")

    # ------------------------------------------------------------ 布局
    def _build(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        root.addWidget(self._build_top())

        body = QHBoxLayout()
        body.setSpacing(8)
        root.addLayout(body, 1)

        left = self._build_left()
        # iOS 风格留白更大，列宽也按内容给足
        # （列合计 34+78+74×3+62 = 396，加 padding 24 + 滚动条 8）
        left.setFixedWidth(440)
        body.addWidget(left, 0)

        body.addWidget(self._build_right(), 1)

    def _build_top(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        inner = QHBoxLayout(card)
        inner.setContentsMargins(14, 10, 14, 10)
        inner.setSpacing(18)

        # 左：筛选 + 文件选择（同一行，iOS 风格）
        #
        # 数据多时文件下拉会很长（本项目实测 41 个文件），所以：
        #   ① 前面加「赛道」「车辆」两个筛选框，缩小候选范围
        #   ② 文件下拉限制最多显示 15 条（`setMaxVisibleItems`），超出滚动
        #   ③ 车辆候选**跟随赛道变化** —— 选了赛道后只列该赛道出现过的车型
        #
        # ⚠ 宽度分配（2026-12-05 踩坑）：这一行控件很多（2 个筛选 + 文件 +
        # 重新扫描 + 2 个开关 + 导出），如果都按内容宽度排，窗口不够宽时
        # Qt 会把它们互相叠压（实测"重新扫描/跨文件/同车型"糊成一团）。
        # 所以：固定宽度的控件都给**明确的最小宽度**，文件下拉用 stretch
        # 吃掉剩余空间，并给整行设 QSizePolicy 允许压缩。
        sel = QVBoxLayout()
        sel.setSpacing(6)
        t = QLabel("数据文件")
        t.setStyleSheet(f"color:{C['text_dim']};font-size:8pt;"
                        f"font-weight:600;")
        sel.addWidget(t)

        row = QHBoxLayout()
        row.setSpacing(6)

        self.cmb_track = QComboBox()
        self.cmb_track.setMinimumWidth(120)
        self.cmb_track.setMaximumWidth(150)
        self.cmb_track.setToolTip("按赛道筛选文件列表")
        self.cmb_track.currentTextChanged.connect(self._on_filter_changed)
        row.addWidget(self.cmb_track)

        self.cmb_car = QComboBox()
        self.cmb_car.setMinimumWidth(120)
        self.cmb_car.setMaximumWidth(165)
        self.cmb_car.setToolTip(
            "按车辆筛选文件列表。候选只列当前赛道出现过的车型。")
        self.cmb_car.currentTextChanged.connect(self._on_filter_changed)
        row.addWidget(self.cmb_car)

        self.cmb_file = ComboLimit()
        self.cmb_file.setMinimumWidth(180)
        self.cmb_file.setFont(QFont(MONO_FONT, 9))
        # 需求：数据多时菜单过长 → 最多显示 15 条，超出滚动。
        # ⚠ `setMaxVisibleItems(15)` 在 QSS 下**完全无效**（实测 45 项
        # 弹窗高 1053px 全展开），真正生效的是 ComboLimit 里对
        # `view().window()` 设固定高度。这一行留着只是表达意图。
        self.cmb_file.setMaxVisibleItems(ComboLimit.MAX_ROWS)
        self.cmb_file.setSizePolicy(QSizePolicy.Expanding,
                                    QSizePolicy.Fixed)
        self.cmb_file.currentTextChanged.connect(self._on_file_changed)
        # **再挂一个 `activated`**（2026-12-05 加）：`currentTextChanged`
        # 只在索引**变化**时发；用户点开下拉、选了"已经选中的那一项"时
        # 索引没变，信号不会来 → 表面"点了没反应"。
        # `activated` 是"用户真的从列表里选了一项（含当前项）"，
        # 正好补上这个缺口。`_on_file_changed` 里用路径去重，所以
        # 两个信号同时到达也不会重复解析。
        self.cmb_file.activated.connect(self._on_file_activated)
        row.addWidget(self.cmb_file, 1)

        btn = QPushButton("重新扫描")
        btn.setMinimumWidth(76)
        btn.clicked.connect(self._scan_files)
        row.addWidget(btn)

        # 跨文件对比：起终点不重合的赛道一次只能跑一圈，
        # 单文件里永远只有 1 个有效圈，多圈对比和 mini sector 都用不上。
        self.chk_cross = QCheckBox("跨文件")
        self.chk_cross.setMinimumWidth(80)
        self.chk_cross.setToolTip(
            "把同一赛道布局下所有采集文件的圈汇总对比。\n"
            "起终点不重合的赛道一次只能跑一圈，单文件无法做多圈对比。")
        self.chk_cross.toggled.connect(self._on_cross_changed)
        row.addWidget(self.chk_cross)

        # 车型限制：默认锁同车型；GT3 这类有 BoP 的赛事可比，所以可解除
        self.chk_samecar = QCheckBox("同车型")
        self.chk_samecar.setMinimumWidth(80)
        self.chk_samecar.setChecked(True)
        self.chk_samecar.setToolTip(
            "跨文件对比时是否只取同一车型的圈。\n"
            "GT3 等有性能平衡（BoP）的赛事，不同车型的圈速仍具可比性，"
            "可以取消勾选做混合对比。")
        self.chk_samecar.setEnabled(False)
        self.chk_samecar.toggled.connect(self._on_cross_changed)
        row.addWidget(self.chk_samecar)

        self.btn_export = QPushButton("导出 ▾")
        self.btn_export.setObjectName("Primary")
        self.btn_export.setMinimumWidth(74)
        menu = QMenu(self.btn_export)
        menu.addAction("当前面板 → PNG", lambda: self._export("png_panel"))
        menu.addAction("整个窗口 → PNG", lambda: self._export("png_window"))
        menu.addSeparator()
        menu.addAction("选中圈逐帧 → CSV", lambda: self._export("csv_frames"))
        menu.addAction("圈摘要 → CSV", lambda: self._export("csv_summary"))
        menu.addAction("PNG + 两个 CSV 全导", lambda: self._export("all"))
        self.btn_export.setMenu(menu)
        row.addWidget(self.btn_export)

        sel.addLayout(row)
        sel.setAlignment(Qt.AlignLeft)
        inner.addLayout(sel, 1)

        # 中：大数字（iOS 信息块 —— 小号灰标签 + 大号白字值）
        #
        # ⚠ 宽度约束（2026-12-05）：这五块一开始占了太多水平空间，
        # 把左边的文件选择行挤到控件互相叠压。现在每块都限制最大宽度，
        # "赛道""车辆"这类长文本用省略号，不换行撑开。
        self._big: dict[str, QLabel] = {}
        for key, label, maxw in (
            ("track", "赛道", 210),
            ("car", "车辆", 150),
            ("len", "赛道长度", 90),
            ("laps", "完整圈", 70),
            ("best", "最快圈", 100),
        ):
            box = QVBoxLayout()
            box.setSpacing(2)
            t = QLabel(label)
            t.setObjectName("DimBold")
            box.addWidget(t)
            v = QLabel("-")
            v.setObjectName("BigSpeed" if key == "best" else "BigValue")
            v.setMaximumWidth(maxw)
            box.addWidget(v)
            box.addStretch(1)
            inner.addLayout(box)
            self._big[key] = v

        inner.addStretch(1)

        # 右：状态标签（ERS/KERS、DRS）+ 主题切换按钮
        #
        # 「采样率 xxHz」块已移除（2026-12-05 用户要求）：采样率是每个
        # 采集文件自己的属性，在顶栏常驻显示没有实际用途，位置让给
        # 主题切换按钮。采样率仍可在「● 实时」页的详情里看到。
        self._badges: dict[str, QLabel] = {}
        for key in ("hybrid", "drs"):
            lbl = QLabel("-")
            lbl.setObjectName("Badge")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFont(QFont(UI_FONT, 8))
            inner.addWidget(lbl)
            self._badges[key] = lbl

        self.btn_theme = ThemeButton()
        self.btn_theme.clicked.connect(self._on_theme_clicked)
        inner.addWidget(self.btn_theme)

        return card

    def _build_left(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        title = QLabel("圈次")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        # 自绘整行圆角（QSS 的 ::item 是按 cell 渲染的，会变成一串小胶囊）
        self.tree = RoundRowTree()
        self.tree.setColumnCount(7)
        self.tree.setHeaderLabels(["圈", "用时", "S1", "S2", "S3", "状态", "来源"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setFont(QFont(MONO_FONT, 8))
        hdr = self.tree.header()
        # **所有列都给固定宽**（2026-12-05 改）：
        # 原来把"状态"列设成 Stretch，它会吃掉剩余空间（实测 298px），
        # 导致左侧卡片只有 368px 宽时，前几列被挤到显示省略号
        # （S1 显示成 "2:59…"）。现在按内容给死宽度。
        #
        # 宽度实测依据（Consolas 8pt，`2:59.033` 这种最长内容）：
        #   S1/S2/S3 需要 70px 才不省略；用时 `8:33.856` 需要 72px。
        # 合计 32+72+70×3+62+62 = 438 > 侧栏 396 —— 所以侧栏加宽到 470。
        for c in range(7):
            hdr.setSectionResizeMode(c, QHeaderView.Fixed)
        self.tree.setColumnWidth(0, 34)     # 圈
        self.tree.setColumnWidth(1, 78)     # 用时
        for c in (2, 3, 4):
            self.tree.setColumnWidth(c, 74)  # S1/S2/S3
        self.tree.setColumnWidth(5, 62)     # 状态
        self.tree.setColumnWidth(6, 64)     # 来源
        # "来源"列只在跨文件对比时才有内容，平时隐藏
        self.tree.setColumnHidden(6, True)
        # 右侧多余的宽度不要拉伸某列，留白即可
        self.tree.header().setStretchLastSection(False)
        hdr.setSectionsClickable(True)
        hdr.sectionClicked.connect(self._on_header_clicked)
        self.tree.itemSelectionChanged.connect(self._on_select)
        lay.addWidget(self.tree, 1)

        quick = QHBoxLayout()
        quick.setSpacing(6)
        for text, slot in (("全选", self._select_all),
                           ("仅最快圈", self._select_best_and_solo),
                           ("清空", self._select_none)):
            b = QPushButton(text)
            b.setMinimumHeight(32)
            b.setMinimumWidth(72)
            b.clicked.connect(slot)
            quick.addWidget(b, 1)
        lay.addLayout(quick)

        tip = QLabel("点表头「圈」/「用时」/「S1·S2·S3」: 逐圈单独显示，再点回叠加\n"
                     "点表头「状态」: 叠加 ⇄ 只看最快圈")
        tip.setObjectName("DimSmall")
        # 这些说明性文字**必须给足高度**：左侧卡片里树表是 stretch 的，
        # 空间不够时 Qt 会把它们压到最小并互相重叠
        # （实测「历史最快」和图例糊在一起）。
        tip.setMinimumHeight(30)
        lay.addWidget(tip)

        # 历史最快记录
        self.lbl_record = QLabel("历史最快  —")
        self.lbl_record.setObjectName("Dim")
        self.lbl_record.setWordWrap(True)
        self.lbl_record.setMinimumHeight(30)
        lay.addWidget(self.lbl_record)

        # 配色图例（颜色随主题变，见 _restore_legend）
        self.lbl_legend = QLabel("")
        self.lbl_legend.setTextFormat(Qt.RichText)
        self.lbl_legend.setObjectName("Legend")
        self.lbl_legend.setMinimumHeight(20)
        lay.addWidget(self.lbl_legend)
        self._restore_legend()

        dtitle = QLabel("圈详情")
        dtitle.setObjectName("SectionTitle")
        lay.addWidget(dtitle)
        self.lbl_detail = QLabel("（选中圈次查看）")
        self.lbl_detail.setObjectName("MonoDetail")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.lbl_detail.setMinimumHeight(96)
        lay.addWidget(self.lbl_detail)

        stitle = QLabel("诊断")
        stitle.setObjectName("SectionTitle")
        lay.addWidget(stitle)
        self.lbl_diag = QLabel("-")
        self.lbl_diag.setObjectName("Warn")
        self.lbl_diag.setWordWrap(True)
        self.lbl_diag.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(self.lbl_diag)

        return card

    def _build_right(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # ---- 顶部工具行：页签（分段控件）+ X 轴切换，同一行
        #
        # iOS 风格的页签不是"下方带下划线的标签"，而是**分段控件**：
        # 一枚深灰胶囊，选中项是里面凸起的浅灰圆角块。
        # 所以这里不用 QTabWidget，改成 SegmentControl + QStackedWidget。
        bar = QHBoxLayout()
        bar.setSpacing(12)

        self.nb = SegmentControl(["主曲线", "轮胎", "G-G", "赛道俯视",
                                  "差值", "● 实时"])
        self.nb.setFixedWidth(520)
        bar.addWidget(self.nb)

        bar.addSpacing(8)
        lbl = QLabel("X 轴")
        lbl.setObjectName("DimBold")
        bar.addWidget(lbl)

        # X 轴也用分段控件（比两个单选按钮更像 iOS）
        self.seg_x = SegmentControl(["圈内时间", "赛道进度"])
        self.seg_x.setFixedWidth(200)
        self.seg_x.currentChanged.connect(self._on_xmode)
        bar.addWidget(self.seg_x)

        # 兼容旧的 rad_time / rad_prog 调用点（自检、外部脚本还在用）。
        # 它们是"影子"单选按钮：不显示，只做状态容器与信号中转。
        self.rad_time = QRadioButton()
        self.rad_time.setChecked(True)
        self.rad_time.setVisible(False)
        bar.addWidget(self.rad_time)
        self.rad_prog = QRadioButton()
        self.rad_prog.setVisible(False)
        bar.addWidget(self.rad_prog)

        self.lbl_hint = QLabel("")
        self.lbl_hint.setObjectName("Dim")
        bar.addWidget(self.lbl_hint)
        bar.addStretch(1)
        lay.addLayout(bar)

        # ---- 页面容器
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        self.plots = PlotPanel()
        self.stack.addWidget(self.plots)
        self.tyres = TyrePanel()
        self.stack.addWidget(self.tyres)
        self.gg = GGPanel()
        self.stack.addWidget(self.gg)
        self.track = TrackPanel()
        self.stack.addWidget(self.track)
        self.delta = DeltaPanel()
        self.stack.addWidget(self.delta)
        self.live_panel = LivePanel()
        self.stack.addWidget(self.live_panel)

        self.nb.currentChanged.connect(self._on_tab_changed)

        return wrap

    def _on_tab_changed(self, i: int) -> None:
        """切换页签 → 显示对应页面。"""
        self.stack.setCurrentIndex(max(0, min(i, self.stack.count() - 1)))
        # 实时页有自己的定时器逻辑，切过去要通知它
        try:
            self.live_panel.on_show()
        except Exception:
            pass

    def _current_tab(self) -> int:
        """当前页签下标（兼容旧代码里 `self.nb.currentIndex()` 的用法）。"""
        return self.nb.currentIndex()

    def _current_panel(self) -> QWidget:
        return self.stack.currentWidget()

    # ------------------------------------------------------------ 导出
    def _export(self, what: str) -> None:
        """
        导出当前视图。

        输出目录固定 `exports/<赛道>_<车辆>/<时间戳>_*`，
        不弹文件对话框 —— 这个工具是给自己用的，少一次点击更省事，
        导出后在提示里给出相对路径。
        """
        if not self._sess:
            return
        from datetime import datetime

        from core.export import (export_frames_csv, export_laps_summary_csv,
                                 export_widget_png)

        laps = self._sel_laps or self._sess.laps
        if not laps:
            self.lbl_hint.setText("没有可导出的圈")
            return

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        grp = self._rec_key.replace("/", "_").replace("|", "_") or "unknown"
        out = EXPORT_DIR / grp
        out.mkdir(parents=True, exist_ok=True)

        made: list[Path] = []
        try:
            if what in ("png_panel", "all"):
                # 截当前 Tab 的面板，不是整个窗口（去掉左栏，图更大）
                w = self.stack.currentWidget()
                made.append(export_widget_png(w, out / f"{stamp}_panel.png"))
            if what in ("png_window", "all"):
                made.append(export_widget_png(self, out / f"{stamp}_window.png"))
            if what in ("csv_frames", "all"):
                made.append(export_frames_csv(out / f"{stamp}_frames.csv", laps))
            if what in ("csv_summary", "all"):
                made.append(export_laps_summary_csv(
                    out / f"{stamp}_laps.csv", self._sess.laps,
                    self._sess.static.track))
        except Exception as e:
            self.lbl_hint.setText(f"导出失败：{e}")
            return

        if not made:
            return
        names = "、".join(p.name for p in made)
        self.lbl_hint.setText(f"已导出 {len(made)} 个文件 → exports/{grp}/  ({names})")

    # ------------------------------------------------------------ 交互
    def _on_xmode(self, *args) -> None:
        """
        X 轴模式切换。

        信号来源有两个，都要处理（2026-12-05 改 iOS 分段控件时加）：
          ① `self.seg_x`（分段控件，`currentChanged(int)` 传下标）
          ② `self.rad_time/rad_prog`（隐藏的影子单选，外部脚本/自检还在用）
        两者状态要保持同步，否则界面和代码里看到的模式会不一致。
        """
        # 判断是谁触发的：分段控件传了 int 参数，单选信号传 bool
        sender = self.sender()
        if sender is self.seg_x:
            i = args[0] if args else self.seg_x.currentIndex()
            # 同步影子单选
            self.rad_prog.blockSignals(True)
            self.rad_time.blockSignals(True)
            self.rad_prog.setChecked(i == 1)
            self.rad_time.setChecked(i == 0)
            self.rad_prog.blockSignals(False)
            self.rad_time.blockSignals(False)
        else:
            # 单选触发的：反向同步分段控件
            i = 1 if self.rad_prog.isChecked() else 0
            if self.seg_x.currentIndex() != i:
                self.seg_x.blockSignals(True)
                self.seg_x.setCurrentIndex(i)
                self.seg_x.blockSignals(False)
                self.seg_x.update()

        mode = "progress" if i == 1 else "time"
        self.plots.set_xmode(mode)
        if mode == "progress" and len(self.plots._laps) > 1:
            self.lbl_hint.setText("多圈已按赛道进度对齐")
        else:
            self.lbl_hint.setText("")

    # ------------------------------------------------------------ 数据
    @staticmethod
    def _label_from_static(path: Path) -> str:
        """
        从 json 的 static_hex 反查「赛道 / 车辆」，用于下拉显示名。

        用途：老版本可能把文件存到了 `data/unknown_unknown/`（连接时
        static 不完整导致），这类文件其实内部 static 是好的。显示名
        带上真实赛道车辆，用户一眼就能认出来。

        只读前 64 KB 做启发（static_hex 在文件头部附近），失败返回空串。
        """
        try:
            hexs = _read_static_hex(path)
            if not hexs:
                return ""
            from core.structures import parse_static
            st = parse_static(bytes.fromhex(hexs))
            if not (st.track or st.carModel):
                return ""
            cfg = (st.trackConfiguration or "").strip()
            name = st.track or "?"
            if cfg:
                name = f"{name}/{cfg}"
            return f"{name}|{st.carModel or '?'} · {path.name}"
        except Exception:
            return ""

    def _on_cross_changed(self, *_a) -> None:
        """跨文件对比 / 同车型开关变化 → 重建分组并重绘。"""
        self.chk_samecar.setEnabled(self.chk_cross.isChecked())
        if self._sess is not None:
            self._refresh_group()
            self._update_records()
            self._fill_info()
            self._fill_laps()
            self._on_select()

    def _refresh_group(self) -> None:
        """
        按开关状态重建跨文件分组。未勾选跨文件时 `_group` 为 None。

        **赛道布局永远锁定**（哪怕不限车型）—— 不同布局的 sector 边界、
        赛道长度、地图底图完全不同，混在一起几何全错。

        **历史最快圈也参与对比**（2026-12-05 用户要求）：即使某个采集
        文件只有一圈有效成绩，历史最快圈也要能作为一圈拿进来比。
        所以把 `records/best/` 下同键的最快圈文件也加进分组。
        """
        self._group = None
        self._lap_tags = {}
        if self._sess is None or not self.chk_cross.isChecked():
            return
        paths = [p for _, p in self._files]

        # 补上"历史最快圈"文件：同赛道布局 [, 同车型] 的
        best_p = best_file_for(session_key(self._sess))
        if best_p.exists() and best_p not in paths:
            paths = paths + [best_p]

        same_car = self.chk_samecar.isChecked()
        g = sessions_for(self._sess, paths, self._fcache, same_car=same_car)
        self._group = g
        self._lap_tags = g.lap_labels()

    def _group_laps(self) -> list[Lap]:
        """当前要展示的圈：跨文件时是同组全部圈，否则是当前会话的圈。"""
        if self._group is not None:
            return [l for _, l in self._group.all_laps()]
        return list(self._sess.laps) if self._sess else []

    def _scan_files(self) -> list[tuple[str, Path]]:
        """
        递归扫描 data/，填文件下拉。返回**筛选后**的 [(显示名, 路径)]。

        新结构是 `data/<赛道>_<车辆>/*.json`，显示名带分组前缀，
        这样下拉里一眼能看出是哪个赛道哪台车。
        老结构（data 根目录直接放 json）也继续支持。

        扫描完顺手重建「赛道/车辆」筛选框的候选（2026-12-05）。

        """
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        all_files: list[tuple[str, Path]] = []

        # 分组目录下的文件
        for sub in sorted(p for p in DATA_DIR.iterdir() if p.is_dir()):
            if sub.name == "laps":
                continue
            for f in sorted(sub.rglob("*.json")):
                rel = f.relative_to(DATA_DIR)
                # unknown_unknown 是旧版 bug 的产物（连接时 static 不完整）。
                # 从文件自身 static 反查真实赛道车辆，给出可读的显示名。
                if sub.name == "unknown_unknown":
                    real = self._label_from_static(f)
                    if real:
                        all_files.append((real, f))
                        continue
                all_files.append((f"{sub.name} / {rel.name}", f))
        # data 根目录下的（兼容老结构）
        for f in sorted(DATA_DIR.glob("*.json")):
            # 用文件自带的 static 反查赛道/车辆，显示名带真实信息 ——
            # 否则根目录下的文件在下拉里只有时间戳，分不清是哪条赛道
            label = self._label_from_static(f)
            all_files.append((label or f.name, f))

        # 全部文件存档（跨文件对比要用全集，不能用筛选后的子集）
        self._all_files = all_files
        # 重建筛选框候选（会触发 _on_filter_changed 填文件下拉）
        self._rebuild_filters()
        return self._files

    # ---- 筛选（2026-12-05 新增）------------------------------------
    def _file_track_car(self, p: Path) -> tuple[str, str]:
        """
        从文件里读 (赛道, 车辆)。**只读文件头部**，带缓存。

        ⚠ 曾经用 `json.loads(p.read_text())` 整份解析（2026-12-05 修）
        --------------------------------------------------------------
        注释写着"只读浅层字段、比整份解析快一个量级"，但代码实际把整个
        文件读进来解析了一遍。实测 41 个文件/251 MB：

        | 做法 | 41 个文件总耗时 |
        |---|---|
        | `json.loads(read_text())` 全量 | **4348 ms** |
        | 只读头 200 KB + 正则抠 static_hex | **约 10 ms** |

        而 `_rebuild_filters` / `_apply_file_filter` / `_rebuild_car_only`
        每次筛选都会遍历**全部**文件，于是"打开软件 / 筛赛道 / 勾跨文件"
        每次都卡 4~8 秒（用户实测反馈）。

        正确做法：`static_hex` 是 json 里靠前的长字符串，读前 200 KB
        用正则抠出来就够 —— 单文件 0.26 ms（实测），比全量快 500 倍。
        """
        key = str(p)
        if key in self._meta_cache:
            return self._meta_cache[key]
        track = car = ""
        try:
            from core.structures import parse_static
            hexs = _read_static_hex(p)
            if hexs:
                st = parse_static(bytes.fromhex(hexs))
                track = st.track or ""
                car = st.carModel or ""
        except Exception:
            track = car = ""
        self._meta_cache[key] = (track, car)
        return track, car

    def _rebuild_filters(self) -> None:
        """重建「赛道 / 车辆」候选，然后刷新文件列表。"""
        tracks: set[str] = set()
        by_track: dict[str, set[str]] = {}
        for _, p in getattr(self, "_all_files", []):
            tr, ca = self._file_track_car(p)
            if not tr:
                tr = "(未知赛道)"
            tracks.add(tr)
            by_track.setdefault(tr, set())
            if ca:
                by_track[tr].add(ca)

        # 赛道候选
        #
        # 恢复上次选择（2026-12-05 加持久化）：优先用当前值，没有就用
        # 启动时读到的偏好。**偏好里那条赛道可能已不在数据集里**
        # （换了采集），findText 找不到就退回「全部赛道」，
        # 否则下拉会一片空白、用户以为数据丢了。
        cur_tr = self.cmb_track.currentText() or getattr(
            self, "_pref_track", "") or "全部赛道"
        self.cmb_track.blockSignals(True)
        self.cmb_track.clear()
        self.cmb_track.addItem("全部赛道")
        for t in sorted(tracks):
            self.cmb_track.addItem(t)
        idx = self.cmb_track.findText(cur_tr)
        self.cmb_track.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_track.blockSignals(False)

        # 车辆候选：**跟随当前赛道**（用户确认的交互）
        # 选了赛道 → 只列该赛道出现过的车型；全部赛道 → 列全部车型
        chosen = self.cmb_track.currentText()
        if chosen and chosen != "全部赛道":
            cars = by_track.get(chosen, set())
        else:
            cars = set().union(*by_track.values()) if by_track else set()

        cur_car = self.cmb_car.currentText() or getattr(
            self, "_pref_car", "") or "全部车辆"
        self.cmb_car.blockSignals(True)
        self.cmb_car.clear()
        self.cmb_car.addItem("全部车辆")
        for c in sorted(cars):
            self.cmb_car.addItem(c)
        idx = self.cmb_car.findText(cur_car)
        self.cmb_car.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_car.blockSignals(False)

        # 偏好只用一次：之后以界面上的实际选择为准
        # （否则用户手动改成"全部赛道"后，下次重建又被偏好拉回去）
        self._pref_track = ""
        self._pref_car = ""

        self._apply_file_filter()

    def _on_filter_changed(self, *_a) -> None:
        """筛选框变化。赛道变了要重建车辆候选，然后过滤文件列表。"""
        if self.sender() is self.cmb_track:
            # 赛道变化：车辆候选可能变小，先重建（内部会调 _apply_file_filter）
            self._rebuild_car_only()
            return
        self._apply_file_filter()

    def _rebuild_car_only(self) -> None:
        """只重建车辆候选（赛道换了的时候），保持赛道选择不动。"""
        by_track: dict[str, set[str]] = {}
        for _, p in getattr(self, "_all_files", []):
            tr, ca = self._file_track_car(p)
            if not tr:
                tr = "(未知赛道)"
            by_track.setdefault(tr, set())
            if ca:
                by_track[tr].add(ca)
        chosen = self.cmb_track.currentText()
        if chosen and chosen != "全部赛道":
            cars = by_track.get(chosen, set())
        else:
            cars = set().union(*by_track.values()) if by_track else set()

        cur_car = self.cmb_car.currentText() or "全部车辆"
        self.cmb_car.blockSignals(True)
        self.cmb_car.clear()
        self.cmb_car.addItem("全部车辆")
        for c in sorted(cars):
            self.cmb_car.addItem(c)
        idx = self.cmb_car.findText(cur_car)
        self.cmb_car.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_car.blockSignals(False)
        self._apply_file_filter()

    def _apply_file_filter(self) -> None:
        """
        按当前筛选条件重填文件下拉 + `self._files`。

        ⚠ 这个函数前后踩了三次坑，结论固定下来
        ---------------------------------------
        **当前文件被筛掉时，必须主动加载新的第 0 项。**
        不能指望用户点击去触发 —— 他会点，但点不动。

        坑的演进：
          ① 第一版：blocked 期间 `setCurrentIndex(0)` → 信号被吞 →
             界面显示新文件、数据还是旧的、点它无反应（HANDOVER 6.52）。
          ② 修法一：blocked 期间只填充、解除后显式设第 0 项。
             **不够** —— 只剩 1 个文件时第 0 项本来就是当前项，
             `setCurrentIndex(0)` 索引没变 → `currentTextChanged` 不发 →
             仍然点不动（用户第二轮实测复现）。
          ③ 曾想"筛完不加载、等用户点"来省一次解析（761 ms）。
             **这是错的**：界面与数据不一致，用户无法判断自己在看哪个文件。
             而且筛选变慢的真正原因已从根源解决（`_static_of` 只读文件头、
             `sessions_for` 先轻量预筛，见 HANDOVER 6.57）——
             现在这一次解析是"必要且唯一"的一次。

        现在的做法：
          - 筛完若原文件还在 → 保持选中，不重复加载
          - 原文件被筛掉 → 设第 0 项并**直接** `_load_selected()`
          - 另外挂 `activated` 信号，让"点击已选中项"也能重新加载
        """
        want_tr = self.cmb_track.currentText()
        want_car = self.cmb_car.currentText()
        allf = getattr(self, "_all_files", [])
        out = []
        for label, p in allf:
            tr, ca = self._file_track_car(p)
            if not tr:
                tr = "(未知赛道)"
            if want_tr and want_tr != "全部赛道" and tr != want_tr:
                continue
            if want_car and want_car != "全部车辆" and ca != want_car:
                continue
            out.append((label, p))

        cur = self._cur_path
        self.cmb_file.blockSignals(True)
        self.cmb_file.clear()
        keep = -1
        if out:
            for label, _ in out:
                self.cmb_file.addItem(label)
            # 当前文件还在候选里就保持选中（不触发加载，数据没变）
            if cur is not None:
                for i, (_, p) in enumerate(out):
                    if p == cur:
                        keep = i
                        break
            # 只在"原文件仍在列表里"时设当前项 —— 否则保持 -1，
            # 等 blockSignals 解除后由下面主动决定加载谁
            if keep >= 0:
                self.cmb_file.setCurrentIndex(keep)
        else:
            self.cmb_file.addItem("(当前筛选下没有文件)")
        self.cmb_file.blockSignals(False)

        self._files = out

        # 在筛选框的提示里显示"当前筛出几个文件"，避免用户以为丢数据了
        # （实测：赛道回"全部"但车辆还筛着，文件数从 41 变 8，看着像 bug）
        n_all = len(getattr(self, "_all_files", []))
        tip = f"按赛道筛选文件列表（共 {n_all} 个文件）"
        if len(out) != n_all:
            tip = f"筛选结果 {len(out)} / {n_all} 个文件"
        self.cmb_track.setToolTip(tip)
        self.cmb_file.setToolTip(tip)

        # ---- 筛选后当前文件被筛掉：必须主动加载新的第 0 项 ----
        # 详见函数头 docstring 里记的三次踩坑（用户第二轮实测又复现了一次：
        # 只剩单个文件时 setCurrentIndex(0) 索引没变、信号不发、点不动）。
        if out and keep < 0:
            # 解除 block 后显式设第 0 项（此时信号正常，但即使不发信号，
            # 下面也会主动加载，不依赖它）
            self.cmb_file.setCurrentIndex(0)
            self._load_selected()
        elif not out:
            # 筛选结果为空：清空展示，避免留着上一个文件的旧数据
            self._cur_path = None
            self._sess = None
            self._group = None
            self._lap_tags = {}
            self.tree.clear()
            self.lbl_detail.setText("（当前筛选下没有文件）")

        # 把筛选选择记下来（下次启动恢复）。放在最后：此刻
        # cmb_track/cmb_car 的最终值已经确定。
        self._save_filter_pref()

    def _autoload(self) -> None:
        """首次启动：扫描后**自动加载**第一个文件（这是唯一自动加载的路径）。"""
        files = self._scan_files()
        if files:
            self.cmb_file.setCurrentIndex(0)
            self._load_selected()

    def _on_file_changed(self, name: str) -> None:
        """索引变化（切到别的文件）。"""
        if name and not name.startswith("("):
            self._load_selected()

    def _on_file_activated(self, idx: int) -> None:
        """
        用户从下拉列表里**主动选了**一项（含"已选中的那一项"）。

        `currentTextChanged` 只在索引变化时发，所以"点当前项"要靠这个。
        内部用 `force=True` 重新加载 —— 用户明确点了一下，
        就该有明确的响应（哪怕数据看着一样）。
        """
        if idx < 0:
            return
        label = self.cmb_file.itemText(idx)
        if not label or label.startswith("("):
            return
        self._load_selected(force=True)

    def _load_selected(self, force: bool = False) -> None:
        """
        加载下拉框当前选中的文件。

        `force=False` 时，如果路径与已加载的**完全相同**就直接返回 ——
        `currentTextChanged` 与 `activated` 两个信号可能同时到达，
        不去重会解析两遍（`load_session` 一个 20MB 文件要 760 ms）。
        `force=True`（用户明确点击）则强制重走一遍。
        """
        idx = self.cmb_file.currentIndex()
        if idx < 0:
            return
        label = self.cmb_file.currentText()
        if not label or label.startswith("("):
            return
        # 从扫描结果里取真实路径（显示名带分组前缀，不能直接拼路径）
        path = None
        for i, (lab, p) in enumerate(self._files):
            if i == idx:
                path = p
                break
        if path is None:
            path = DATA_DIR / label

        # 去重：同一路径且已有会话 → 不重复解析
        if (not force and self._sess is not None
                and self._cur_path == path
                and str(path) in self._sessions):
            return

        self._cur_path = path

        key = str(path)
        try:
            if key not in self._sessions:
                self._sessions[key] = load_session(path)
            self._sess = self._sessions[key]
        except Exception as e:
            self.lbl_detail.setText(f"载入失败：{e}")
            return

        self._refresh_group()
        self._update_records()
        self._fill_info()
        self._fill_laps()

        best = self._pick(self._group_laps())
        target = best
        if target is None:
            cand = [l for l in self._group_laps() if l.n_samples > 5]
            target = cand[0] if cand else None
        if target is not None:
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                if it.data(0, Qt.UserRole) is target:
                    self.tree.setCurrentItem(it)
                    self.tree.scrollToItem(it)
                    break
        self._on_select()

    def _pick(self, laps: list[Lap]) -> Lap | None:
        """选最快圈。必须通过完整性校验 —— 瞬移假圈的圈速没有意义。"""
        track_len = self._sess.track_length if self._sess else 0.0
        valid = [l for l in laps
                 if l.valid and l.lap_time_s > 5 and not l.integrity(track_len)]
        if not valid:
            return None
        return min(valid, key=lambda l: l.lap_time_s)

    def _fill_info(self) -> None:
        s = self._sess
        if not s:
            return
        self._big["track"].setText(s.track_name)
        self._big["car"].setText(s.car_name)
        self._big["len"].setText(f"{s.track_length:.0f} m")
        nvalid = sum(1 for l in s.laps if l.valid and l.lap_time_s > 5)
        self._big["laps"].setText(f"{nvalid}/{len(s.laps)}")
        self._big["best"].setText(s.best_lap_time_text())

        def badge(key: str, text: str, on: bool, color: str) -> None:
            lbl = self._badges[key]
            lbl.setText(text)
            if on:
                # 点亮的 badge 用系统色底 + 反色字；未点亮退回 QSS 的
                # `QLabel#Badge` 常态样式（清空内联样式让它生效）
                lbl.setStyleSheet(
                    f"background:{color};color:{C['on_badge']};"
                    f"border-radius:3px;padding:3px 8px;font-weight:bold;")
            else:
                lbl.setStyleSheet("")     # 回到 QSS 的 Badge 样式

        badge("hybrid", "ERS/KERS", s.is_hybrid, C["ers"])
        badge("drs", "DRS", bool(s.static.hasDRS), C["accent"])

    def _update_records(self) -> None:
        """
        把**同赛道布局的所有文件的**有效圈喂进历史记录，有刷新就落盘。

        **跨文件统计**（2026-12-05 用户要求）：历史记录本来就是"历史"，
        应该覆盖所有采集，而不是只看当前打开的那个文件。尤其起终点分离
        的赛道一次只跑一圈，最快圈很可能在别的文件里。

        统计范围由 `_group` 决定（跨文件勾选时是同组全部会话，
        否则只有当前会话）。

        三重过滤（缺一不可）：
          1. `lap.valid` —— 游戏认为这圈有效
          2. 圈速 > 5s 且非维修区圈
          3. `lap.integrity()` 通过 —— 物理上真的跑完了一圈

        第 3 条是关键：`valid` 抓不到瞬移/暂停/重载造成的假圈。
        实测踩到 melbourne 一份单圈存档圈速 40.376s、赛道 5241m
        （平均 467 km/h），ncp 在 15.0s 处从 0 跳到 0.8892、
        坐标从 (0,0) 跳到 (320,689)，实际只跑 577 m，
        但 meta.valid=true，直接把历史最快污染成 40.376。

        另外：配色要跟【更新之前】的历史值比，所以这里把旧值存进
        self._prev_rec。否则本次成绩刚写进记录，再拿来比较就永远"打平历史"，
        全部显示成紫色，看不出"这次刷新了"和"上次就是这么快"的区别。
        """
        if not self._sess:
            return
        key = session_key(self._sess)
        track = self._sess.static.track

        # 更新前的历史值（配色基准）
        self._prev_rec = get_record(self._records, key)

        # 跨文件时统计同组全部会话，否则只统计当前会话
        pairs: list[tuple[Session, Lap]] = []
        if self._group is not None:
            pairs = self._group.all_laps()
        else:
            pairs = [(self._sess, l) for l in self._sess.laps]

        any_new = False
        self._rejected: list[tuple[str, str]] = []
        # 按会话分组处理，因为 `lap_sectors` 需要"下一圈"的 tail
        by_sess: dict[int, tuple[Session, list[Lap]]] = {}
        for s, l in pairs:
            by_sess.setdefault(id(s), (s, []))[1].append(l)

        for s, laps in by_sess.values():
            tl = s.track_length
            for i, lap in enumerate(laps):
                if not lap.valid or lap.lap_time_s <= 5:
                    continue
                if lap.is_pit_lap:
                    continue
                why = lap.integrity(tl)
                if why:
                    self._rejected.append((self._lap_label(lap), why))
                    continue
                tail = laps[i + 1].frames[:8] if i + 1 < len(laps) else None
                sec = lap_sectors(lap, tail, track)
                _, changed = update_record(
                    self._records, key, lap.lap_time_s, sec, lap.index,
                    src_file=s.path)
                if changed:
                    any_new = True
                    # 破纪录 → 把这圈落成独立的最快圈文件（覆盖旧的）。
                    # 只在圈速**真的刷新**时写，分段刷新不写（否则会用
                    # 一圈"分段快但圈速不快"的数据覆盖最快圈）。
                    cur = get_record(self._records, key)
                    if abs(cur.get("lap", 0.0) - lap.lap_time_s) < 1e-6:
                        try:
                            write_best_lap(s, lap, key)
                        except Exception as e:
                            self._rejected.append(
                                (self._lap_label(lap), f"最快圈存档失败: {e}"))

        self._session_new_record = any_new
        if any_new:
            save_records(self._records)

    def _fill_laps(self) -> None:
        self.tree.clear()
        if not self._sess:
            return
        # 跨文件对比时展示同组的全部圈，否则只展示当前会话
        laps = self._group_laps()
        best = self._pick(laps)
        track = self._sess.static.track
        cross = self._group is not None and len(self._group.sessions) > 1
        self.tree.setColumnHidden(6, not cross)

        # 每圈的 S1/S2/S3
        #
        # **tail 必须取"同一会话内的下一圈"**（2026-12-04 修）：
        # 圈末段（通常 S3）的用时是在下一圈开头几帧才由游戏写入
        # `lastSectorMs`，所以 `lap_sectors` 需要那几帧。
        #
        # 原来直接用 `laps[i+1]`，跨文件时 `laps` 是多个文件拼接的，
        # 末圈会拿到**另一个文件的第一圈**当 tail —— 那个 tail 的
        # `lastSectorMs` 跟本圈毫无关系，S3 直接被判成残留值丢掉。
        # 而且每个文件的最后一圈都拿不到 tail，S3 永远是 0
        # （用户实测摩纳哥两圈的 S3 都不显示）。
        all_sec = [lap_sectors(lap, self._tail_of(lap, laps), track)
                   for lap in laps]

        # 本次会话的段最快
        seg_sess: list[float] = []
        for k in range(3):
            vals = [s[k] for s in all_sec if k < len(s) and s[k] > 0]
            seg_sess.append(min(vals) if vals else 0.0)

        # 历史记录：配色基准用【本次更新之前】的值
        # （更新之后的值是本圈刚写进去的，拿它比较会全部变成"打平历史"）
        self._rec_key = session_key(self._sess)
        prev = getattr(self, "_prev_rec", None)
        if not prev:
            prev = get_record(self._records, self._rec_key)
        hist_lap = float(prev.get("lap") or 0.0)
        hist_sec = [float(v) for v in (prev.get("sectors") or [])]
        while len(hist_sec) < 3:
            hist_sec.append(0.0)
        # 横幅显示的是更新之后的当前记录
        rec = get_record(self._records, self._rec_key)

        # 本会话有没有刷新历史记录（用于顶部提示）
        self._session_new_record = False

        for i, lap in enumerate(laps):
            sec = all_sec[i]
            pit_lap = lap.is_pit_lap
            # 完整性诊断（valid 抓不到瞬移/暂停造成的假圈）
            bad_why = lap.integrity(self._sess.track_length) \
                if lap.valid else ""

            if lap.lap_time_s < 1:
                state = "片段"
            elif not lap.valid:
                state = "不完整"
            elif bad_why:
                state = "数据异常"
            elif best is not None and lap is best:
                state = "★ 最快"
            else:
                state = "有效"
            if pit_lap:
                state = "维修区"

            cells = [f"{lap.index}圈", fmt_laptime(lap.lap_time_s)]
            for k in range(3):
                v = sec[k] if k < len(sec) else 0.0
                cells.append(fmt_sector(v) if v > 0 else "–")
            cells.append(state)
            # 跨文件时多一列"来源"，否则不同文件的同名圈号分不清
            if cross:
                cells.append(self._lap_tags.get(id(lap), ""))

            it = QTreeWidgetItem(cells)
            # **存 Lap 对象，不存 lap.index**：跨文件后圈号会重复
            # （每个文件都有自己的第 1/2/3 圈），用 index 定位会串。
            it.setData(0, Qt.UserRole, lap)
            it.setTextAlignment(0, Qt.AlignCenter)
            for c in (1, 2, 3, 4):
                it.setTextAlignment(c, Qt.AlignRight | Qt.AlignVCenter)
            it.setTextAlignment(5, Qt.AlignCenter)
            if cross:
                it.setTextAlignment(6, Qt.AlignCenter)
                it.setForeground(6, QColor(C["text_dim"]))

            # ---- 圈速列配色 ----
            # 圈号/状态列只跟"是否维修区"走，不跟着成绩染色，
            # 否则整行全黄/全绿，反而看不清哪个数字是最快的。
            lap_col = self._grade_color(lap.lap_time_s, hist_lap,
                                        best.lap_time_s if best else 0.0,
                                        pit_lap, valid=lap.valid)
            it.setForeground(1, lap_col)
            if pit_lap:
                it.setForeground(0, QColor(C["col_pit"]))
                it.setForeground(5, QColor(C["col_pit"]))
            else:
                it.setForeground(0, QColor(C["text"]))
                it.setForeground(5, QColor(C["text_dim"]))

            # ---- 分段列配色：历史紫 > 本次绿 > 其他黄 ----
            for k in range(3):
                v = sec[k] if k < len(sec) else 0.0
                if v <= 0:
                    it.setForeground(2 + k, QColor(C["text_dim"]))
                    continue
                it.setForeground(2 + k, self._grade_color(
                    v, hist_sec[k], seg_sess[k], pit_lap, valid=lap.valid))

            self.tree.addTopLevelItem(it)

        self._update_record_banner(rec)

        diag = []
        if self._sess.warnings:
            diag.append(f"{len(self._sess.warnings)} 条数据异常")
            diag.append(self._sess.warnings[0])
        else:
            diag.append("无异常")
        # 被拒绝计入历史记录的圈
        rej = getattr(self, "_rejected", None) or []
        if rej:
            diag.append(f"{len(rej)} 圈未计入历史记录：")
            for idx, why in rej[:3]:
                diag.append(f"  {idx} {why}")
        self.lbl_diag.setText("\n".join(diag))

    # ------------------------------------------------------------ 选择
    def _selected_laps(self) -> list[Lap]:
        if not self._sess:
            return []
        out: list[Lap] = []
        # UserRole 存的是 Lap 对象本身（跨文件时圈号会重复，不能用 index）
        for it in self.tree.selectedItems():
            lap = it.data(0, Qt.UserRole)
            if isinstance(lap, Lap):
                out.append(lap)
        return out

    def _on_select(self) -> None:
        if self._quiet or not self._sess:
            return
        laps = self._selected_laps()
        if not laps:
            self.plots.draw(self._sess, [])
            self.tyres.draw(self._sess, [])
            self.gg.draw(self._sess, [])
            self.track.draw(self._sess, [])
            self.delta.draw(self._sess, [])
            self.lbl_detail.setText("（未选中）")
            return

        self._sel_laps = laps
        self.plots._solo = None
        self._draw_all(laps)
        self._fill_detail(laps)

        if self.rad_prog.isChecked() and len(laps) > 1:
            self.lbl_hint.setText("多圈已按赛道进度对齐")
        else:
            self.lbl_hint.setText("")

    def _draw_all(self, laps: list[Lap], best: Lap | None = None) -> None:
        if not self._sess:
            return
        # 跨文件：把同赛道布局的全部有效圈交给主曲线，
        # mini sector 的触发条件因此从"单次记录 ≥2 圈"变成
        # "该赛道布局累计 ≥2 圈"（2026-12-04）
        if self._group is not None:
            self.plots.set_cross_valid_laps(
                [l for _, l in self._group.valid_laps()])
        else:
            self.plots.set_cross_valid_laps([])
        # 把历史记录注入主曲线，供底部 sector 条算秒差
        self.plots._records = self._records
        self.plots.draw(self._sess, laps, best)
        self.tyres.draw(self._sess, laps)
        self.gg.draw(self._sess, laps)
        self.track.draw(self._sess, laps)
        self.delta.draw(self._sess, laps)

    # ---- 表头点击 ------------------------------------------------------
    def _on_header_clicked(self, col: int) -> None:
        if col == 0:
            self._cycle_solo(sort_key=lambda l: l.index)
        elif col == 1:
            self._cycle_solo(sort_key=lambda l: l.lap_time_s)
        elif col in (2, 3, 4):
            # 点 S1/S2/S3 表头：按该段用时循环单独显示
            k = col - 2
            track = self._sess.static.track if self._sess else ""
            self._cycle_solo(sort_key=lambda l: self._sector_of(l, k, track))
        else:
            self._toggle_state()

    def _sector_of(self, lap: Lap, k: int, track: str) -> float:
        """取某圈第 k 段用时，缺失的段排到最末。"""
        sec = lap.sectors(track)
        if k < len(sec) and sec[k] > 0:
            return sec[k]
        return float("inf")

    def _toggle_state(self) -> None:
        pool_all = self._group_laps()
        if not pool_all:
            return
        pool = [l for l in pool_all if l.valid and l.lap_time_s > 5]
        if not pool:
            return
        best = min(pool, key=lambda l: l.lap_time_s)
        if self.plots._solo is best:
            self.plots._solo = None
            self._select_quiet(pool)
            self._draw_all(pool, best)
            self.lbl_hint.setText(f"叠加 {len(pool)} 圈")
        else:
            self.plots._solo = best
            self._select_quiet([best])
            self._draw_all(pool, best)
            self.lbl_hint.setText(
                f"单独显示最快圈 {self._lap_label(best)} "
                f"{fmt_laptime(best.lap_time_s)}")

    def _lap_label(self, lap: Lap) -> str:
        """圈的显示名：跨文件时带来源短标签，否则只写圈号。"""
        tag = self._lap_tags.get(id(lap))
        return f"{tag}圈{lap.index}" if tag else f"第{lap.index}圈"

    def _tail_of(self, lap: Lap, laps: list[Lap]) -> list | None:
        """
        取某圈的 "tail"：**同一会话内**紧邻的下一圈的前 8 帧。

        `lap_sectors` 要用它来取圈末段（S3）的用时 —— 那个值游戏是在
        下一圈开头才写入 `lastSectorMs` 的（HANDOVER 6.15②）。

        **必须按会话内位置找**，不能按 `laps` 列表位置：
        跨文件时 `laps` 是多个文件拼接的，用全局下标会拿到别的文件的圈
        （2026-12-04 实测：摩纳哥两圈的 S3 都不显示）。

        找不到（本会话的最后一圈）返回 None。
        """
        # 找到这个 lap 属于哪个会话
        owner: Session | None = None
        if self._group is not None:
            for s in self._group.sessions:
                if any(l is lap for l in s.laps):
                    owner = s
                    break
        if owner is None:
            owner = self._sess
        if owner is None:
            return None
        arr = owner.laps
        for i, l in enumerate(arr):
            if l is lap:
                return arr[i + 1].frames[:8] if i + 1 < len(arr) else None
        return None

    def _cycle_solo(self, sort_key) -> None:
        laps_all = self._group_laps()
        if not laps_all:
            return
        pool = [l for l in laps_all if l.valid and l.lap_time_s > 5]
        if not pool:
            pool = [l for l in laps_all if l.lap_time_s > 1]
        if not pool:
            return
        pool = sorted(pool, key=sort_key)
        cur = self.plots._solo
        if cur is None:
            nxt = pool[0]
        else:
            try:
                i = pool.index(cur)
            except ValueError:
                i = -1
            nxt = pool[i + 1] if i + 1 < len(pool) else None

        self.plots._solo = nxt
        best = min(pool, key=lambda l: l.lap_time_s)
        if nxt is None:
            self._select_quiet(pool)
            self._draw_all(pool, best)
            self.lbl_hint.setText(f"叠加 {len(pool)} 圈")
        else:
            self._select_quiet([nxt])
            self._draw_all(pool, best)
            self.lbl_hint.setText(
                f"单独显示 {self._lap_label(nxt)} "
                f"{fmt_laptime(nxt.lap_time_s)}"
                f"    （再点表头切下一圈）")

    def _select_quiet(self, laps: list[Lap]) -> None:
        # UserRole 存的是 Lap 对象，用 id() 匹配（跨文件时圈号会重复）
        want = {id(l) for l in laps}
        self._quiet = True
        try:
            self.tree.clearSelection()
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                if id(it.data(0, Qt.UserRole)) in want:
                    it.setSelected(True)
            if laps:
                for i in range(self.tree.topLevelItemCount()):
                    it = self.tree.topLevelItem(i)
                    if id(it.data(0, Qt.UserRole)) in want:
                        self.tree.scrollToItem(it)
                        break
        finally:
            self._quiet = False

    @staticmethod
    def _grade_color(value: float, hist: float, sess_best: float,
                     pit: bool, valid: bool = True) -> QColor:
        """
        成绩配色（圈速与分段共用）。

          维修区圈   → 蓝
          刷新历史记录 → 紫
          本次会话最快 → 绿
          其他       → 黄

        无效圈/片段降到灰，避免用颜色暗示成绩。
        """
        if pit:
            return QColor(C["col_pit"])
        if value <= 0 or not valid:
            return QColor(C["text_dim"])

        # 容差取 0.5 ms：记录里存的是 round(...,3)，而 lap_time_s 是原始浮点，
        # 直接比 1e-6 会因浮点误差（如 90.12300000000001 vs 90.123）
    # 判不中"打平历史"。
        TOL = 5e-4
        # 历史记录：历史值为 0 表示还没有记录，这时本次最快也算"建立记录"
        if hist <= 0:
            if sess_best > 0 and value <= sess_best + TOL:
                return QColor(C["col_hist"])
        elif value <= hist + TOL:
            return QColor(C["col_hist"])
        if sess_best > 0 and value <= sess_best + TOL:
            return QColor(C["col_sess"])
        return QColor(C["col_slow"])

    def _update_record_banner(self, rec: dict) -> None:
        """
        在圈详情上方显示历史记录摘要。

        颜色走 QSS（两个 objectName）而不是内联样式：切换主题时内联样式
        不会更新，会留下深色主题的紫色字压在浅色卡片上。
        """
        hist_lap = float(rec["lap"] or 0.0)
        if hist_lap <= 0:
            self.lbl_record.setText("历史最快  —（本次为首次记录）")
            self.lbl_record.setObjectName("Dim")
            self.lbl_record.setStyleSheet("")
            return
        sec = [float(v) for v in (rec["sectors"] or [])]
        parts = [fmt_laptime(hist_lap)]
        for k in range(min(3, len(sec))):
            if sec[k] > 0:
                parts.append(f"S{k+1} {fmt_sector(sec[k])}")
        stamp = rec.get("updated") or ""
        self.lbl_record.setText(
            f"历史最快  {'  '.join(parts)}"
            + (f"    ({stamp})" if stamp else ""))
        self.lbl_record.setObjectName("RecordBanner")
        self.lbl_record.setStyleSheet("")

    def _fill_detail(self, laps: list[Lap]) -> None:
        if len(laps) == 1:
            l = laps[0]
            fs = l.frames
            vmax = max((f.kmh for f in fs), default=0)
            vmin = min((f.kmh for f in fs), default=0)
            gmax = max((f.gear for f in fs), default=0)
            rmax = max((f.rpm for f in fs), default=0)
            lines = [
                f"第 {l.index} 圈",
                f"用时   {fmt_laptime(l.lap_time_s)}",
                f"样本   {l.n_samples}",
                f"速度   {vmin:.0f} - {vmax:.0f} km/h",
                f"最高挡 {gmax}    最高转 {rmax}",
            ]
            # 分段时间
            if self._sess:
                # **必须用 `_tail_of` 取同一会话内的下一圈**（2026-12-04 修）：
                # 原来直接用 `self._sess.laps`，跨文件时如果当前圈属于
                # 另一个会话，`laps.index(l)` 抛 ValueError → tail=None →
                # 圈末段（S3）取不到，详情栏少一段。
                tail = self._tail_of(l, self._group_laps())
                sec = lap_sectors(l, tail, self._sess.static.track)
                if any(v > 0 for v in sec):
                    seg = "  ".join(
                        f"S{k+1} {fmt_sector(v) if v > 0 else '–'}"
                        for k, v in enumerate(sec))
                    lines.append(f"分段   {seg}")
                    # 圈末段缺失时说明原因，别让用户以为是算错了
                    if sec and len(sec) >= 3 and sec[-1] <= 0:
                        lines.append(
                            "       （S3 未记录：采集在该圈结束时停止，"
                            "游戏尚未写入末段用时）")
            if self._sess and self._sess.is_hybrid:
                chg = [f.ersCharge for f in fs]
                if chg:
                    lines.append(
                        f"电量   {min(chg)*100:.1f}% - {max(chg)*100:.1f}%")
            self.lbl_detail.setText("\n".join(lines))
        else:
            self.lbl_detail.setText(f"已选 {len(laps)} 圈（叠加对比）")

    def _select_all(self) -> None:
        self.tree.selectAll()

    def _select_best_and_solo(self) -> None:
        if not self._sess:
            return
        pool = [l for l in self._sess.laps if l.valid and l.lap_time_s > 5]
        if not pool:
            pool = [l for l in self._sess.laps if l.lap_time_s > 1]
        if not pool:
            return
        best = min(pool, key=lambda l: l.lap_time_s)
        self.plots._solo = best
        self._select_quiet([best])
        self._draw_all(pool, best)
        self.lbl_hint.setText(
            f"单独显示最快圈 第{best.index}圈 {fmt_laptime(best.lap_time_s)}")

    def _select_none(self) -> None:
        self.tree.clearSelection()

    # ------------------------------------------------------------ 退出
    def closeEvent(self, ev) -> None:                      # noqa: N802
        try:
            if getattr(self, "live_panel", None):
                self.live_panel.shutdown()
        except Exception:
            pass
        super().closeEvent(ev)


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("AC 遥测分析")
    app.setStyle("Fusion")

    # 自检用：--tab N 启动后直接切到第 N 个 Tab 并截图退出。
    # 打包后靠模拟鼠标点击 Tab 不可靠（窗口缩放/DPI 会让坐标失准），
    # 用参数驱动才是确定性的验证方式。
    args = sys.argv[1:]
    tab_idx = None
    shot_path = None
    focus_key = None
    theme_arg = None
    for i, a in enumerate(args):
        if a == "--tab" and i + 1 < len(args):
            try:
                tab_idx = int(args[i + 1])
            except ValueError:
                pass
        elif a == "--shot" and i + 1 < len(args):
            shot_path = args[i + 1]
        elif a == "--focus" and i + 1 < len(args):
            focus_key = args[i + 1]
        elif a == "--theme" and i + 1 < len(args):
            theme_arg = args[i + 1]

    # --theme light|dark|auto：启动时强制某主题并截图。
    # 必须在 App() **之前**生效（App 构造里建控件时就要用这套色板），
    # 且**不写盘** —— 这是自检路径，不该改掉用户的偏好。
    forced_theme = None
    if theme_arg:
        if theme_arg == "auto":
            forced_theme = MODE_AUTO
        else:
            forced_theme = {"浅色": MODE_LIGHT, "深色": MODE_DARK,
                            "light": MODE_LIGHT, "dark": MODE_DARK,
                            "auto": MODE_AUTO}.get(theme_arg)
        if forced_theme:
            set_mode(forced_theme)
    App._sync_app_palette()

    w = App()
    if forced_theme:
        # App.__init__ 里会按 ui_state 载入主题，这里覆盖回去
        w.apply_theme_quiet(forced_theme)
    w.show()

    if tab_idx is not None or shot_path:
        # --file：指定要打开的数据文件（子串匹配下拉框里的条目）。
        # 自检用：自动加载总是取第一个文件，未必是有数据的那个。
        file_hint = None
        for i, a in enumerate(args):
            if a == "--file" and i + 1 < len(args):
                file_hint = args[i + 1]

        def _pick_file() -> None:
            if not file_hint:
                return
            for i in range(w.cmb_file.count()):
                if file_hint.lower() in w.cmb_file.itemText(i).lower():
                    w.cmb_file.setCurrentIndex(i)
                    return

        def _snap() -> None:
            _pick_file()
            if tab_idx is not None and 0 <= tab_idx < w.stack.count():
                w.nb.setCurrentIndex(tab_idx)  # SegmentControl 同名接口
            # --focus 用于验证"点击曲线放大单图"在打包版里可用：
            # 主曲线页传 pedal/gear/ers/pwr，轮胎页传 0~5，G-G 页传 0/1。
            # 截图里应该只剩那一张图且占满整个绘图区。
            if focus_key is not None:
                QTimer.singleShot(600, _apply_focus)
                return
            QTimer.singleShot(1200, _save)

        def _apply_focus() -> None:
            try:
                k = focus_key
                if tab_idx == 0:
                    w.plots.set_focus(k)
                elif tab_idx == 1:
                    w.tyres.set_focus(int(k))
                elif tab_idx == 2:
                    w.gg.set_focus(int(k))
            except Exception as e:
                print(f"--focus 失败: {e}")
            QTimer.singleShot(900, _save)

        def _save() -> None:
            if shot_path:
                try:
                    ok = w.grab().save(shot_path)
                    print(f"--shot {'写入成功' if ok else '写入失败'}: {shot_path}")
                except Exception as e:
                    print(f"--shot 异常: {type(e).__name__}: {e}")
            app.quit()

        QTimer.singleShot(2500, _snap)

    sys.exit(app.exec())
