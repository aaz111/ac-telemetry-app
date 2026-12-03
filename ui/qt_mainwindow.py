"""
PySide6 主窗口：顶部信息卡 + 左侧圈次列表（含 S1/S2/S3）+ 右侧 Tab 页。
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox,
                               QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMenu, QPushButton, QRadioButton,
                               QSizePolicy, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from core.records import (get_record, load_records, save_records,
                          session_key, update_record)
from core.session import (Lap, Session, app_root, data_dir, fmt_laptime,
                          fmt_sector, lap_sectors, load_session)
from .delta_panel import DeltaPanel
from .qt_live_panel import LivePanel
from .qt_plots import GGPanel, PlotPanel, TyrePanel
from .theme import C, COL_HIST, COL_PIT, COL_SESS, COL_SLOW
from .track_panel import TrackPanel

DATA_DIR = data_dir()
EXPORT_DIR = app_root() / "exports"

UI_FONT = "Microsoft YaHei UI"
MONO_FONT = "Consolas"


def _qss() -> str:
    return f"""
    QWidget {{ background:{C['bg']}; color:{C['text']};
               font-family:'{UI_FONT}'; font-size:9pt; }}
    QLabel {{ background:transparent; }}
    QFrame#Card {{ background:{C['panel']}; border-radius:4px; }}
    QPushButton {{ background:{C['panel2']}; color:{C['text']};
                   border:1px solid {C['border']}; border-radius:3px;
                   padding:4px 10px; font-size:8pt; }}
    QPushButton:hover {{ background:{C['border']}; }}
    QPushButton:pressed {{ background:{C['accent']}; color:#0d1015; }}
    QPushButton:disabled {{ color:{C['text_dim']}; background:{C['panel']}; }}
    QRadioButton {{ color:{C['text']}; font-size:8pt; spacing:6px; }}
    QRadioButton::indicator {{ width:12px; height:12px;
                              border:1px solid {C['border']};
                              border-radius:6px; background:{C['panel2']}; }}
    QRadioButton::indicator:checked {{ background:{C['accent']};
                                      border-color:{C['accent']}; }}
    QCheckBox {{ color:{C['text']}; font-size:8pt; spacing:6px; }}
    QCheckBox::indicator {{ width:12px; height:12px; border-radius:2px;
                           border:1px solid {C['border']};
                           background:{C['panel2']}; }}
    QCheckBox::indicator:checked {{ background:{C['accent']};
                                   border-color:{C['accent']}; }}
    QComboBox {{ background:{C['panel2']}; color:{C['text']};
                border:1px solid {C['border']}; border-radius:3px;
                padding:2px 6px; font-size:8pt; }}
    QComboBox::drop-down {{ border:none; width:16px; }}
    QComboBox QAbstractItemView {{ background:{C['panel2']};
                                  color:{C['text']};
                                  selection-background-color:{C['accent']};
                                  selection-color:#0d1015; }}
    QTabWidget::pane {{ border:none; background:{C['bg']}; }}
    QTabBar::tab {{ background:{C['panel2']}; color:{C['text_dim']};
                   padding:6px 16px; margin-right:2px;
                   border-top-left-radius:3px;
                   border-top-right-radius:3px; font-size:8pt; }}
    QTabBar::tab:selected {{ background:{C['panel']}; color:{C['accent']}; }}
    QTabBar::tab:hover {{ color:{C['text']}; }}
    QTreeWidget {{ background:{C['panel']}; color:{C['text']};
                  border:none; outline:none;
                  font-family:'{MONO_FONT}'; font-size:9pt; }}
    QTreeWidget::item {{ height:22px; }}
    QTreeWidget::item:selected {{ background:{C['accent']}; color:#0d1015; }}
    QHeaderView::section {{ background:{C['panel2']}; color:{C['text_dim']};
                           border:none; padding:4px;
                           font-family:'{UI_FONT}'; font-size:8pt; }}
    QMenu {{ background:{C['panel2']}; color:{C['text']};
            border:1px solid {C['border']}; }}
    QMenu::item {{ padding:4px 18px; font-size:8pt; }}
    QMenu::item:selected {{ background:{C['accent']}; color:#0d1015; }}
    QScrollBar:vertical {{ background:{C['bg']}; width:10px; }}
    QScrollBar::handle:vertical {{ background:{C['border']};
                                  border-radius:5px; min-height:20px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height:0; }}
    """


class App(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("AC 遥测分析")
        self.resize(1500, 920)
        self.setMinimumSize(1150, 720)

        self._sess: Session | None = None
        self._sessions: dict[str, Session] = {}
        self._files: list[tuple[str, Path]] = []
        self._cur_path: Path | None = None
        self._sel_laps: list[Lap] = []
        self._quiet = False
        # 历史最快记录（跨会话，存 data/records.json）
        self._records: dict = load_records()
        self._rec_key: str = ""
        self._session_new_record = False

        self._build()
        self.setStyleSheet(_qss())
        QTimer.singleShot(80, self._autoload)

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
        left.setFixedWidth(392)
        body.addWidget(left, 0)

        body.addWidget(self._build_right(), 1)

    def _build_top(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        inner = QHBoxLayout(card)
        inner.setContentsMargins(14, 10, 14, 10)
        inner.setSpacing(18)

        # 左：选择文件
        sel = QVBoxLayout()
        sel.setSpacing(2)
        t = QLabel("数据文件")
        t.setStyleSheet(f"color:{C['text_dim']};font-size:7pt;")
        sel.addWidget(t)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.cmb_file = QComboBox()
        self.cmb_file.setMinimumWidth(280)
        self.cmb_file.setFont(QFont(MONO_FONT, 9))
        self.cmb_file.currentTextChanged.connect(self._on_file_changed)
        row.addWidget(self.cmb_file)
        btn = QPushButton("重新扫描")
        btn.clicked.connect(self._scan_files)
        row.addWidget(btn)

        self.btn_export = QPushButton("导出 ▾")
        self.btn_export.setMinimumWidth(78)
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
        inner.addLayout(sel)

        # 中：大数字
        self._big: dict[str, QLabel] = {}
        for key, label, color in (
            ("track", "赛道", C["accent"]),
            ("car", "车辆", C["text"]),
            ("len", "赛道长度", C["text"]),
            ("laps", "完整圈", C["text"]),
            ("best", "最快圈", C["speed"]),
        ):
            box = QVBoxLayout()
            box.setSpacing(0)
            t = QLabel(label)
            t.setStyleSheet(f"color:{C['text_dim']};font-size:7pt;")
            box.addWidget(t)
            v = QLabel("-")
            v.setFont(QFont(MONO_FONT, 11, QFont.Bold))
            v.setStyleSheet(f"color:{color};")
            box.addWidget(v)
            inner.addLayout(box)
            self._big[key] = v

        inner.addStretch(1)

        # 右：状态标签
        self._badges: dict[str, QLabel] = {}
        for key in ("hybrid", "drs", "mode"):
            lbl = QLabel("-")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setFont(QFont(UI_FONT, 8))
            lbl.setStyleSheet(
                f"background:{C['panel2']};color:{C['text_dim']};"
                f"border-radius:3px;padding:3px 8px;")
            inner.addWidget(lbl)
            self._badges[key] = lbl

        return card

    def _build_left(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        title = QLabel("圈次")
        title.setStyleSheet(f"color:{C['accent']};font-size:10pt;"
                            f"font-weight:bold;")
        lay.addWidget(title)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["圈", "用时", "S1", "S2", "S3", "状态"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setFont(QFont(MONO_FONT, 8))
        hdr = self.tree.header()
        # 圈/用时/S1-S3 全部按内容固定宽，剩下的都给状态列
        for c in (0, 1, 2, 3, 4):
            hdr.setSectionResizeMode(c, QHeaderView.Fixed)
        hdr.setSectionResizeMode(5, QHeaderView.Stretch)
        self.tree.setColumnWidth(0, 34)
        self.tree.setColumnWidth(1, 74)
        for c in (2, 3, 4):
            self.tree.setColumnWidth(c, 54)
        hdr.setSectionsClickable(True)
        hdr.sectionClicked.connect(self._on_header_clicked)
        self.tree.itemSelectionChanged.connect(self._on_select)
        lay.addWidget(self.tree, 1)

        quick = QHBoxLayout()
        quick.setSpacing(4)
        for text, slot in (("全选", self._select_all),
                           ("仅最快圈", self._select_best_and_solo),
                           ("清空", self._select_none)):
            b = QPushButton(text)
            b.setMinimumHeight(26)
            b.setMinimumWidth(72)
            b.clicked.connect(slot)
            quick.addWidget(b, 1)
        lay.addLayout(quick)

        tip = QLabel("点表头「圈」/「用时」/「S1·S2·S3」: 逐圈单独显示，再点回叠加\n"
                     "点表头「状态」: 叠加 ⇄ 只看最快圈")
        tip.setStyleSheet(f"color:{C['text_dim']};font-size:7pt;")
        lay.addWidget(tip)

        # 历史最快记录
        self.lbl_record = QLabel("历史最快  —")
        self.lbl_record.setWordWrap(True)
        self.lbl_record.setStyleSheet(
            f"color:{C['text_dim']};font-size:8pt;")
        lay.addWidget(self.lbl_record)

        # 配色图例
        legend = QLabel(
            f"<span style='color:{COL_HIST}'>■</span> 历史最快　"
            f"<span style='color:{COL_SESS}'>■</span> 本次最快　"
            f"<span style='color:{COL_SLOW}'>■</span> 未刷新　"
            f"<span style='color:{COL_PIT}'>■</span> 维修区")
        legend.setTextFormat(Qt.RichText)
        legend.setStyleSheet(f"font-size:7pt;")
        lay.addWidget(legend)

        dtitle = QLabel("圈详情")
        dtitle.setStyleSheet(f"color:{C['accent']};font-size:10pt;"
                             f"font-weight:bold;")
        lay.addWidget(dtitle)
        self.lbl_detail = QLabel("（选中圈次查看）")
        self.lbl_detail.setFont(QFont(MONO_FONT, 9))
        self.lbl_detail.setStyleSheet(f"color:{C['text_dim']};")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.lbl_detail.setMinimumHeight(96)
        lay.addWidget(self.lbl_detail)

        stitle = QLabel("诊断")
        stitle.setStyleSheet(f"color:{C['accent']};font-size:10pt;"
                             f"font-weight:bold;")
        lay.addWidget(stitle)
        self.lbl_diag = QLabel("-")
        self.lbl_diag.setWordWrap(True)
        self.lbl_diag.setStyleSheet(f"color:{C['ers_reg']};font-size:7pt;")
        self.lbl_diag.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(self.lbl_diag)

        return card

    def _build_right(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        lbl = QLabel("X 轴")
        lbl.setStyleSheet(f"color:{C['text_dim']};font-size:8pt;")
        bar.addWidget(lbl)

        self.rad_time = QRadioButton("圈内时间")
        self.rad_time.setChecked(True)
        self.rad_time.toggled.connect(self._on_xmode)
        bar.addWidget(self.rad_time)

        self.rad_prog = QRadioButton("赛道进度")
        self.rad_prog.toggled.connect(self._on_xmode)
        bar.addWidget(self.rad_prog)

        self.lbl_hint = QLabel("")
        self.lbl_hint.setStyleSheet(f"color:{C['text_dim']};font-size:8pt;")
        bar.addWidget(self.lbl_hint)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.nb = QTabWidget()
        self.nb.setDocumentMode(True)
        lay.addWidget(self.nb, 1)

        self.plots = PlotPanel()
        self.nb.addTab(self.plots, "  主曲线  ")
        self.tyres = TyrePanel()
        self.nb.addTab(self.tyres, "  轮胎  ")
        self.gg = GGPanel()
        self.nb.addTab(self.gg, "  G-G  ")
        self.track = TrackPanel()
        self.nb.addTab(self.track, "  赛道俯视  ")
        self.delta = DeltaPanel()
        self.nb.addTab(self.delta, "  差值  ")
        self.live_panel = LivePanel()
        self.nb.addTab(self.live_panel, "  ● 实时  ")

        return wrap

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
                w = self.nb.currentWidget()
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
    def _on_xmode(self) -> None:
        mode = "progress" if self.rad_prog.isChecked() else "time"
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
            import json as _json
            with path.open("r", encoding="utf-8", errors="ignore") as f:
                head = f.read(200_000)
            # static_hex 可能很长，直接解析整个头部的 json 片段不可靠，
            # 用正则抠出 static_hex 的值
            import re
            m = re.search(r'"static_hex"\s*:\s*"([0-9a-fA-F]+)"', head)
            if not m:
                return ""
            from core.structures import parse_static
            st = parse_static(bytes.fromhex(m.group(1)))
            if not (st.track or st.carModel):
                return ""
            cfg = (st.trackConfiguration or "").strip()
            name = st.track or "?"
            if cfg:
                name = f"{name}/{cfg}"
            return f"{name}|{st.carModel or '?'} · {path.name}"
        except Exception:
            return ""

    def _scan_files(self) -> list[tuple[str, Path]]:
        """
        递归扫描 data/，返回 [(显示名, 路径)]。

        新结构是 `data/<赛道>_<车辆>/*.json`，显示名带分组前缀，
        这样下拉里一眼能看出是哪个赛道哪台车。
        老结构（data 根目录直接放 json）也继续支持。
        """
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        out: list[tuple[str, Path]] = []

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
                        out.append((real, f))
                        continue
                out.append((f"{sub.name} / {rel.name}", f))
        # data 根目录下的（兼容老结构）
        for f in sorted(DATA_DIR.glob("*.json")):
            # 用文件自带的 static 反查赛道/车辆，显示名带真实信息 ——
            # 否则根目录下的文件在下拉里只有时间戳，分不清是哪条赛道
            label = self._label_from_static(f)
            out.append((label or f.name, f))

        cur = self._cur_path
        self.cmb_file.blockSignals(True)
        self.cmb_file.clear()
        if out:
            for label, _ in out:
                self.cmb_file.addItem(label)
            # 尽量保持原来选中的文件
            if cur is not None:
                for i, (_, p) in enumerate(out):
                    if p == cur:
                        self.cmb_file.setCurrentIndex(i)
                        break
        else:
            self.cmb_file.addItem("(data 目录下没有 json)")
        self.cmb_file.blockSignals(False)
        self._files = out
        return out

    def _autoload(self) -> None:
        files = self._scan_files()
        if files:
            self.cmb_file.setCurrentIndex(0)
            self._load_selected()

    def _on_file_changed(self, name: str) -> None:
        if name and not name.startswith("("):
            self._load_selected()

    def _load_selected(self) -> None:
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
        self._cur_path = path

        key = str(path)
        try:
            if key not in self._sessions:
                self._sessions[key] = load_session(path)
            self._sess = self._sessions[key]
        except Exception as e:
            self.lbl_detail.setText(f"载入失败：{e}")
            return

        self._update_records()
        self._fill_info()
        self._fill_laps()

        best = self._pick(self._sess.laps)
        target = best
        if target is None:
            cand = [l for l in self._sess.laps if l.n_samples > 5]
            target = cand[0] if cand else None
        if target is not None:
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                if it.data(0, Qt.UserRole) == target.index:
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
                lbl.setStyleSheet(
                    f"background:{color};color:#0d1015;border-radius:3px;"
                    f"padding:3px 8px;font-weight:bold;")
            else:
                lbl.setStyleSheet(
                    f"background:{C['panel2']};color:{C['text_dim']};"
                    f"border-radius:3px;padding:3px 8px;")

        badge("hybrid", "ERS/KERS", s.is_hybrid, C["ers"])
        badge("drs", "DRS", bool(s.static.hasDRS), C["accent"])
        badge("mode", f"{s.rate_hz:.0f}Hz", True, C["panel2"])

    def _update_records(self) -> None:
        """
        把本次会话的有效圈喂进历史记录，有刷新就落盘。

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
        laps = self._sess.laps
        track = self._sess.static.track
        track_len = self._sess.track_length

        # 更新前的历史值（配色基准）
        self._prev_rec = get_record(self._records, key)

        any_new = False
        self._rejected: list[tuple[int, str]] = []
        for i, lap in enumerate(laps):
            if not lap.valid or lap.lap_time_s <= 5:
                continue
            if lap.is_pit_lap:
                continue
            why = lap.integrity(track_len)
            if why:
                self._rejected.append((lap.index, why))
                continue
            tail = laps[i + 1].frames[:8] if i + 1 < len(laps) else None
            sec = lap_sectors(lap, tail, track)
            _, changed = update_record(self._records, key, lap.lap_time_s,
                                       sec, lap.index)
            any_new = any_new or changed

        self._session_new_record = any_new
        if any_new:
            save_records(self._records)

    def _fill_laps(self) -> None:
        self.tree.clear()
        if not self._sess:
            return
        best = self._pick(self._sess.laps)
        track = self._sess.static.track
        laps = self._sess.laps

        # 每圈的 S1/S2/S3
        all_sec = []
        for i, lap in enumerate(laps):
            tail = laps[i + 1].frames[:8] if i + 1 < len(laps) else None
            all_sec.append(lap_sectors(lap, tail, track))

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

            it = QTreeWidgetItem(cells)
            it.setData(0, Qt.UserRole, lap.index)
            it.setTextAlignment(0, Qt.AlignCenter)
            for c in (1, 2, 3, 4):
                it.setTextAlignment(c, Qt.AlignRight | Qt.AlignVCenter)
            it.setTextAlignment(5, Qt.AlignCenter)

            # ---- 圈速列配色 ----
            # 圈号/状态列只跟"是否维修区"走，不跟着成绩染色，
            # 否则整行全黄/全绿，反而看不清哪个数字是最快的。
            lap_col = self._grade_color(lap.lap_time_s, hist_lap,
                                        best.lap_time_s if best else 0.0,
                                        pit_lap, valid=lap.valid)
            it.setForeground(1, lap_col)
            if pit_lap:
                it.setForeground(0, QColor(COL_PIT))
                it.setForeground(5, QColor(COL_PIT))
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
                diag.append(f"  第{idx}圈 {why}")
        self.lbl_diag.setText("\n".join(diag))

    # ------------------------------------------------------------ 选择
    def _selected_laps(self) -> list[Lap]:
        if not self._sess:
            return []
        out: list[Lap] = []
        for it in self.tree.selectedItems():
            idx = it.data(0, Qt.UserRole)
            for l in self._sess.laps:
                if l.index == idx:
                    out.append(l)
                    break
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
        if not self._sess or not self._sess.laps:
            return
        pool = [l for l in self._sess.laps if l.valid and l.lap_time_s > 5]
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
                f"单独显示最快圈 第{best.index}圈 "
                f"{fmt_laptime(best.lap_time_s)}")

    def _cycle_solo(self, sort_key) -> None:
        if not self._sess or not self._sess.laps:
            return
        pool = [l for l in self._sess.laps if l.valid and l.lap_time_s > 5]
        if not pool:
            pool = [l for l in self._sess.laps if l.lap_time_s > 1]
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
                f"单独显示 第{nxt.index}圈 {fmt_laptime(nxt.lap_time_s)}"
                f"    （再点表头切下一圈）")

    def _select_quiet(self, laps: list[Lap]) -> None:
        want = {l.index for l in laps}
        self._quiet = True
        try:
            self.tree.clearSelection()
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                if it.data(0, Qt.UserRole) in want:
                    it.setSelected(True)
            if laps:
                for i in range(self.tree.topLevelItemCount()):
                    it = self.tree.topLevelItem(i)
                    if it.data(0, Qt.UserRole) in want:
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
            return QColor(COL_PIT)
        if value <= 0 or not valid:
            return QColor(C["text_dim"])

        # 容差取 0.5 ms：记录里存的是 round(...,3)，而 lap_time_s 是原始浮点，
        # 直接比 1e-6 会因浮点误差（如 90.12300000000001 vs 90.123）
    # 判不中"打平历史"。
        TOL = 5e-4
        # 历史记录：历史值为 0 表示还没有记录，这时本次最快也算"建立记录"
        if hist <= 0:
            if sess_best > 0 and value <= sess_best + TOL:
                return QColor(COL_HIST)
        elif value <= hist + TOL:
            return QColor(COL_HIST)
        if sess_best > 0 and value <= sess_best + TOL:
            return QColor(COL_SESS)
        return QColor(COL_SLOW)

    def _update_record_banner(self, rec: dict) -> None:
        """在圈详情上方显示历史记录摘要。"""
        hist_lap = float(rec["lap"] or 0.0)
        if hist_lap <= 0:
            self.lbl_record.setText("历史最快  —（本次为首次记录）")
            self.lbl_record.setStyleSheet(
                f"color:{C['text_dim']};font-size:8pt;")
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
        self.lbl_record.setStyleSheet(
            f"color:{COL_HIST};font-size:8pt;font-weight:bold;")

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
                # 要带下一圈开头几帧，否则圈末那段取不到
                laps = self._sess.laps
                try:
                    i = laps.index(l)
                except ValueError:
                    i = -1
                tail = (laps[i + 1].frames[:8]
                        if 0 <= i < len(laps) - 1 else None)
                sec = lap_sectors(l, tail, self._sess.static.track)
                if any(v > 0 for v in sec):
                    seg = "  ".join(
                        f"S{k+1} {fmt_sector(v) if v > 0 else '–'}"
                        for k, v in enumerate(sec))
                    lines.append(f"分段   {seg}")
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

    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(C["bg"]))
    pal.setColor(QPalette.WindowText, QColor(C["text"]))
    pal.setColor(QPalette.Base, QColor(C["panel"]))
    pal.setColor(QPalette.Text, QColor(C["text"]))
    pal.setColor(QPalette.Button, QColor(C["panel2"]))
    pal.setColor(QPalette.ButtonText, QColor(C["text"]))
    pal.setColor(QPalette.Highlight, QColor(C["accent"]))
    pal.setColor(QPalette.HighlightedText, QColor("#0d1015"))
    pal.setColor(QPalette.ToolTipBase, QColor(C["panel2"]))
    pal.setColor(QPalette.ToolTipText, QColor(C["text"]))
    app.setPalette(pal)

    w = App()
    w.show()

    # 自检用：--tab N 启动后直接切到第 N 个 Tab 并截图退出。
    # 打包后靠模拟鼠标点击 Tab 不可靠（窗口缩放/DPI 会让坐标失准），
    # 用参数驱动才是确定性的验证方式。
    args = sys.argv[1:]
    tab_idx = None
    shot_path = None
    focus_key = None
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

    if tab_idx is not None or shot_path:
        from PySide6.QtCore import QTimer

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
            if tab_idx is not None and 0 <= tab_idx < w.nb.count():
                w.nb.setCurrentIndex(tab_idx)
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
