"""
PySide6 版实时监控页。

绘图用【预建曲线 + setData 增量刷新】，不每帧 cla() 重建坐标轴。

性能要点
--------
pyqtgraph 的 setData 只更新顶点缓冲，不重建 item 树；
matplotlib 的 cla() + 重绘要重新排版整套 axes，实测差距 10 倍以上。

线程安全
--------
采样线程只往 LiveSession 的 list 里追加 Frame；QTimer 在 GUI 线程
每 100 ms 取一次快照并刷新绘图。绘图对象绝不在采样线程里碰。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame,
                               QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from core.live import LiveError, LiveSession, game_running
from core.records import get_record, load_records, session_key
from core.session import data_dir, fmt_laptime
from .common import ers_power_kw, fill_zero, gear_text, steps_post
from .qt_plots import (_PlotBox, _brush, _empty_hint, _hide_hint, _pen,
                       _set_left_label, _style_plot, apply_plot_theme,
                       refresh_pg_config)
from .theme import C
from .dash_panel import DashPanel

DATA_DIR = data_dir()


def group_dir(static) -> Path:
    """
    按「赛道_车辆」生成保存目录，与 organize_data.py 的规则一致。

    数据目录从 2026-12-02 起按 <赛道>_<车辆>/ 分组，实时保存也要遵守，
    否则新采的文件全堆在 data/ 根目录，下拉列表又乱回去。

    ⚠ static 不完整时**不能**静默生成 `unknown_unknown/`。
    2026-12-03 实测：连上游戏那一刻赛道还在加载，static 的 track 是空串，
    保存出来落到 `data/unknown_unknown/`，用户看到的是"数据无法识别"。
    现在退回 `data/` 根目录 —— 至少回放模式的扫描能扫到，
    而且不会用一个假名字污染目录结构。
    """
    import re

    def safe(s: str) -> str:
        s = (s or "unknown").strip().lower()
        s = re.sub(r"[^a-z0-9]+", "_", s)
        return s.strip("_") or "unknown"

    if static is None:
        return DATA_DIR
    track = (static.track or "").strip()
    car = (static.carModel or "").strip()
    # 任一侧缺失就不分组：宁可放根目录，也不要冒出 unknown_unknown
    if not track or not car:
        return DATA_DIR
    cfg = safe(getattr(static, "trackConfiguration", "") or "")
    if cfg and cfg != "unknown":
        cfg = cfg[len("layout_"):] if cfg.startswith("layout_") else cfg
        track = f"{safe(track)}_{cfg}"
    else:
        track = safe(track)
    return DATA_DIR / f"{track}_{safe(car)}"

DASH = Qt.DashLine


class LivePanel(QWidget):
    """实时监控主面板。"""

    REFRESH_MS = 100
    WINDOW_S = 40.0
    # 实时页「仪表」选择栏点选某仪表：(style, 仪表名或""=内置默认)
    # 主窗口接住后写入 settings.dash_instruments[style].active 并持久化（2026-12-21）
    instrument_selected = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.live: LiveSession | None = None
        self._paused = False
        self._float = None          # 仪表悬浮窗（DashFloatWindow）
        self._dash_hidden: list[str] = []   # 仪表显示项隐藏列表（settings.dash）
        self._dash_layouts: dict = {}       # 自定义仪表预设（settings.dash_custom）
        # 仪表集合（含自定义仪表；实时页「仪表」选择栏用，2026-12-21）
        self._dash_states: dict = {"f1": {"active": "", "items": []},
                                   "gt": {"active": "", "items": []}}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        self._build_toolbar(lay)

        # 实时页两个视图（2026-12-18）：
        #   0 = 曲线视图（原 stats 卡 + 三联曲线）
        #   1 = 仪表模式（DashPanel，黑底 F1 HUD 风格）
        self._view = QStackedWidget()
        self._curve_page = QWidget()
        cv = QVBoxLayout(self._curve_page)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(4)
        self._build_stats(cv)

        self.glw = pg.GraphicsLayoutWidget()
        apply_plot_theme(self.glw)
        self.glw.ci.layout.setVerticalSpacing(10)
        cv.addWidget(self.glw, 1)

        self.dashboard = DashPanel()
        self._view.addWidget(self._curve_page)
        self._view.addWidget(self._build_dash_page())
        lay.addWidget(self._view, 1)

        self._build_plot()

        self._timer = QTimer(self)
        self._timer.setInterval(self.REFRESH_MS)
        self._timer.timeout.connect(self._tick)

    # ------------------------------------------------------------ 工具条
    def _build_toolbar(self, lay: QVBoxLayout) -> None:
        bar = QHBoxLayout()
        bar.setSpacing(8)

        self.btn_conn = QPushButton("连接游戏")
        self.btn_conn.setFixedWidth(96)
        self.btn_conn.clicked.connect(self._toggle)
        bar.addWidget(self.btn_conn)

        self.btn_save = QPushButton("保存数据")
        self.btn_save.setFixedWidth(96)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._save)
        bar.addWidget(self.btn_save)

        self.chk_autosave = QCheckBox("按圈自动存档")
        self.chk_autosave.toggled.connect(self._on_autosave)
        bar.addWidget(self.chk_autosave)

        self.chk_compare = QCheckBox("对比最快圈")
        self.chk_compare.toggled.connect(self._on_compare)
        bar.addWidget(self.chk_compare)

        # 仪表模式：第二视图（2026-12-18）
        self.chk_dash = QCheckBox("仪表模式")
        self.chk_dash.setToolTip(
            "切换为实时仪表视图：时速/计时/差距、电量条、弯道/圈数/回收、\n"
            "刹车比/ERS/引擎模式、挡位表、胎温胎压、mini sector 与 sector 条。")
        self.chk_dash.toggled.connect(self._on_dash_mode)
        bar.addWidget(self.chk_dash)

        lbl = QLabel("采样率")
        lbl.setObjectName("PlotHint")
        bar.addWidget(lbl)

        self.cmb_hz = QComboBox()
        self.cmb_hz.addItems(["10", "20", "30", "60"])
        self.cmb_hz.setCurrentText("30")
        self.cmb_hz.setFixedWidth(64)
        bar.addWidget(self.cmb_hz)

        self.var_status = QLabel("未连接")
        self.var_status.setObjectName("PlotHint")
        bar.addWidget(self.var_status)
        bar.addStretch(1)

        self.var_hint = QLabel("")
        self.var_hint.setObjectName("PlotHint")
        bar.addWidget(self.var_hint)
        lay.addLayout(bar)

    # ------------------------------------------------------------ 状态卡
    def _build_stats(self, lay: QVBoxLayout) -> None:
        card = QWidget()
        card.setObjectName("StatCard")
        card.setStyleSheet("")
        inner = QHBoxLayout(card)
        inner.setContentsMargins(14, 8, 14, 8)
        inner.setSpacing(18)

        self._stat: dict[str, QLabel] = {}
        cols = [
            ("speed", "速度", "StatSpeed", 6),
            ("gear", "挡位", "StatGear", 4),
            ("rpm", "转速", "StatRpm", 7),
            ("gas", "油门", "StatGas", 5),
            ("brake", "刹车", "StatBrake", 5),
            ("ers", "电量", "StatErs", 5),
            ("lap", "当前圈", "StatLap", 9),
            ("best", "最快圈", "StatBest", 9),
        ]
        for key, label, obj, width in cols:
            box = QVBoxLayout()
            box.setSpacing(0)
            t = QLabel(label)
            t.setObjectName("StatLabel")
            box.addWidget(t)
            v = QLabel("--")
            v.setObjectName(obj)
            v.setMinimumWidth(width * 11)
            box.addWidget(v)
            inner.addLayout(box)
            self._stat[key] = v
        inner.addStretch(1)
        lay.addWidget(card)

        self.var_env = QLabel("")
        self.var_env.setObjectName("StatLabel")
        lay.addWidget(self.var_env)

    def restyle(self) -> None:
        """
        主题切换后重绘：状态卡/曲线都要换色。

        仪表数字的颜色原本是内联样式，现在走 QSS（`QLabel#StatSpeed` 等）——
        所以这里不用重新设颜色，只要重建绘图区（坐标轴颜色写死在 PlotItem
        上）即可。
        """
        refresh_pg_config()
        apply_plot_theme(self.glw)
        if getattr(self, "_boxes", None):
            self._build_plot()
            try:
                self._redraw()
            except Exception:
                pass
        apply_plot_theme(self.glw)
        self.dashboard.update()
        if self._float is not None:
            try:
                self._float.dash.update()
            except Exception:
                pass
        self.update()

    # ------------------------------------------------------------ 视图切换
    def _build_dash_page(self) -> QWidget:
        """
        仪表模式页：左 = 仪表（占满），右 = 仪表选项栏（名字 + 预览图）。

        2026-12-18 用户要求：实时采集页仪表模式时右侧增加仪表选项栏，
        展示仪表名字+预览图（目前 F1 / GT 两种风格）。
        """
        from .dash_panel import preview_pixmap
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        h.addWidget(self.dashboard, 1)
        side = QFrame()
        side.setObjectName("Card")
        side.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 8, 8, 8)
        sl.setSpacing(8)
        t = QLabel("仪表")
        t.setObjectName("SectionTitle")
        sl.addWidget(t)
        # 仪表按钮列表：内置默认（F1 默认 / GT 默认）+ 各自定义仪表（2026-12-21 同步）
        self._dash_side = side
        self._dash_list = QWidget()
        self._dash_list.setStyleSheet("background: transparent;")
        self._dash_list_layout = QVBoxLayout(self._dash_list)
        self._dash_list_layout.setContentsMargins(0, 0, 0, 0)
        self._dash_list_layout.setSpacing(8)
        sl.addWidget(self._dash_list)
        sl.addStretch(1)
        self._dash_btns: dict = {}
        self._dash_btn_grp = None
        self._rebuild_dash_buttons()
        # 宽度按内容真实最小需要来定：原先写死 176，而按钮+内边距的
        # minhint 实测 181 → 右侧被裁 5px、预览图/文字显示不全
        # （2026-12-18 用户实测「仪表选项栏被截断」）。
        req_w = max(196, side.minimumSizeHint().width() + 4)
        # 套一层滚动区：窗口较矮时选项栏可以上下滚动，不再被裁掉 GT 项
        scroll = QScrollArea()
        scroll.setObjectName("DashSelectorScroll")
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }")
        scroll.setWidget(side)
        # 给可能的竖向滚动条预留 16px，避免它挤压内容
        scroll.setFixedWidth(req_w + 16)
        h.addWidget(scroll, 0)
        return page

    def _rebuild_dash_buttons(self) -> None:
        """重建右侧「仪表」选择栏：内置默认 + 各自定义仪表，每个按钮用该仪表自己的
        格子渲染预览图（2026-12-21：实时采集页同步自定义仪表）。"""
        from .dash_panel import preview_pixmap
        lay = getattr(self, "_dash_list_layout", None)
        side = getattr(self, "_dash_side", None)
        if lay is None or side is None:
            return
        while lay.count():
            it = lay.takeAt(0)
            wd = it.widget()
            if wd is not None:
                wd.setParent(None)
                wd.deleteLater()
        self._dash_btns = {}
        entries = []
        for style in ("f1", "gt"):
            st = self._dash_states.get(style) or {"active": "", "items": []}
            entries.append((style, "", f"{style.upper()} 默认", None))
            for it in st.get("items") or []:
                nm = str(it.get("name") or "")
                if not nm:
                    continue
                entries.append((style, nm, nm, it.get("cells") or []))
        grp = QButtonGroup(side)
        grp.setExclusive(True)
        self._dash_btn_grp = grp
        icon_w = 156
        for style, name, label, cells in entries:
            b = QToolButton(side)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            try:
                b.setIcon(QIcon(preview_pixmap(style, icon_w, cells)))
            except Exception:
                pass
            b.setIconSize(QSize(icon_w, int(round(icon_w * 239 / 359))))
            b.setText(label)
            b.setToolTip(f"{style.upper()} 仪表：{label}")
            b.setCheckable(True)
            b.setMinimumHeight(126)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            b.setStyleSheet(
                f"QToolButton {{ color: {C['text']}; background: transparent;"
                f" border: 1px solid {C['border']}; border-radius: 8px;"
                f" padding: 4px; font-size: 9pt; }}"
                f"QToolButton:checked {{ border: 2px solid {C['accent']};"
                f" background: {C['panel']}; }}")
            b.clicked.connect(
                lambda _checked=False, s=style, n=name:
                self._on_instrument_pick(s, n))
            grp.addButton(b)
            self._dash_btns[(style, name)] = b
            lay.addWidget(b)
        lay.addStretch(1)
        self._sync_dash_checks()

    def _active_name(self, style: str) -> str:
        st = self._dash_states.get(style) or {"active": "", "items": []}
        act = str(st.get("active") or "")
        return act if any(it.get("name") == act
                          for it in st.get("items") or []) else ""

    def _sync_dash_checks(self) -> None:
        """按钮勾选 = 当前风格 + 该风格活动仪表（内部状态为准）。"""
        cur_style = str(getattr(self.dashboard, "style", "f1") or "f1")
        cur_name = self._active_name(cur_style)
        for (style, name), b in (self._dash_btns or {}).items():
            try:
                b.blockSignals(True)
                b.setChecked(style == cur_style and name == cur_name)
                b.blockSignals(False)
            except Exception:
                pass

    def _layouts_from_states(self) -> dict:
        out = {}
        for style in ("f1", "gt"):
            st = self._dash_states.get(style) or {"active": "", "items": []}
            nm = str(st.get("active") or "")
            item = next((it for it in st.get("items") or []
                         if it.get("name") == nm), None)
            out[style] = item.get("cells") if item is not None else None
        return out

    def _switch_dash_now(self, style: str, name: str = "") -> None:
        """立即切换本面板/悬浮窗的仪表（风格 + 活动仪表格子）并同步勾选。"""
        style = style if style in ("f1", "gt") else "f1"
        try:
            self.dashboard.set_style(style)
        except Exception:
            pass
        layouts = self._layouts_from_states()
        self._dash_layouts = dict(layouts)
        try:
            self.dashboard.set_custom_presets(layouts)
        except Exception:
            pass
        if self._float is not None:
            try:
                self._float.dash.set_style(style)
                self._float.dash.set_custom_presets(layouts)
                self._float.dash.set_hidden_items(self._dash_hidden)
                self._float.dash.update()
            except Exception:
                pass
        self.dashboard.update()
        self._sync_dash_checks()

    def _on_instrument_pick(self, style: str, name: str = "") -> None:
        """「仪表」选择栏点击：立即切换，并发 instrument_selected 让主窗口持久化 active。"""
        style = style if style in ("f1", "gt") else "f1"
        nm = str(name or "")
        st = self._dash_states.get(style) or {"active": "", "items": []}
        if nm and not any(it.get("name") == nm for it in st.get("items") or []):
            nm = ""
        # 先在本地状态里记下（主窗口未连接/独立使用时也能正确勾选）
        st = dict(st)
        st["active"] = nm
        self._dash_states[style] = st
        self._switch_dash_now(style, nm)
        try:
            self.instrument_selected.emit(style, nm)
        except Exception:
            pass

    def _on_instrument_change(self, style: str) -> None:
        """兼容旧接口：切到该风格当前选中的仪表（无自定义则内置默认）。"""
        style = style if style in ("f1", "gt") else "f1"
        self._on_instrument_pick(style, self._active_name(style))

    def set_dash_instruments(self, states, style: str | None = None) -> None:
        """同步仪表集合（含自定义仪表）到实时页「仪表」选择栏（2026-12-21）。

        states = {"f1": {"active","items"}, "gt": {...}}；按各自定义仪表重建按钮
        （预览图用该仪表的格子），并把各风格活动仪表的格子套到主仪表与悬浮窗。
        """
        from core.dash_layout import normalize_instruments
        src = states if isinstance(states, dict) else {}
        st = {}
        for s in ("f1", "gt"):
            st[s] = normalize_instruments(src.get(s))
        self._dash_states = st
        if style in ("f1", "gt"):
            try:
                self.dashboard.set_style(style)
            except Exception:
                pass
        self.set_dash_layouts(self._layouts_from_states())
        self._rebuild_dash_buttons()

    def set_hidden_dash_items(self, hidden) -> None:
        """按设置隐藏仪表显示项（key 形如 'f1.speed' / 'gt.rpm'）；悬浮窗同步。"""
        keys = [str(x) for x in (hidden or ())]
        self._dash_hidden = keys
        try:
            self.dashboard.set_hidden_items(keys)
        except Exception:
            pass
        if self._float is not None:
            try:
                self._float.dash.set_hidden_items(keys)
                self._float.dash.update()
            except Exception:
                pass

    def set_dash_layouts(self, layouts) -> None:
        """自定义仪表预设 {style: cells|None}：同步主仪表与悬浮窗。"""
        self._dash_layouts = dict(layouts) if isinstance(layouts, dict) else {}
        try:
            self.dashboard.set_custom_presets(self._dash_layouts)
        except Exception:
            pass
        if self._float is not None:
            try:
                self._float.dash.set_custom_presets(self._dash_layouts)
                self._float.dash.update()
            except Exception:
                pass

    def _on_dash_mode(self, on: bool) -> None:
        self._view.setCurrentIndex(1 if on else 0)
        # 曲线区的空态提示层 `_empty` 是 LivePanel 的直接子控件（盖在
        # _view 之上，底色不透明），切到仪表页时必须隐藏——否则它会盖住
        # 仪表和右侧选项栏，看起来像"选项栏被截断/打开旧版"
        # （2026-12-18 用户实测）。切回曲线视图且未连接时再恢复提示。
        if on:
            _hide_hint(self)
        else:
            lbl = getattr(self, "_empty", None)
            connected = (self.live is not None
                         and bool(getattr(self.live, "connected", False)))
            if lbl is not None and not connected:
                _empty_hint(self, "未连接 —— 点「连接游戏」开始采集",
                            target=self.glw)
        if on:
            self._open_float_dash()
        else:
            self._close_float_dash()
        if on and self.live is not None:
            try:
                self.dashboard.tick(self.live)
            except Exception:
                pass
        self.dashboard.update()

    def _open_float_dash(self) -> None:
        """仪表模式：打开置顶、锁比例、可调大小的独立悬浮窗（2026-12-18）。"""
        from .dash_panel import DashFloatWindow
        if self._float is None:
            fw = DashFloatWindow()
            fw.on_closed = self._on_float_closed
            self._float = fw
        try:
            self._float.dash.set_hidden_items(self._dash_hidden)
        except Exception:
            pass
        try:
            self._float.dash.set_custom_presets(self._dash_layouts)
        except Exception:
            pass
        try:
            self._float.dash.set_style(self.dashboard.style)
        except Exception:
            pass
        self._float.show()
        self._float.raise_()
        self._float.activateWindow()
        if self.live is not None:
            try:
                fd = self._float.dash
                if self.dashboard.state == "main":
                    fd.on_connected(self.live)
                    fd.force_main()
                    fd.tick(self.live)
                elif self.dashboard.state == "loading":
                    fd.on_connected(self.live)
            except Exception:
                pass

    def _close_float_dash(self) -> None:
        fw = self._float
        self._float = None
        if fw is not None:
            fw.on_closed = None
            fw.close()

    def _on_float_closed(self) -> None:
        """用户关掉悬浮窗 → 取消「仪表模式」勾选（回到曲线视图）。"""
        self._float = None
        if self.chk_dash.isChecked():
            self.chk_dash.setChecked(False)

    # ------------------------------------------------------------ 曲线
    def _build_plot(self) -> None:
        """一次性建好所有 item，之后只 setData。"""
        self.glw.clear()
        self._boxes = {}
        b_p = _PlotBox(self.glw, 0)
        b_g = _PlotBox(self.glw, 1, right=("km/h", C["speed"]))
        b_e = _PlotBox(self.glw, 2, right=("kW", C["ers_out"]))
        self._boxes = {"pedal": b_p, "gear": b_g, "ers": b_e}

        for i, h in enumerate((110, 115, 85)):
            self.glw.ci.layout.setRowStretchFactor(i, h)

        _style_plot(b_p.pi, hide_x=True)
        _set_left_label(b_p.pi, "踏板 %")
        b_p.pi.setTitle("油门 / 刹车（最近 40 秒）", color=C["text_dim"],
                        size="9pt")
        b_p.pi.setYRange(-3, 108, padding=0)

        _style_plot(b_g.pi, hide_x=True)
        _set_left_label(b_g.pi, "挡位")
        b_g.pi.setTitle("挡位 / 速度", color=C["text_dim"], size="9pt")
        b_g.pi.setYRange(-0.5, 10.5, padding=0)

        _style_plot(b_e.pi, show_x_label=True, xlabel="时间 (s)")
        _set_left_label(b_e.pi, "电量 %")
        b_e.pi.setTitle("电量 / 放电功率", color=C["text_dim"], size="9pt")
        b_e.pi.setYRange(-3, 105, padding=0)

        b_g.pi.setXLink(b_p.pi)
        b_e.pi.setXLink(b_p.pi)

        # 空态也先把范围定死，否则 pyqtgraph 用默认 ±400 且自动加 ×0.001 前缀
        b_p.freeze_y(-3, 108)
        b_p.freeze_x(0, self.WINDOW_S)
        b_g.freeze_y(-0.5, 10.5)
        b_g.freeze_y(0, 320, right=True)
        b_e.freeze_y(-3, 105)
        b_e.freeze_y(-500, 500, right=True)

        def curve(box, color, width=1.4, alpha=1.0, vb=None, dash=False,
                  z=5):
            it = pg.PlotDataItem(
                pen=_pen(color, width, alpha, DASH if dash else Qt.SolidLine))
            it.setZValue(z)
            box.add(vb or box.vb, it)
            return it

        def fill(box, color, alpha, vb=None, z=-10):
            """
            填充用原生 fillLevel，不用 FillBetweenItem。

            FillBetweenItem 每次 setData 都重算多边形（实测 2 ms/条），
            实时页六条填充就是 12 ms；原生填充 0.056 ms。
            """
            it = pg.PlotDataItem(pen=pg.mkPen(None),
                                 brush=_brush(color, alpha), fillLevel=0.0)
            it.setZValue(z)
            box.add(vb or box.vb, it)
            return it

        self._it = {
            "gas": curve(b_p, C["gas"]),
            "brk": curve(b_p, C["brake"]),
            "spd": curve(b_g, C["speed"], vb=b_g.rvb, z=2),
            "gear": curve(b_g, C["gear_line"], 1.1, z=3),
            "chg": curve(b_e, C["ers"]),
            "kw": curve(b_e, C["ers_out"], 1.0, vb=b_e.rvb),
        }
        self._fill = {
            "gas": fill(b_p, C["gas"], 0.20),
            "brk": fill(b_p, C["brake"], 0.20),
            "spd": fill(b_g, C["speed"], 0.10, vb=b_g.rvb, z=1),
            "chg": fill(b_e, C["ers"], 0.08),
            "kw_pos": fill(b_e, C["ers_reg"], 0.20, vb=b_e.rvb),
            "kw_neg": fill(b_e, C["ers_out"], 0.20, vb=b_e.rvb),
        }

        # 对比模式的虚线参照
        self._cmp = {
            "gas": curve(b_p, C["gas"], 1.0, 0.45, dash=True, z=4),
            "brk": curve(b_p, C["brake"], 1.0, 0.45, dash=True, z=4),
            "spd": curve(b_g, C["speed_dim"], 1.0, 0.5, vb=b_g.rvb, dash=True,
                         z=1),
            "gear": curve(b_g, C["gear_line"], 0.9, 0.45, dash=True, z=2),
            "chg": curve(b_e, C["ers_reg"], 1.0, 0.45, dash=True),
        }
        for it in self._cmp.values():
            it.setVisible(False)

        self._empty = None
        # 只盖绘图区，不盖工具栏和仪表 —— 否则「连接游戏」按钮点不到
        _empty_hint(self, "未连接 —— 点「连接游戏」开始采集",
                    target=self.glw)

    # ------------------------------------------------------------ 开关
    def _on_autosave(self, on: bool) -> None:
        if not self.live:
            return
        if on:
            d = group_dir(self.live.static) / "laps"
            self.live.auto_save_dir = d
            self.var_hint.setText(f"自动存档到 {d.parent.name}/laps/")
        else:
            self.live.auto_save_dir = None
            self.var_hint.setText("已关闭自动存档")

    def _best_ref(self):
        """
        对比参照圈：优先【历史最快】（跨会话），没有才用本次会话最快。

        为什么优先历史：本次刚跑的前几圈通常不是最快，拿它当参照没意义；
        历史记录才是真正的目标。但历史圈可能来自别的文件，没有帧数据，
        所以只有它的帧能拿到时才用 —— 否则退回本次会话最快。

        返回 (lap, 来源说明)。
        """
        if not self.live:
            return None, ""

        # ① 历史记录：先看本会话里有没有那一圈（同一次采集才可能对上）
        hist_lap = 0.0
        hist_src = ""
        try:
            st = self.live.static
            if st is not None:
                fake = type("X", (), {"static": st})()
                rec = get_record(load_records(), session_key(fake))
                hist_lap = float(rec.get("lap") or 0.0)
                if hist_lap > 0:
                    hist_src = f"历史最快 {fmt_laptime(hist_lap)}"
        except Exception:
            hist_lap = 0.0

        # ② 本次会话完成的圈
        best = self.live.best_lap()
        if hist_lap > 0:
            # 会话里有没有圈速等于历史最快（容差 0.5ms）
            for lap in self.live.laps:
                if lap.valid and abs(lap.lap_time_s - hist_lap) < 5e-4:
                    return lap, hist_src
            # 历史圈不在这份数据里：若本次最快比历史还快，就用本次
            if best is not None and best.lap_time_s <= hist_lap + 5e-4:
                return best, f"本次最快 {fmt_laptime(best.lap_time_s)}"
            # 否则只能用本次最快，并说明历史圈不在本场数据里
            if best is not None:
                return best, (f"本次最快 {fmt_laptime(best.lap_time_s)}"
                              f"（历史 {fmt_laptime(hist_lap)} 不在本场数据里）")
            return None, hist_src

        if best is not None:
            return best, f"本次最快 {fmt_laptime(best.lap_time_s)}"
        return None, ""

    def _on_compare(self, on: bool) -> None:
        if on:
            best, src = self._best_ref()
            if best is None:
                self.chk_compare.blockSignals(True)
                self.chk_compare.setChecked(False)
                self.chk_compare.blockSignals(False)
                self.var_hint.setText("还没有可对比的圈")
                return
            self.var_hint.setText(
                f"对比模式：当前圈 vs 第{best.index}圈 "
                f"{fmt_laptime(best.lap_time_s)}   （{src}）")
        else:
            self.var_hint.setText("")
        self._redraw()

    # ------------------------------------------------------------ 连接
    def _toggle(self) -> None:
        if self.live and self.live.connected:
            self._disconnect()
        else:
            self._connect()

    def _connect(self) -> None:
        if not game_running():
            self.var_hint.setText("游戏未运行或未进赛道")
            QMessageBox.warning(
                self, "无法连接",
                "未检测到 acpmf_physics 共享内存。\n\n"
                "请确认：\n"
                "  1. Assetto Corsa 正在运行\n"
                "  2. 已经进入赛道（不是菜单/加载中）")
            return

        try:
            hz = float(self.cmb_hz.currentText() or 30)
        except ValueError:
            hz = 30.0
        self.live = LiveSession(sample_hz=hz)
        try:
            self.live.connect()
        except LiveError as e:
            self.var_hint.setText(f"连接失败: {e}")
            self.live = None
            return

        st = self.live.static
        self.var_env.setText(
            f"{st.carModel}   |   {st.track}"
            f"{' / ' + st.trackConfiguration if st.trackConfiguration else ''}"
            f"   |   {st.trackSplineLength:.0f} m"
            f"   |   {'ERS ' + f'{st.ersMaxJ/1e6:.1f}MJ' if st.hasHybrid else '无 ERS'}"
            f"   |   DRS {'有' if st.hasDRS else '无'}")
        if self.chk_autosave.isChecked():
            self.live.auto_save_dir = group_dir(st) / "laps"
        self.btn_conn.setText("断开")
        self.btn_save.setEnabled(True)
        self.var_status.setText("采集中")
        self.chk_compare.blockSignals(True)
        self.chk_compare.setChecked(False)
        self.chk_compare.blockSignals(False)
        self._paused = False
        _hide_hint(self)
        self._timer.start()
        # 仪表：先进入 loading 页（显示 TRACK/CAR），约 1.6s 后切主界面
        try:
            self.dashboard.on_connected(self.live)
            if self._float is not None:
                self._float.dash.on_connected(self.live)
        except Exception:
            pass

    def _disconnect(self) -> None:
        self._timer.stop()
        if self.live:
            self.live.close()
        self.btn_conn.setText("连接游戏")
        self.btn_save.setEnabled(False)
        self.var_status.setText("已断开")
        self.var_hint.setText("")
        for it in self._cmp.values():
            it.setVisible(False)
        try:
            self.dashboard.on_disconnected()
            if self._float is not None:
                self._float.dash.on_disconnected()
        except Exception:
            pass

    # ------------------------------------------------------------ 刷新
    def _tick(self) -> None:
        if not self.live or not self.live.connected:
            if self.live and self.live.error:
                self.var_status.setText(f"已断开：{self.live.error}")
                self.btn_conn.setText("连接游戏")
                self.btn_save.setEnabled(False)
                self._timer.stop()
                try:
                    if self.dashboard.state != "off":
                        self.dashboard.on_disconnected()
                    if self._float is not None and self._float.dash.state != "off":
                        self._float.dash.on_disconnected()
                except Exception:
                    pass
            return

        st = self.live.stats()
        lt = st["latest"]
        if lt is not None:
            self._stat["speed"].setText(f"{lt.kmh:.0f}")
            self._stat["gear"].setText(gear_text(lt.gear))
            self._stat["rpm"].setText(f"{lt.rpm}")
            self._stat["gas"].setText(f"{lt.gas*100:.0f}%")
            self._stat["brake"].setText(f"{lt.brake*100:.0f}%")
            self._stat["ers"].setText(
                f"{lt.ersCharge*100:.0f}%" if lt.ersCharge > 0 else "--")

            cur = self.live.current_lap_partial()
            self._stat["lap"].setText(
                fmt_laptime(cur.lap_time_s) if cur else "--")
            best = self.live.best_lap()
            self._stat["best"].setText(
                fmt_laptime(best.lap_time_s) if best else "--")

            self.var_status.setText(
                f"采集中  {st['frames']} 帧  {st['laps']} 圈")

            if self.live.auto_save_dir is not None:
                saved = self.live.flush_auto_save()
                if saved:
                    self.var_hint.setText(
                        f"已自动存档 {len(self.live.saved_laps)} 圈 → "
                        f"data/laps/{saved[-1].name}")

        try:
            self.dashboard.tick(self.live)
            if self._float is not None:
                self._float.dash.tick(self.live)
        except Exception:
            pass
        self._redraw()

    def _redraw(self) -> None:
        if not self.live:
            return
        fr = self.live.frames
        if len(fr) < 5:
            return

        t_end = fr[-1].t
        t_start = max(fr[0].t, t_end - self.WINDOW_S)
        sel = [f for f in fr if f.t >= t_start]
        if len(sel) < 3:
            return
        t = np.asarray([f.t - t_start for f in sel], dtype=float)
        gas = np.asarray([f.gas * 100 for f in sel])
        brk = np.asarray([f.brake * 100 for f in sel])
        gear = np.asarray([f.gear for f in sel], dtype=float)
        kmh = np.asarray([f.kmh for f in sel])
        chg = np.asarray([f.ersCharge * 100 for f in sel])
        maxj = (self.live.static.ersMaxJ if self.live.static else 0) or 4e6
        kw = ers_power_kw(sel, maxj)

        cmp_mode = self.chk_compare.isChecked()
        best = self._best_ref()[0] if cmp_mode else None
        if cmp_mode and best is None:
            cmp_mode = False

        self._set(self._it["gas"], t, gas)
        self._set(self._it["brk"], t, brk)
        self._set(self._it["spd"], t, kmh)
        self._set(self._it["gear"], *steps_post(t, fill_zero(gear)))

        has_ers = bool(chg.max() > 0.1)
        self._it["chg"].setVisible(has_ers)
        self._set(self._it["chg"], t, chg)

        self._fill_to(self._fill["gas"], t, gas, 0)
        self._fill_to(self._fill["brk"], t, brk, 0)
        self._fill_to(self._fill["spd"], t, kmh, 0)
        # 电量填充：**基线用 0**，与其它曲线一致（2026-12-05 修）
        # 原来填到 `min(chg)-2`，填充区浮在底部、与油门/刹车/速度的
        # 口径不一致（用户截图指出）。电量轴是 0~105%，从 0 填才表示
        # "剩余电量"，糊底的问题靠 alpha 解决。
        self._fill_to(self._fill["chg"], t if has_ers else [], chg, 0.0)

        if kw is not None and len(kw) > 2 and float(np.nanmax(np.abs(kw))) > 1:
            self._it["kw"].setVisible(True)
            self._set(self._it["kw"], t, kw)
            self._fill_to(self._fill["kw_pos"], t, np.where(kw > 0, kw, 0.0), 0)
            self._fill_to(self._fill["kw_neg"], t, np.where(kw < 0, kw, 0.0), 0)
            lim = max(50.0, float(np.percentile(np.abs(kw), 95)) * 1.15)
            self._boxes["ers"].freeze_y(-lim, lim, right=True)
        else:
            self._it["kw"].setVisible(False)
            self._fill_to(self._fill["kw_pos"], [], [], 0)
            self._fill_to(self._fill["kw_neg"], [], [], 0)

        # 对比最快圈
        for it in self._cmp.values():
            it.setVisible(False)
        if cmp_mode and best is not None:
            bf = best.frames
            bt = np.asarray([f.t - bf[0].t for f in bf], dtype=float)
            self._set(self._cmp["gas"], bt,
                      np.asarray([f.gas * 100 for f in bf]))
            self._set(self._cmp["brk"], bt,
                      np.asarray([f.brake * 100 for f in bf]))
            self._set(self._cmp["spd"], bt,
                      np.asarray([f.kmh for f in bf]))
            self._set(self._cmp["gear"], *steps_post(
                bt, fill_zero(np.asarray([f.gear for f in bf], dtype=float))))
            if max((f.ersCharge for f in bf), default=0) > 0.01:
                self._set(self._cmp["chg"], bt,
                          np.asarray([f.ersCharge * 100 for f in bf]))
            for it in self._cmp.values():
                it.setVisible(True)

        # X 范围
        if cmp_mode and best is not None:
            xmax = max(best.lap_time_s, float(t[-1])) * 1.02
            self._boxes["pedal"].freeze_x(0, max(10.0, xmax))
            self._boxes["pedal"].pi.setTitle(
                f"油门 / 刹车    当前圈 vs 最快圈 第{best.index}圈 "
                f"{fmt_laptime(best.lap_time_s)}",
                color=C["text_dim"], size="9pt")
        else:
            self._boxes["pedal"].freeze_x(
                0, max(self.WINDOW_S, float(t[-1]) * 1.02))
            self._boxes["pedal"].pi.setTitle(
                f"油门 / 刹车    窗口 {t[-1]:.0f}s / 共 {t_end:.0f}s",
                color=C["text_dim"], size="9pt")

        vmax = float(kmh.max())
        if cmp_mode and best is not None:
            vmax = max(vmax, max((f.kmh for f in best.frames), default=0))
        self._boxes["gear"].freeze_y(0, max(60.0, vmax * 1.12), right=True)

        gmax = float(np.nanmax(gear)) if len(gear) else 8.0
        if cmp_mode and best is not None:
            gmax = max(gmax, max((f.gear for f in best.frames), default=0))
        top = max(4.0, min(12.0, gmax + 1.0))
        self._boxes["gear"].freeze_y(-0.5, top + 0.5)

    @staticmethod
    def _set(item: pg.PlotDataItem, x, y) -> None:
        item.setData(x, y)

    @staticmethod
    def _fill_to(item, x, y, base: float) -> None:
        x = np.asarray(x, dtype=float)
        y = np.asarray(y, dtype=float)
        if len(x) < 2:
            item.setVisible(False)
            return
        item.setVisible(True)
        item.setFillLevel(float(base))
        item.setData(x, y)

    # ------------------------------------------------------------ 保存
    def _save(self) -> None:
        if not self.live:
            return
        st = self.live.stats()
        if st["frames"] < 10:
            self.var_hint.setText("数据太少，至少跑几秒")
            return
        # 只保存有效圈（2026-12-04）：先说明会被裁掉几圈，避免用户以为丢数据
        laps, _done, _latest = self.live.snapshot()
        ok_n = sum(1 for l in laps if self.live.lap_is_savable(l)[0])
        drop_n = len(laps) - ok_n
        if ok_n == 0:
            self.var_hint.setText(
                f"没有有效圈可保存（共 {len(laps)} 圈均不完整），"
                "请跑完一整圈再保存")
            return
        out = group_dir(self.live.static)
        out.mkdir(parents=True, exist_ok=True)
        name = f"live_{datetime.now():%Y%m%d_%H%M%S}.json"
        try:
            p = self.live.save(out / name)
        except Exception as e:
            self.var_hint.setText(f"保存失败: {e}")
            return
        tail = f"，已剔除 {drop_n} 个不完整圈" if drop_n else ""
        self.var_hint.setText(
            f"已保存 {out.name}/{name}  "
            f"({p.stat().st_size/1024:.0f} KB，{ok_n} 个有效圈{tail})")

    # ------------------------------------------------------------ 退出
    def shutdown(self) -> None:
        """关窗口时务必停掉采样线程，否则进程会挂着。"""
        self._timer.stop()
        try:
            self._close_float_dash()
        except Exception:
            pass
        try:
            if self.live:
                self.live.close()
        except Exception:
            pass
