"""仪表设置编辑器（2026-12-20 新增）。

设置页 →「仪表设置」分类：左 = 仪表实时预览（可交互），右 = 设置区：
  - 默认显示「预设组件」面板（图标 + 名称，可拖到左侧仪表内添加；双击自动放空位）
  - 点击左侧某个格子 → 右侧切换成该格子的设置表单
    （显示数据 / 标题 / 字号 / 文字颜色 / 次色 / 格子底色 / 边框颜色 / X Y 宽 高 / 删除）
  - 点击左侧空白处 → 取消选中、右侧回到预设组件面板
  - 拖动格子移动、拖右下角手柄改大小；**格子之间不允许重叠**（重叠的修改会被拒绝）
  - 「恢复默认预设」清掉自定义预设回到内置 F1/GT 默认布局
  - 当前仪表（F1 / GT）可切换编辑；修改自动保存到 records/ui_state.json 的
    settings.dash_custom（按风格各一份），实时页仪表与悬浮窗即时同步
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt, QSize, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog,
                               QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QScrollArea, QSizePolicy, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from core import dash_layout as dl
from .dash_panel import (H as DH, W as DW, _paint_cell, _sample_preview_data)

_MIME = "application/x-dash-component"


def component_pixmap(tpl: dict, max_w: int = 110, max_h: int = 46) -> QPixmap:
    """预设组件缩略图（用样例数据画该组件一次）。"""
    w = float(tpl.get("w", 60) or 60)
    h = float(tpl.get("h", 30) or 30)
    scale = min(max_w / w, max_h / h, 1.6)
    pw = max(8, int(round(w * scale)))
    ph = max(6, int(round(h * scale)))
    img = QImage(pw, ph, QImage.Format_ARGB32)
    img.fill(0xff000000)
    pt = QPainter(img)
    pt.setRenderHint(QPainter.Antialiasing, True)
    pt.scale(scale, scale)
    cell = dict(tpl)
    cell.setdefault("x", 0.0)
    cell.setdefault("y", 0.0)
    _paint_cell(pt, cell, _sample_preview_data(), None)
    pt.end()
    return QPixmap.fromImage(img)


class _PresetList(QListWidget):
    """预设组件列表：拖动时把组件下标放进自定义 MIME 数据。"""

    def mimeData(self, items):                                   # noqa: N802
        md = QMimeData()
        if items:
            row = self.row(items[0])
            md.setData(_MIME, str(row).encode("utf-8"))
        return md


class DashCanvas(QWidget):
    """左侧仪表预览/编辑画布：点击选中、拖动移动、拖右下角改大小、接收组件拖放。"""

    selected_changed = Signal(int)      # 选中下标；-1 = 空白处（取消选中）
    cells_changed = Signal()            # 移动/缩放/添加/删除完成 → 保存
    message = Signal(str)

    HANDLE = 9.0                        # 右下角缩放手柄（屏幕像素）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.cells: list = []
        self.selected = -1
        self._mode: str | None = None
        self._grab = (0.0, 0.0)
        self._orig: dict | None = None
        self._changed = False
        self._msg = ""
        self._sample = _sample_preview_data()

    # ---- 外部
    def set_cells(self, cells: list, selected: int = -1) -> None:
        self.cells = cells
        self.selected = selected if 0 <= selected < len(cells) else -1
        self.update()

    def delete_selected(self) -> bool:
        if not (0 <= self.selected < len(self.cells)):
            return False
        del self.cells[self.selected]
        self.selected = -1
        self.selected_changed.emit(-1)
        self.cells_changed.emit()
        self.update()
        return True

    # ---- 坐标（设计 359×239 → 控件坐标，等比缩放居中）
    def _view(self):
        w, h = max(1, self.width()), max(1, self.height())
        s = min(w / DW, h / DH)
        return s, (w - DW * s) / 2.0, (h - DH * s) / 2.0

    def to_design(self, pos: QPointF) -> tuple[float, float]:
        s, ox, oy = self._view()
        return (pos.x() - ox) / s, (pos.y() - oy) / s

    def cell_to_widget_rect(self, c: dict) -> QRectF:
        s, ox, oy = self._view()
        return QRectF(ox + c["x"] * s, oy + c["y"] * s,
                      c["w"] * s, c["h"] * s)

    # ---- 绘制
    def paintEvent(self, ev) -> None:                            # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(16, 16, 20))
        s, ox, oy = self._view()
        p.fillRect(QRectF(ox, oy, DW * s, DH * s), QColor(0, 0, 0))
        p.setRenderHint(QPainter.Antialiasing, True)
        p.save()
        p.translate(ox, oy)
        p.scale(s, s)
        for c in self.cells:
            _paint_cell(p, c, self._sample, None)
        p.restore()
        if 0 <= self.selected < len(self.cells):
            r = self.cell_to_widget_rect(self.cells[self.selected])
            p.setPen(QPen(QColor("#0a84ff"), 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            hs = self.HANDLE
            hr = QRectF(r.right() - hs / 2.0, r.bottom() - hs / 2.0, hs, hs)
            p.setPen(QPen(QColor("#ffffff"), 1))
            p.setBrush(QColor("#0a84ff"))
            p.drawRect(hr)
        p.end()

    # ---- 鼠标：选中 / 移动 / 缩放
    def mousePressEvent(self, ev) -> None:                       # noqa: N802
        if ev.button() != Qt.LeftButton:
            return super().mousePressEvent(ev)
        pos = ev.position()
        if 0 <= self.selected < len(self.cells):
            r = self.cell_to_widget_rect(self.cells[self.selected])
            hr = QRectF(r.right() - self.HANDLE, r.bottom() - self.HANDLE,
                        self.HANDLE * 2, self.HANDLE * 2)
            if hr.contains(pos):
                self._mode = "resize"
                self._orig = dict(self.cells[self.selected])
                self._changed = False
                self._msg = ""
                self.setFocus()
                return
        dx, dy = self.to_design(pos)
        idx = dl.hit_test(self.cells, dx, dy)
        if idx is None:
            if self.selected != -1:
                self.selected = -1
                self.selected_changed.emit(-1)
                self.update()
            return
        if idx != self.selected:
            self.selected = idx
            self.selected_changed.emit(idx)
        c = self.cells[idx]
        self._mode = "move"
        self._grab = (dx - c["x"], dy - c["y"])
        self._orig = dict(c)
        self._changed = False
        self._msg = ""
        self.setFocus()
        self.update()

    def mouseMoveEvent(self, ev) -> None:                        # noqa: N802
        if self._mode is None or not (0 <= self.selected < len(self.cells)):
            return super().mouseMoveEvent(ev)
        dx, dy = self.to_design(ev.position())
        c = self.cells[self.selected]
        if self._mode == "move":
            ok, msg = dl.move_cell(self.cells, self.selected,
                                   round(dx - self._grab[0]),
                                   round(dy - self._grab[1]))
        else:
            ok, msg = dl.resize_cell(self.cells, self.selected,
                                     round(dx - c["x"]), round(dy - c["y"]))
        if ok:
            self._changed = True
            self._msg = ""
        else:
            self._msg = msg
        self.update()

    def mouseReleaseEvent(self, ev) -> None:                     # noqa: N802
        if self._mode is None:
            return super().mouseReleaseEvent(ev)
        changed, msg = self._changed, self._msg
        self._mode = None
        self._orig = None
        self._changed = False
        self._msg = ""
        if changed:
            self.cells_changed.emit()
        elif msg:
            self.message.emit(f"未改动：{msg}")
        self.update()

    def keyPressEvent(self, ev) -> None:                         # noqa: N802
        if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if 0 <= self.selected < len(self.cells):
                self.delete_selected()
                return
        super().keyPressEvent(ev)

    # ---- 拖放：从右侧预设组件拖进来添加
    def dragEnterEvent(self, ev) -> None:                        # noqa: N802
        if ev.mimeData().hasFormat(_MIME):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev) -> None:                         # noqa: N802
        if ev.mimeData().hasFormat(_MIME):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def dropEvent(self, ev) -> None:                             # noqa: N802
        if not ev.mimeData().hasFormat(_MIME):
            ev.ignore()
            return
        try:
            idx = int(bytes(ev.mimeData().data(_MIME)).decode("utf-8"))
        except Exception:
            ev.ignore()
            return
        dx, dy = self.to_design(ev.position())
        if self.add_template_at(idx, dx, dy, center=True):
            ev.acceptProposedAction()
        else:
            ev.ignore()

    def add_template_at(self, template_idx: int, dx: float, dy: float,
                        center: bool = True) -> bool:
        """把第 template_idx 个预设组件放到设计坐标 (dx,dy)（默认以落点为中心）；
        夹紧边界后校验不重叠 —— 失败 message 提示并返回 False。"""
        comps = dl.DASH_PRESET_COMPONENTS
        if not (0 <= template_idx < len(comps)):
            return False
        tpl = comps[template_idx]
        w = float(tpl.get("w", 40) or 40)
        h = float(tpl.get("h", 24) or 24)
        x = (dx - w / 2.0) if center else dx
        y = (dy - h / 2.0) if center else dy
        cell, msg = dl.add_component(self.cells, tpl, x, y)
        if cell is None:
            self.message.emit(f"无法添加：{msg}")
            return False
        self.selected = len(self.cells) - 1
        self.selected_changed.emit(self.selected)
        self.cells_changed.emit()
        self.update()
        return True

    def add_first_free(self, template_idx: int) -> bool:
        """双击组件：在画布上找第一个空位放置。"""
        comps = dl.DASH_PRESET_COMPONENTS
        if not (0 <= template_idx < len(comps)):
            return False
        tpl = comps[template_idx]
        w = float(tpl.get("w", 40) or 40)
        h = float(tpl.get("h", 24) or 24)
        y = 0.0
        while y <= DH - h:
            x = 0.0
            while x <= DW - w:
                cell, _ = dl.add_component(self.cells, tpl, x, y)
                if cell is not None:
                    self.selected = len(self.cells) - 1
                    self.selected_changed.emit(self.selected)
                    self.cells_changed.emit()
                    self.update()
                    return True
                x += 6.0
            y += 6.0
        self.message.emit("没有足够空位，请先移动或删除格子")
        return False


class DashLayoutEditor(QWidget):
    """设置页「仪表设置」页：左侧预览画布 + 右侧设置区（预设组件 / 格子设置）。"""

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self._app = app
        self._style = "f1"
        self._cells: list = []
        self._items: list = []        # 该风格的自定义仪表列表 [{"name","cells"}]
        self._active = ""            # 当前仪表名；"" = 内置默认仪表
        self._custom = False
        self._draft_name = ""        # 新建但还没组件的空白仪表名（不保存，加组件才存）
        self._states: dict = {}      # 两种风格的仪表集合 {"f1": {...}, "gt": {...}}
        self._inst_btns: dict = {}   # (style, name) → 当前仪表按钮
        self._sel = -1
        self._loading = False
        self._form_rows: dict[str, QWidget] = {}
        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        ttl = QLabel("仪表设置")
        ttl.setObjectName("SettingsGroup")
        head.addWidget(ttl)
        head.addSpacing(12)
        head.addWidget(QLabel("当前仪表："))
        # 「当前仪表」栏 = 横向滚动的仪表按钮条（F1 默认 / F1 自定义… / GT 默认 / GT 自定义…）；
        # 新建仪表不再进下拉，而是作为按钮出现在这一栏里（2026-12-21 用户要求）
        self.inst_scroll = QScrollArea()
        self.inst_scroll.setObjectName("DashInstScroll")
        self.inst_scroll.setWidgetResizable(True)
        self.inst_scroll.setFrameShape(QFrame.NoFrame)
        self.inst_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inst_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.inst_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }")
        self.inst_scroll.setFixedHeight(52)
        self._inst_bar = QWidget()
        self._inst_bar.setStyleSheet("background: transparent;")
        self._inst_layout = QHBoxLayout(self._inst_bar)
        self._inst_layout.setContentsMargins(0, 0, 0, 0)
        self._inst_layout.setSpacing(6)
        self.inst_scroll.setWidget(self._inst_bar)
        head.addWidget(self.inst_scroll, 1)
        # 「新建仪表」按钮：紧挨当前仪表栏右侧；新仪表作为按钮追加到栏的右侧
        self.btn_new = QPushButton("新建仪表")
        self.btn_new.setMinimumHeight(30)
        self.btn_new.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid #3a3a42;"
            " border-radius: 8px; padding: 4px 14px; font-weight: 600; }"
            "QPushButton:hover { background: rgba(10, 132, 255, 0.18); }")
        self.btn_new.clicked.connect(self._new_instrument)
        head.addWidget(self.btn_new)
        self.btn_reset = QPushButton("恢复默认预设")
        self.btn_reset.clicked.connect(self._reset_default)
        head.addWidget(self.btn_reset)
        root.addLayout(head)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        lbl_inst = QLabel("当前自定义仪表：")
        lbl_inst.setObjectName("SettingName")
        row2.addWidget(lbl_inst)
        self.btn_rename = QPushButton("重命名")
        self.btn_rename.clicked.connect(self._on_rename_clicked)
        row2.addWidget(self.btn_rename)
        self.btn_del_inst = QPushButton("删除")
        self.btn_del_inst.clicked.connect(self._on_delete_inst_clicked)
        row2.addWidget(self.btn_del_inst)
        row2.addStretch(1)
        root.addLayout(row2)

        body = QHBoxLayout()
        body.setSpacing(10)

        # ---- 左：预览画布
        left = QVBoxLayout()
        left.setSpacing(4)
        hint = QLabel("点击格子进入设置 · 拖动格子移动 · 拖右下角手柄改大小 · "
                      "从右侧把组件拖到仪表内添加 · 点击空白处取消选择（删除键删格子）")
        hint.setObjectName("SettingHint")
        hint.setWordWrap(True)
        left.addWidget(hint)
        self.canvas = DashCanvas()
        self.canvas.selected_changed.connect(self._on_selected)
        self.canvas.cells_changed.connect(self._on_cells_changed)
        self.canvas.message.connect(self._msg)
        left.addWidget(self.canvas, 1)
        self.lbl_msg = QLabel("")
        self.lbl_msg.setObjectName("SettingHint")
        self.lbl_msg.setWordWrap(True)
        left.addWidget(self.lbl_msg)
        body.addLayout(left, 1)

        # ---- 右：设置区（预设组件 / 格子设置）
        self.stack = QStackedWidget()
        self.stack.setMinimumWidth(360)
        self.stack.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.stack.addWidget(self._build_presets_page())
        self.stack.addWidget(self._build_cell_page())
        body.addWidget(self.stack, 0)
        root.addLayout(body, 1)

    def _build_presets_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        t = QLabel("预设组件（拖动到左侧仪表内添加，双击自动放空位）")
        t.setObjectName("SettingsGroup")
        t.setWordWrap(True)
        v.addWidget(t)
        self.preset_list = _PresetList()
        self.preset_list.setViewMode(QListWidget.IconMode)
        self.preset_list.setIconSize(QSize(100, 44))
        self.preset_list.setGridSize(QSize(150, 92))
        self.preset_list.setResizeMode(QListWidget.Adjust)
        self.preset_list.setMovement(QListWidget.Static)
        self.preset_list.setDragEnabled(True)
        self.preset_list.setDragDropMode(QAbstractItemView.DragOnly)
        self.preset_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.preset_list.setWordWrap(True)
        self.preset_list.setSpacing(4)
        self.preset_list.setFocusPolicy(Qt.NoFocus)
        for i, tpl in enumerate(dl.DASH_PRESET_COMPONENTS):
            it = QListWidgetItem(component_pixmap(tpl), str(tpl.get("label", "")))
            it.setData(Qt.UserRole, i)
            it.setToolTip(str(tpl.get("label", "")))
            self.preset_list.addItem(it)
        self.preset_list.itemDoubleClicked.connect(self._on_preset_dclick)
        v.addWidget(self.preset_list, 1)
        return page

    def _row(self, label: str, widget: QWidget) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        l = QLabel(label)
        l.setObjectName("SettingName")
        l.setMinimumWidth(78)
        h.addWidget(l, 0)
        h.addWidget(widget, 1)
        return row

    def _color_btn(self, key: str) -> QPushButton:
        b = QPushButton("")
        b.setObjectName("SettingsClose")
        b.setFixedHeight(26)
        b.clicked.connect(lambda _c=False, k=key: self._pick_color(k))
        return b

    def _build_cell_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        t = QLabel("格子设置")
        t.setObjectName("SettingsGroup")
        v.addWidget(t)
        self.lbl_kind = QLabel("")
        self.lbl_kind.setObjectName("SettingHint")
        v.addWidget(self.lbl_kind)

        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("SettingsBody")
        form = QVBoxLayout(inner)
        form.setContentsMargins(0, 0, 8, 0)
        form.setSpacing(6)
        scroll.setWidget(inner)
        v.addWidget(scroll, 1)

        self.cmb_source = QComboBox()
        for key, label in dl.DASH_DATA_FIELDS:
            self.cmb_source.addItem(label, key)
        self.cmb_source.currentIndexChanged.connect(self._on_source_changed)
        self.ed_title = QLineEdit()
        self.ed_title.editingFinished.connect(self._on_title_changed)
        self.sp_size = QSpinBox()
        self.sp_size.setRange(4, 120)
        self.sp_size.valueChanged.connect(self._on_size_changed)
        self.sp_title_size = QSpinBox()
        self.sp_title_size.setRange(4, 60)
        self.sp_title_size.valueChanged.connect(self._on_title_size_changed)
        self.btn_fg = self._color_btn("fg")
        self.btn_fg2 = self._color_btn("fg2")
        self.btn_bg = self._color_btn("bg")
        self.btn_border = self._color_btn("border")
        self.chk_bg_empty = QCheckBox("透明")
        self.chk_bg_empty.toggled.connect(lambda v: self._on_empty("bg", v))
        self.chk_border_empty = QCheckBox("无边框")
        self.chk_border_empty.toggled.connect(
            lambda v: self._on_empty("border", v))
        self.chk_bold = QCheckBox("粗体")
        self.chk_bold.toggled.connect(self._on_bold_changed)

        # ---- RPM 刻度条：样式（GT / F1 灯珠）与 F1 三段灯珠参数（2026-12-20）----
        self.cmb_rpm_style = QComboBox()
        self.cmb_rpm_style.addItem("GT 刻度（带文字刻度）", "gt")
        self.cmb_rpm_style.addItem("F1 灯珠（无文字）", "f1")
        self.cmb_rpm_style.currentIndexChanged.connect(self._on_rpm_style_changed)
        self.cmb_rpm_shape = QComboBox()
        self.cmb_rpm_shape.addItem("圆形", "circle")
        self.cmb_rpm_shape.addItem("方形", "square")
        self.cmb_rpm_shape.currentIndexChanged.connect(self._on_rpm_shape_changed)
        # 路书：距离口径（入弯点 / 弯心）—— 2026-12-21 用户要求
        self.cmb_dist_ref = QComboBox()
        self.cmb_dist_ref.addItem("入弯点", "entry")
        self.cmb_dist_ref.addItem("弯心", "apex")
        self.cmb_dist_ref.currentIndexChanged.connect(self._on_dist_ref_changed)
        self._rpm_start: dict[int, QSpinBox] = {}
        self._rpm_end: dict[int, QSpinBox] = {}
        self._rpm_n: dict[int, QSpinBox] = {}
        self._rpm_col_btn: dict[int, QPushButton] = {}
        for _k in (1, 2, 3):
            _st = QSpinBox()
            _st.setRange(0, 100)
            _st.setSuffix("%")
            _st.setFixedWidth(72)
            if _k == 1:                 # 下限（第 1 段起点）可改
                _st.valueChanged.connect(self._on_rpm_start_changed)
            else:                       # 第 2/3 段起点 = 上一段终点（只读，自动连续）
                _st.setEnabled(False)
            _en = QSpinBox()
            _en.setRange(0, 100)
            _en.setSuffix("%")
            _en.setFixedWidth(72)
            _en.valueChanged.connect(
                lambda v, kk=_k: self._on_rpm_end_changed(kk, v))
            _nn = QSpinBox()
            _nn.setRange(1, 10)
            _nn.setFixedWidth(54)
            _nn.valueChanged.connect(
                lambda v, kk=_k: self._on_rpm_count_changed(kk, v))
            _cb = self._color_btn(f"rpm_c{_k}")
            self._rpm_start[_k] = _st
            self._rpm_end[_k] = _en
            self._rpm_n[_k] = _nn
            self._rpm_col_btn[_k] = _cb
        self._rpm_hint = QLabel(
            "量程上下限可改（0~100%），三段连续（下限 → 第一段 → 第二段 → 上限），"
            "总跨度（上限−下限）≥30%；每段灯珠 1~10 颗，总数 3~12；"
            "点亮按 rpm/max_rpm×100% 计算（低于下限全灭、达到上限全亮）")
        self._rpm_hint.setObjectName("SettingHint")
        self._rpm_hint.setWordWrap(True)

        def _rpm_row(k: int) -> QWidget:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(2)
            lb = QLabel(f"段{k}")
            lb.setObjectName("SettingName")
            lb.setFixedWidth(26)
            h.addWidget(lb)
            h.addWidget(self._rpm_start[k])
            h.addWidget(QLabel("→"))
            h.addWidget(self._rpm_end[k])
            self._rpm_col_btn[k].setFixedWidth(76)
            h.addWidget(self._rpm_col_btn[k], 1)
            h.addWidget(QLabel("×"))
            h.addWidget(self._rpm_n[k])
            return row

        self._rpm_rows = {k: _rpm_row(k) for k in (1, 2, 3)}

        # 位置 / 大小（数值微调，与拖动等价；越界/重叠会被拒绝并恢复）
        geo = QWidget()
        gh = QGridLayout(geo)
        gh.setContentsMargins(0, 0, 0, 0)
        gh.setHorizontalSpacing(6)
        gh.setVerticalSpacing(4)
        self.sp_x = QSpinBox()
        self.sp_y = QSpinBox()
        self.sp_w = QSpinBox()
        self.sp_h = QSpinBox()
        # 2×2 排列（X/Y 一行，宽/高 一行）：右侧面板只有 360 宽，4 个并排会把
        # 「位置/大小」行撑太宽/挤扁（截图发现）
        for _i, (sp, lab, lo, hi) in enumerate(
                ((self.sp_x, "X", 0, int(DW)), (self.sp_y, "Y", 0, int(DH)),
                 (self.sp_w, "宽", 1, int(DW)), (self.sp_h, "高", 1, int(DH)))):
            sp.setRange(lo, hi)
            sp.setPrefix(lab + " ")
            sp.valueChanged.connect(self._on_geom_changed)
            gh.addWidget(sp, _i // 2, _i % 2)
        self.btn_del = QPushButton("删除此格子")
        self.btn_del.clicked.connect(self._delete_clicked)
        self.lbl_form_msg = QLabel("")
        self.lbl_form_msg.setObjectName("SettingHint")
        self.lbl_form_msg.setWordWrap(True)

        self._form_rows = {
            "source": self._row("显示数据", self.cmb_source),
            "title": self._row("标题文字", self.ed_title),
            "size": self._row("字号", self.sp_size),
            "title_size": self._row("标题字号", self.sp_title_size),
            "fg": self._row("文字颜色", self.btn_fg),
            "fg2": self._row("次色", self.btn_fg2),
            "bg": self._row("格子底色", self._wrap_bg()),
            "border": self._row("边框颜色", self._wrap_border()),
            "bold": self._row("字形", self.chk_bold),
            "geo": self._row("位置 / 大小", geo),
            "rpm_style": self._row("RPM 样式", self.cmb_rpm_style),
            "rpm_shape": self._row("灯珠形状", self.cmb_rpm_shape),
            "rpm_hint": self._rpm_hint,
            "rpm_part1": self._rpm_rows[1],
            "rpm_part2": self._rpm_rows[2],
            "rpm_part3": self._rpm_rows[3],
            "dist_ref": self._row("距离口径", self.cmb_dist_ref),
        }
        for key in ("source", "title", "size", "title_size", "fg", "fg2",
                    "bg", "border", "bold", "geo", "rpm_style", "rpm_shape",
                    "rpm_hint", "rpm_part1", "rpm_part2", "rpm_part3",
                    "dist_ref"):
            form.addWidget(self._form_rows[key])
        form.addWidget(self.btn_del)
        form.addWidget(self.lbl_form_msg)
        # ---- 替换组件选项（2026-12-21，红框区）：大小偏差 ±5 的预设组件可替换，
        #      替换后保持原格子 x/y/w/h（自动缩放为与原组件相同尺寸）
        lbl_rep = QLabel("替换组件选项（可选与选定组件大小偏差：宽 ≤50 / 高 ≤20 的组件；"
                         "替换后自动缩放为与原组件相同尺寸）")
        lbl_rep.setObjectName("SettingHint")
        lbl_rep.setWordWrap(True)
        form.addSpacing(8)
        form.addWidget(lbl_rep)
        self.replace_list = QListWidget()
        self.replace_list.setViewMode(QListWidget.IconMode)
        self.replace_list.setIconSize(QSize(84, 40))
        self.replace_list.setGridSize(QSize(160, 76))
        self.replace_list.setMovement(QListWidget.Static)
        self.replace_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.replace_list.setResizeMode(QListWidget.Adjust)
        self.replace_list.setWordWrap(True)
        self.replace_list.setFocusPolicy(Qt.NoFocus)
        self.replace_list.setMaximumHeight(170)
        self.replace_list.itemDoubleClicked.connect(self._on_replace_dclick)
        form.addWidget(self.replace_list)
        self.btn_replace = QPushButton("替换为所选组件")
        self.btn_replace.clicked.connect(self._on_replace_clicked)
        form.addWidget(self.btn_replace)
        self.lbl_replace_msg = QLabel("")
        self.lbl_replace_msg.setObjectName("SettingHint")
        self.lbl_replace_msg.setWordWrap(True)
        form.addWidget(self.lbl_replace_msg)
        form.addStretch(1)
        return page

    def _wrap_bg(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        h.addWidget(self.btn_bg, 1)
        h.addWidget(self.chk_bg_empty, 0)
        return w

    def _wrap_border(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        h.addWidget(self.btn_border, 1)
        h.addWidget(self.chk_border_empty, 0)
        return w

    # ------------------------------------------------------------ 加载 / 保存
    def refresh(self) -> None:
        """重新读取当前仪表风格与自定义预设（打开设置页 / 切换分类时调用）。"""
        try:
            st = self._app.live_panel.dashboard.style
            if st in ("f1", "gt"):
                self._style = st
        except Exception:
            pass
        self._load_style()

    def showEvent(self, ev) -> None:                             # noqa: N802
        super().showEvent(ev)
        self.refresh()

    def _reload_states(self) -> None:
        """读两种风格的仪表集合（active + items），载入当前风格的选中仪表并重建按钮条。"""
        self._draft_name = ""
        try:
            self._states = {st: self._app.get_dash_instruments(st) for st in ("f1", "gt")}
        except Exception:
            self._states = {st: {"active": "", "items": []} for st in ("f1", "gt")}
        cur = self._states.get(self._style) or {"active": "", "items": []}
        self._items = cur.get("items") or []
        act = str(cur.get("active") or "")
        self._active = act if any(it.get("name") == act for it in self._items) else ""
        self._load_active_cells()
        self._sync_instrument_ui()
        self.stack.setCurrentIndex(0)
        self.lbl_msg.setText("")

    def _load_style(self) -> None:
        self._reload_states()

    def _load_active_cells(self) -> None:
        """把 self._cells 换成当前活动仪表（自定义仪表或内置默认仪表）的格子。"""
        if self._active and not any(it.get("name") == self._active
                                    for it in self._items):
            self._active = ""
        if self._active:
            it = next(it for it in self._items if it.get("name") == self._active)
            self._cells = copy.deepcopy(it["cells"])
            self._custom = True
        else:
            self._cells = dl.default_preset(self._style)["cells"]
            self._custom = False
        self._sel = -1
        self.canvas.set_cells(self._cells, -1)
        self.stack.setCurrentIndex(0)
        self.lbl_form_msg.setText("")

    def _sync_instrument_ui(self) -> None:
        """重建「当前仪表」横向滚动按钮条（F1 默认/自定义… + GT 默认/自定义…），
        并更新重命名/删除按钮可用状态；当前选中的按钮滚动到可见。"""
        self._loading = True
        try:
            while self._inst_layout.count():
                it = self._inst_layout.takeAt(0)
                w = it.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
            self._inst_btns = {}
            total_w = 0
            for st in ("f1", "gt"):
                state = self._states.get(st) or {"active": "", "items": []}
                entries = [(st, "", f"{st.upper()} 默认")]
                for it in state.get("items") or []:
                    _nm = str(it.get("name") or "")
                    entries.append((st, _nm, _nm))
                for sty, nm, label in entries:
                    b = QPushButton(label)
                    b.setCheckable(True)
                    b.setMinimumHeight(30)
                    b.setStyleSheet(
                        "QPushButton { background: transparent; border: 1px solid #3a3a42;"
                        " border-radius: 8px; padding: 3px 12px; }"
                        "QPushButton:checked { border: 2px solid #0a84ff;"
                        " background: rgba(10, 132, 255, 0.18); }")
                    b.setChecked(sty == self._style and nm == self._active)
                    b.clicked.connect(
                        lambda _c=False, s=sty, n=nm: self._on_instrument_clicked(s, n))
                    self._inst_layout.addWidget(b)
                    self._inst_btns[(sty, nm)] = b
                    total_w += max(48, b.sizeHint().width()) + 6
            self._inst_layout.addStretch(1)
            # widgetResizable=True 时用 inner 的最小宽度驱动横向滚动条
            self._inst_bar.setMinimumWidth(max(0, total_w - 6))
            cur_btn = self._inst_btns.get((self._style, self._active))
            if cur_btn is not None:
                self.inst_scroll.ensureWidgetVisible(cur_btn, 0, 0)
            self.btn_rename.setEnabled(bool(self._active))
            self.btn_del_inst.setEnabled(bool(self._active))
        finally:
            self._loading = False

    def _pick_style(self, st: str) -> None:
        """切到某风格当前选中的仪表（兼容旧接口/自检用）。"""
        if st not in ("f1", "gt"):
            return
        if st != self._style:
            self._style = st
            self._reload_states()

    def _on_instrument_clicked(self, style: str, name: str) -> None:
        """点「当前仪表」栏里的某个仪表按钮：切换风格 + 仪表。"""
        if self._loading:
            return
        style = style if style in ("f1", "gt") else "f1"
        nm = str(name or "")
        if style == self._style and nm == self._active:
            return
        st_state = self._states.get(style) or {"active": "", "items": []}
        self._items = st_state.get("items") or []
        if nm and not any(it.get("name") == nm for it in self._items):
            nm = ""
        self._style = style
        self._active = nm
        if not self._persist():
            return
        self._reload_states()
        self._msg("当前仪表：" + (self._active or f"{self._style.upper()} 默认"))

    def _select_instrument(self, style: str, name: str) -> None:
        """别名（测试/脚本用）：同 _on_instrument_clicked。"""
        self._on_instrument_clicked(style, name)

    def _persist(self) -> bool:
        """把当前风格的仪表集合（active + items）存入 settings.dash_instruments 并刷新
        实时仪表；同时更新本地两种状态缓存。**空白（无组件）仪表自动过滤不保存**
        （2026-12-21 用户要求：仅内部有组件的仪表才保存）。"""
        try:
            items = [copy.deepcopy(it) for it in self._items if it.get("cells")]
            names = {it.get("name") for it in items}
            active = self._active if self._active in names else ""
            state = {"active": active, "items": items}
            self._app.set_dash_instruments(self._style, state, persist=True)
            self._states[self._style] = state
            self._items = items
            self._active = active
            if active:
                self._draft_name = ""
            return True
        except Exception as e:
            self._msg(f"保存失败：{e}")
            return False

    def _new_instrument(self, *_a) -> None:
        """「新建仪表」：新建一个**草稿**空白仪表并切过去（按钮出现在当前仪表栏右侧），
        原有仪表全部保持不变。空白仪表**不写入 settings**（仅内部有组件才保存，2026-12-21）：
        加入第一个组件时自动保存；未加组件就切走则草稿自动丢弃。"""
        if self._draft_name and self._active == self._draft_name and not self._cells:
            self._msg("当前已是空白仪表，从右侧拖动组件开始搭建")
            return
        base = [it for it in self._items if it.get("name") != self._draft_name]
        nm = dl.new_instrument_name(base, self._style)
        self._items = copy.deepcopy(base) + [{"name": nm, "cells": []}]
        self._active = nm
        self._draft_name = nm
        self._cells = []
        self._sel = -1
        self._states[self._style] = {"active": nm,
                                     "items": copy.deepcopy(self._items)}
        # 注意：必须传 self._cells 同一列表对象（canvas 直接持有引用，
        # add_first_free 往 canvas.cells 里 append 才会同步到编辑器，否则会被当成空草稿丢掉）
        self.canvas.set_cells(self._cells, -1)
        self._sync_instrument_ui()
        self.stack.setCurrentIndex(0)
        self._msg(f"已新建空白仪表「{nm}」（未保存；加入组件后自动保存），原仪表保持不变")

    def _rename_instrument(self, new_name: str) -> bool:
        """重命名当前自定义仪表（内置默认仪表不可重命名）。"""
        if not self._active:
            self._msg("内置默认仪表不能重命名")
            return False
        nm = str(new_name or "").strip()[:40]
        if not nm:
            self._msg("仪表名称不能为空")
            return False
        if nm != self._active and any(it.get("name") == nm for it in self._items):
            self._msg(f"已有同名仪表「{nm}」，请换一个名字")
            return False
        old = self._active
        if self._draft_name and old == self._draft_name:
            for it in self._items:
                if it.get("name") == old:
                    it["name"] = nm
                    break
            self._active = nm
            self._draft_name = nm
            self._states[self._style] = {"active": nm,
                                         "items": copy.deepcopy(self._items)}
            self._sync_instrument_ui()
            self._msg(f"已重命名：「{old}」→「{nm}」")
            return True
        for it in self._items:
            if it.get("name") == old:
                it["name"] = nm
                break
        self._active = nm
        if not self._persist():
            return False
        self._sync_instrument_ui()
        self._msg(f"已重命名：「{old}」→「{nm}」")
        return True

    def _on_rename_clicked(self, *_a) -> None:
        if not self._active:
            self._msg("内置默认仪表不能重命名")
            return
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(self, "重命名仪表", "新的仪表名称：",
                                        text=self._active)
        if ok and str(text).strip():
            self._rename_instrument(text)

    def _delete_instrument(self, ask: bool = True) -> bool:
        """删除当前自定义仪表（内置默认仪表不可删）；删除后切回内置默认仪表。"""
        if not self._active:
            self._msg("内置默认仪表不能删除")
            return False
        nm = self._active
        if ask:
            from PySide6.QtWidgets import QMessageBox
            r = QMessageBox.question(
                self, "删除仪表",
                f"确定删除自定义仪表「{nm}」？内置默认预设不受影响。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return False
        self._items = [it for it in self._items if it.get("name") != nm]
        self._active = ""
        if self._draft_name == nm:
            self._draft_name = ""
            self._states[self._style] = {"active": "",
                                         "items": copy.deepcopy(self._items)}
            self._reload_states()
            self._msg(f"已删除仪表「{nm}」")
            return True
        if not self._persist():
            return False
        self._reload_states()
        self._msg(f"已删除仪表「{nm}」")
        return True

    def _on_delete_inst_clicked(self, *_a) -> None:
        self._delete_instrument(ask=True)

    def _reset_default(self) -> None:
        """切回内置默认预设（自定义仪表全部保留，不删除）。"""
        if not self._active:
            self._msg("当前已是内置默认预设")
            return
        self._active = ""
        self._draft_name = ""
        if not self._persist():
            return
        self._reload_states()
        self._msg("已切回内置默认预设（自定义仪表保留）")

    def _commit(self) -> bool:
        """把当前格子列表存入当前仪表（sanitize 后），并应用到实时仪表。

        - 空白（无组件）仪表不保存（2026-12-21 用户要求）：草稿直接丢弃；已保存的
          自定义仪表变空 → 自动删除并切回内置默认；内置默认仪表不允许清空（恢复默认）。
        - 草稿（新建空白仪表）第一次加入组件 → 自动保存。
        - 内置预设仪表（active=""）上修改 → 自动新建自定义仪表承载修改，原预设不变。
        """
        preset = dl.sanitize_preset(
            {"name": self._active or f"{self._style.upper()} 自定义",
             "cells": self._cells})
        if preset is None:
            self._msg("布局无效（没有可用格子），未保存")
            return False
        self._cells = preset["cells"]
        if self._sel >= len(self._cells):
            self._sel = len(self._cells) - 1
        # ---- 空白（无组件）仪表：不保存 / 自动删除（2026-12-21 用户要求）----
        if not self._cells:
            if self._draft_name and self._active == self._draft_name:
                _nm = self._active
                self._items = [it for it in self._items
                               if it.get("name") != _nm]
                self._active = ""
                self._draft_name = ""
                self._states[self._style] = {"active": "",
                                             "items": copy.deepcopy(self._items)}
                self.canvas.set_cells(self._cells, -1)
                self._sync_instrument_ui()
                self.stack.setCurrentIndex(0)
                self._msg(f"已丢弃空白仪表「{_nm}」（仅内部有组件的仪表才保存）")
                return True
            if self._active:
                _nm = self._active
                self._items = [it for it in self._items
                               if it.get("name") != _nm]
                self._active = ""
                if not self._persist():
                    return False
                self._reload_states()
                self._msg(f"仪表「{_nm}」已无组件 → 已自动删除（仅内部有组件的仪表才保存）")
                return True
            self._reload_states()
            self._msg("内置默认仪表不能清空（至少保留一个组件），已恢复默认预设")
            return True
        auto_new = False
        if not self._active:
            nm = dl.new_instrument_name(self._items, self._style)
            self._items = copy.deepcopy(self._items)
            self._items.append({"name": nm, "cells": copy.deepcopy(self._cells)})
            self._active = nm
            auto_new = True
        else:
            found = False
            for it in self._items:
                if it.get("name") == self._active:
                    it["cells"] = copy.deepcopy(self._cells)
                    found = True
                    break
            if not found:
                nm = dl.new_instrument_name(self._items, self._style)
                self._items.append({"name": nm, "cells": copy.deepcopy(self._cells)})
                self._active = nm
                auto_new = True
        was_draft = bool(self._draft_name and self._active == self._draft_name)
        if not self._persist():
            return False
        self._draft_name = ""
        self._custom = True
        self.canvas.set_cells(self._cells, self._sel)
        self._sync_instrument_ui()
        if auto_new:
            self._msg(f"在预设仪表上修改 → 已自动创建新仪表「{self._active}」，原预设保持不变")
        elif was_draft:
            self._msg(f"已保存仪表「{self._active}」（加入组件后自动保存）")
        return True

    # ------------------------------------------------------------ 选中 / 画布回调
    def _on_selected(self, idx: int) -> None:
        self._sel = idx
        if idx < 0 or idx >= len(self._cells):
            self._sel = -1
            self.stack.setCurrentIndex(0)
            return
        self._populate_form()
        self.stack.setCurrentIndex(1)

    def _on_cells_changed(self) -> None:
        if self._loading:
            return
        if self._commit():
            self._on_selected(self.canvas.selected)
            if self._sel < 0:
                self.stack.setCurrentIndex(0)
            self._msg("")

    def _on_preset_dclick(self, item) -> None:                   # noqa: N802
        idx = item.data(Qt.UserRole)
        try:
            self.canvas.add_first_free(int(idx))
        except Exception as e:
            self._msg(f"添加失败：{e}")

    # ------------------------------------------------------------ 表单
    def _set_color_btn(self, btn: QPushButton, value: str,
                       empty_label: str) -> None:
        if value:
            btn.setText(value)
            btn.setStyleSheet(
                f"QPushButton#SettingsClose {{ background: {value}; color: "
                + ("#000000" if QColor(value).lightness() > 140 else "#ffffff")
                + "; border: 1px solid #888; border-radius: 6px; padding: 2px 8px; }}")
        else:
            btn.setText(empty_label)
            btn.setStyleSheet("")

    def _populate_form(self) -> None:
        if not (0 <= self._sel < len(self._cells)):
            return
        c = self._cells[self._sel]
        kind = str(c.get("kind") or "")
        self.lbl_kind.setText(f"类型：{dl.KIND_LABELS.get(kind, kind)}")
        self._loading = True
        try:
            src = str(c.get("source") or "")
            i = self.cmb_source.findData(src)
            self.cmb_source.setCurrentIndex(i if i >= 0 else 0)
            self.ed_title.setText(str(c.get("title") or ""))
            self.sp_size.setValue(int(round(float(c.get("size", 16) or 16))))
            self.sp_title_size.setValue(
                int(round(float(c.get("title_size", 8) or 8))))
            self._set_color_btn(self.btn_fg, str(c.get("fg") or "#ffffff"),
                                "（默认）")
            self._set_color_btn(self.btn_fg2, str(c.get("fg2") or ""),
                                "（默认）")
            bg = str(c.get("bg") or "")
            self.chk_bg_empty.setChecked(not bg)
            self._set_color_btn(self.btn_bg, bg, "（透明）")
            bdr = str(c.get("border") or "")
            self.chk_border_empty.setChecked(not bdr)
            self._set_color_btn(self.btn_border, bdr, "（无边框）")
            self.chk_bold.setChecked(bool(c.get("bold")))
            # RPM（GT / F1 灯珠）：样式、形状、三段量程/颜色/灯珠数
            _rpm_style = str(c.get("style") or "gt") if kind == "rpm" else "gt"
            _i = self.cmb_rpm_style.findData(_rpm_style)
            self.cmb_rpm_style.setCurrentIndex(_i if _i >= 0 else 0)
            _shape = str(c.get("rpm_shape") or "circle")
            _i = self.cmb_rpm_shape.findData(_shape)
            self.cmb_rpm_shape.setCurrentIndex(_i if _i >= 0 else 0)
            _dr = str(c.get("dist_ref") or "entry")
            _i = self.cmb_dist_ref.findData(_dr)
            self.cmb_dist_ref.setCurrentIndex(_i if _i >= 0 else 0)
            _dit = dl.RPM_F1_DEFAULTS

            def _rv(key):
                v = c.get(key, _dit[key])
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return float(_dit[key])

            _lo = _rv("rpm_lo")
            _hi = _rv("rpm_hi")
            _e1 = _rv("rpm_end1")
            _e2 = _rv("rpm_end2")
            _bounds = {1: (_lo, _e1), 2: (_e1, _e2), 3: (_e2, _hi)}
            for _k in (1, 2, 3):
                _s0, _s1 = _bounds[_k]
                self._rpm_start[_k].setValue(int(round(_s0)))
                self._rpm_end[_k].setValue(int(round(_s1)))
                # 段1起点=下限(可改)、段3终点=上限(可改)、段1/2终点可改；其余只读自动接续
                self._rpm_start[_k].setEnabled(_k == 1)
                self._rpm_end[_k].setEnabled(True)
                self._rpm_n[_k].setValue(int(c.get(
                    f"rpm_n{_k}", _dit[f"rpm_n{_k}"]) or _dit[f"rpm_n{_k}"]))
                self._set_color_btn(
                    self._rpm_col_btn[_k],
                    str(c.get(f"rpm_c{_k}") or _dit[f"rpm_c{_k}"]), "（默认）")
            mw, mh = dl.min_size(kind)
            self.sp_x.setRange(0, max(0, int(DW - c["w"])))
            self.sp_y.setRange(0, max(0, int(DH - c["h"])))
            self.sp_w.setRange(int(mw), int(DW))
            self.sp_h.setRange(int(mh), int(DH))
            self.sp_x.setRange(0, int(DW))
            self.sp_y.setRange(0, int(DH))
            self.sp_x.setValue(int(round(float(c["x"]))))
            self.sp_y.setValue(int(round(float(c["y"]))))
            self.sp_w.setValue(int(round(float(c["w"]))))
            self.sp_h.setValue(int(round(float(c["h"]))))
        finally:
            self._loading = False
        _rpm_f1 = kind == "rpm" and str(c.get("style") or "gt") == "f1"
        shown = {
            "source": kind in ("text", "card", "bar_v", "bar_h", "gear_big"),
            "title": kind in ("card", "text"),
            "size": kind in ("text", "card", "gear_table", "tyres_f1",
                             "gear_big"),
            "title_size": kind == "card",
            "fg": not _rpm_f1,
            "fg2": kind in ("card", "gear_table", "tyres_f1", "roadbook"),
            "bg": kind in ("text", "card", "bar_v", "bar_h", "gear_big",
                           "roadbook"),
            "border": kind in ("text", "gear_big", "roadbook"),
            "bold": kind == "text",
            "geo": True,
            "rpm_style": kind == "rpm",
            "rpm_shape": _rpm_f1,
            "rpm_hint": _rpm_f1,
            "rpm_part1": _rpm_f1,
            "rpm_part2": _rpm_f1,
            "rpm_part3": _rpm_f1,
            "dist_ref": kind == "roadbook",
        }
        for key, row in self._form_rows.items():
            row.setVisible(shown.get(key, True))
        self._populate_replace(c)
        self.lbl_form_msg.setText("")

    def _populate_replace(self, c: dict) -> None:
        """填充「替换组件选项」：只列与选定格子宽高偏差都在 ±5 内的模板。"""
        self.replace_list.clear()
        cands = dl.replace_candidates(c)
        for ti in cands:
            tpl = dl.DASH_PRESET_COMPONENTS[ti]
            label = str(tpl.get("label", ""))
            tw = float(tpl.get("w", 0) or 0)
            th = float(tpl.get("h", 0) or 0)
            it = QListWidgetItem(component_pixmap(tpl, 84, 40),
                                 f"{label}\n{tw:.0f}×{th:.0f}")
            it.setData(Qt.UserRole, int(ti))
            it.setToolTip(f"{label}（{tw:.0f}×{th:.0f}）")
            self.replace_list.addItem(it)
        self.btn_replace.setEnabled(bool(cands))
        self.lbl_replace_msg.setText(
            "" if cands else
            "没有大小偏差在范围内（宽差 ≤50、高差 ≤20）的可替换组件")

    def _replace_selected_with(self, tpl_index: int) -> bool:
        """用第 tpl_index 个预设组件替换选中格子：保持原 x/y/w/h/id（同尺寸）。"""
        if not (0 <= self._sel < len(self._cells)):
            return False
        tpls = dl.DASH_PRESET_COMPONENTS
        if not (0 <= tpl_index < len(tpls)):
            return False
        ok, msg = dl.replace_component(self._cells, self._sel, tpls[tpl_index])
        if not ok:
            self._form_msg(f"替换失败：{msg}")
            return False
        if self._commit():
            self._populate_form()
            self._msg("已替换组件（保持原位置与原尺寸）")
        return True

    def _on_replace_clicked(self, *_a) -> None:
        it = self.replace_list.currentItem()
        if it is None:
            self._form_msg("先在列表里选一个组件")
            return
        self._replace_selected_with(int(it.data(Qt.UserRole)))

    def _on_replace_dclick(self, item) -> None:
        self._replace_selected_with(int(item.data(Qt.UserRole)))

    def _form_msg(self, text: str) -> None:
        self.lbl_form_msg.setText(text)
        self._msg(text)

    def _msg(self, text: str) -> None:
        self.lbl_msg.setText(text)

    def _on_rpm_style_changed(self, *_a) -> None:
        if self._loading:
            return
        self._apply_prop("style", self.cmb_rpm_style.currentData())

    def _on_rpm_shape_changed(self, *_a) -> None:
        if self._loading:
            return
        self._apply_prop("rpm_shape", self.cmb_rpm_shape.currentData())

    def _on_dist_ref_changed(self, *_a) -> None:
        if self._loading:
            return
        self._apply_prop("dist_ref", self.cmb_dist_ref.currentData())

    def _on_rpm_end_changed(self, k: int, v: int) -> None:
        if self._loading or not (0 <= self._sel < len(self._cells)):
            return
        key = "rpm_hi" if k == 3 else f"rpm_end{k}"
        ok, msg = dl.set_prop(self._cells, self._sel, key, float(v))
        if not ok:
            self._populate_form()
            self._form_msg(msg)
            return
        if self._commit():
            self._populate_form()
        self._form_msg("")

    def _on_rpm_start_changed(self, v: int) -> None:
        """段 1 起点 = 量程下限（rpm_lo，可改；第 2/3 段起点只读自动接续）。"""
        if self._loading or not (0 <= self._sel < len(self._cells)):
            return
        ok, msg = dl.set_prop(self._cells, self._sel, "rpm_lo", float(v))
        if not ok:
            self._populate_form()
            self._form_msg(msg)
            return
        if self._commit():
            self._populate_form()
        self._form_msg("")

    def _on_rpm_count_changed(self, k: int, v: int) -> None:
        if self._loading or not (0 <= self._sel < len(self._cells)):
            return
        ok, msg = dl.set_prop(self._cells, self._sel, f"rpm_n{k}", int(v))
        if not ok:
            self._populate_form()
            self._form_msg(msg)
            return
        if self._commit():
            self._populate_form()
        self._form_msg("")

    def _apply_prop(self, key: str, value) -> None:
        if self._loading or not (0 <= self._sel < len(self._cells)):
            return
        ok, msg = dl.set_prop(self._cells, self._sel, key, value)
        if not ok:
            self._form_msg(msg)
            self._populate_form()
            return
        if self._commit():
            self._populate_form()

    def _on_source_changed(self, *_a) -> None:
        if self._loading:
            return
        key = self.cmb_source.currentData()
        self._apply_prop("source", key)

    def _on_title_changed(self) -> None:
        if self._loading:
            return
        self._apply_prop("title", self.ed_title.text().strip())

    def _on_size_changed(self, v) -> None:
        if self._loading:
            return
        self._apply_prop("size", float(v))

    def _on_title_size_changed(self, v) -> None:
        if self._loading:
            return
        self._apply_prop("title_size", float(v))

    def _on_bold_changed(self, v) -> None:
        if self._loading:
            return
        self._apply_prop("bold", bool(v))

    def _on_empty(self, key: str, checked: bool) -> None:
        if self._loading:
            return
        if checked:
            self._apply_prop(key, "")
        else:
            self._pick_color(key)

    def _pick_color(self, key: str) -> None:
        if not (0 <= self._sel < len(self._cells)):
            return
        cur = str(self._cells[self._sel].get(key) or "") or "#ffffff"
        col = QColorDialog.getColor(QColor(cur), self, "选择颜色")
        if not col.isValid():
            return
        if key in ("bg", "border"):
            self._loading = True
            try:
                (self.chk_bg_empty if key == "bg"
                 else self.chk_border_empty).setChecked(False)
            finally:
                self._loading = False
        self._apply_prop(key, col.name())

    def _on_geom_changed(self, *_a) -> None:
        if self._loading or not (0 <= self._sel < len(self._cells)):
            return
        c = self._cells[self._sel]
        old = (c["x"], c["y"], c["w"], c["h"])
        ok, msg = dl.resize_cell(self._cells, self._sel,
                                 self.sp_w.value(), self.sp_h.value(),
                                 self.sp_x.value(), self.sp_y.value())
        if not ok:
            self._form_msg(f"改动被拒绝：{msg}")
            self._loading = True
            try:
                self.sp_x.setValue(int(round(old[0])))
                self.sp_y.setValue(int(round(old[1])))
                self.sp_w.setValue(int(round(old[2])))
                self.sp_h.setValue(int(round(old[3])))
            finally:
                self._loading = False
            return
        self._form_msg("")
        if self._commit():
            self._populate_form()

    def _delete_clicked(self) -> None:
        if self.canvas.delete_selected():
            self._sel = -1
            self.stack.setCurrentIndex(0)
            self._msg("已删除格子")
