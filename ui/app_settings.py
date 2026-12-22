"""
数据驱动的应用设置（2026-12-19 新增）。

**每一项都不写死**：设置页的左侧分类、页签（工具栏入口）、各分类下的
子图、以及偏好项全部由本文件的表定义 —— 以后新增 / 删改设置项，只要
改这些表；若需要应用到新控件，在 `ui/qt_mainwindow.py` 的
`App._apply_settings` 里加对应处理即可。

存储：`records/ui_state.json` 的 `settings` 键（结构见 `default_settings()`）。
"""
from __future__ import annotations

import copy
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QFrame, QHBoxLayout, QLabel, QListWidget,
                               QMessageBox, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

from core.app_info import APP_NAME, APP_VERSION, REPO_URL
from core.dash_layout import sanitize_preset as _sanitize_dash_preset
from core.dash_layout import normalize_instruments as _norm_dash_instruments
from core.records import load_ui_state, update_ui_state
from .dash_panel import DASH_ITEMS
from .theme import C, MODE_NAMES, MODES, get_mode

SETTINGS_KEY = "settings"

# ---------------------------------------------------------------- 表定义
# 左侧分类（顺序即显示顺序）
SECTIONS = [
    ("about", "软件信息"),
    ("theme", "主题选项"),
    ("telemetry", "遥测选项"),
    ("dash", "仪表设置"),
]

# 页签（工具栏展示的大分类）：(key, 标签) —— 顺序即工具栏顺序
TAB_ITEMS = [
    ("main", "主曲线"),
    ("tyres", "轮胎"),
    ("gg", "G-G"),
    ("delta", "差值"),
    ("attitude", "姿态"),
    ("live", "● 实时"),
]

# 每个页签下的子图：(page_key, item_key, 标签)
# item_key 与各面板内部 key 一致：主曲线 pedal/gear/ers/pwr；轮胎 "0".."5"；
# G-G gg/time；差值 time/speed；姿态 att/head/slip。
SUBPLOT_ITEMS = [
    ("main", "pedal", "油门 / 刹车"),
    ("main", "gear", "挡位 / 速度"),
    ("main", "ers", "电量"),
    ("main", "pwr", "ERS 档位 / 放电功率"),
    ("tyres", "0", "胎温 内侧"),
    ("tyres", "1", "胎温 中部"),
    ("tyres", "2", "胎温 外侧"),
    ("tyres", "3", "胎芯温度"),
    ("tyres", "4", "胎压"),
    ("tyres", "5", "磨损 %"),
    ("gg", "gg", "G-G 图"),
    ("gg", "time", "加速度时序"),
    ("delta", "time", "时间差"),
    ("delta", "speed", "速度差"),
    ("attitude", "att", "俯仰 / 侧倾"),
    ("attitude", "head", "漂移角"),
    ("attitude", "slip", "四轮滑移率"),
]

# 偏好设置：kind = bool / choice
PREF_ITEMS = [
    {
        "key": "plot_fill",
        "label": "主曲线色块填充",
        "kind": "bool",
        "default": True,
        "hint": "关闭后主曲线只画线，不填色块",
    },
    {
        "key": "x_mode",
        "label": "X 轴默认模式",
        "kind": "choice",
        "default": "time",
        "options": [("time", "圈内时间"), ("progress", "赛道进度")],
        "hint": "启动时 X 轴使用的模式（工具栏的 X 轴切换仍可临时改）",
    },
    {
        "key": "auto_update_check",
        "label": "启动时自动检查更新",
        "kind": "bool",
        "default": True,
        "hint": "启动后静默检查 GitHub Release；有新版本时提示，不自动安装",
    },
]


# ---------------------------------------------------------------- 状态读写
def default_settings() -> dict:
    return {
        "tabs": {k: True for k, _ in TAB_ITEMS},
        "subplots": {f"{p}.{k}": True for p, k, _ in SUBPLOT_ITEMS},
        "prefs": {it["key"]: it["default"] for it in PREF_ITEMS},
        # 仪表显示项（2026-12-20）：(风格, key, 标签)，默认全 True；
        # 改 ui_state.json 的 settings.dash（设 false 隐藏）。**设置页暂无 UI**
        "dash": {f"{s}.{k}": True for s, k, _ in DASH_ITEMS},
        # 仪表集合（2026-12-21）：按风格各一份 {"active": 名 或 "", "items": [{"name","cells"}]}
        # active="" = 内置默认仪表；items = 自定义仪表列表（原仪表保持不变、可多份）
        "dash_instruments": {
            "f1": {"active": "", "items": []},
            "gt": {"active": "", "items": []},
        },
    }


def normalize_settings(saved) -> dict:
    """把外部读来的设置合并进默认值（只保留表里认识的键，值做类型校验）。"""
    d = default_settings()
    if not isinstance(saved, dict):
        return d
    tb = saved.get("tabs")
    if isinstance(tb, dict):
        for k in d["tabs"]:
            if isinstance(tb.get(k), bool):
                d["tabs"][k] = tb[k]
    sb = saved.get("subplots")
    if isinstance(sb, dict):
        for k in d["subplots"]:
            if isinstance(sb.get(k), bool):
                d["subplots"][k] = sb[k]
    db = saved.get("dash")
    if isinstance(db, dict):
        for k in d["dash"]:
            if isinstance(db.get(k), bool):
                d["dash"][k] = db[k]
    di = saved.get("dash_instruments")
    if isinstance(di, dict):
        for st in ("f1", "gt"):
            d["dash_instruments"][st] = _norm_dash_instruments(di.get(st))
    # 旧格式迁移（2026-12-20 用 settings.dash_custom[style] = preset|None）：
    # 新键没有可用数据时，把旧自定义预设转成一条自定义仪表并设为 active
    dc = saved.get("dash_custom")
    if isinstance(dc, dict):
        for st in ("f1", "gt"):
            cur = d["dash_instruments"][st]
            if cur["items"] or cur["active"]:
                continue
            raw = dc.get(st)
            if isinstance(raw, dict) and isinstance(raw.get("cells"), list):
                p = _sanitize_dash_preset(raw)
                if p is not None:
                    nm = str(p.get("name") or "自定义预设").strip()[:40] or "自定义预设"
                    cur["items"].append({"name": nm, "cells": p["cells"]})
                    cur["active"] = nm
    pr = saved.get("prefs")
    if isinstance(pr, dict):
        for it in PREF_ITEMS:
            key = it["key"]
            if key not in pr:
                continue
            v = pr[key]
            if it["kind"] == "bool":
                if isinstance(v, bool):
                    d["prefs"][key] = v
            else:
                allowed = [o for o, _ in it["options"]]
                if v in allowed:
                    d["prefs"][key] = v
    return d


def load_settings() -> dict:
    """读设置。环境变量 DSH_NO_PREF=1（自检用）时忽略已存设置、返回默认值。"""
    if os.environ.get("DSH_NO_PREF"):
        return default_settings()
    try:
        saved = load_ui_state().get(SETTINGS_KEY)
    except Exception:
        saved = None
    return normalize_settings(saved)


def save_settings(settings: dict) -> dict:
    """持久化（合并写入 ui_state.json 的 settings 键），返回规范化后的设置。"""
    s = normalize_settings(settings)
    try:
        update_ui_state({SETTINGS_KEY: s})
    except Exception:
        pass
    return s


def get_setting(settings: dict, sid: str):
    """sid 形如 'tabs/attitude'、'subplots/main.ers'、'prefs/plot_fill'。"""
    section, _, rest = str(sid).partition("/")
    return (settings.get(section) or {}).get(rest)


def set_setting(settings: dict, sid: str, value) -> dict:
    """
    返回修改后的新设置 dict（不改原 dict）；非法取值抛 ValueError / KeyError。

    分组至少保留一项：页签全部隐藏、某个分类的子图全部隐藏都会被拒绝。
    """
    section, _, rest = str(sid).partition("/")
    out = copy.deepcopy(normalize_settings(settings))
    if section == "tabs":
        if rest not in out["tabs"]:
            raise KeyError(rest)
        v = bool(value)
        if not v and all(not out["tabs"][k] for k in out["tabs"] if k != rest):
            raise ValueError("至少保留一个显示的页签")
        out["tabs"][rest] = v
    elif section == "subplots":
        if rest not in out["subplots"]:
            raise KeyError(rest)
        v = bool(value)
        page = rest.split(".", 1)[0]
        if not v:
            same = [k for k in out["subplots"]
                    if k.startswith(page + ".") and k != rest]
            if same and all(not out["subplots"][k] for k in same):
                raise ValueError("每个分类至少保留一张子图")
        out["subplots"][rest] = v
    elif section == "dash":
        if rest not in out["dash"]:
            raise KeyError(rest)
        v = bool(value)
        style = rest.split(".", 1)[0]
        if not v:
            same = [k for k in out["dash"]
                    if k.startswith(style + ".") and k != rest]
            if same and all(not out["dash"][k] for k in same):
                raise ValueError("每种仪表至少保留一个显示项")
        out["dash"][rest] = v
    elif section == "prefs":
        spec = next((it for it in PREF_ITEMS if it["key"] == rest), None)
        if spec is None:
            raise KeyError(rest)
        if spec["kind"] == "bool":
            out["prefs"][rest] = bool(value)
        else:
            allowed = [o for o, _ in spec["options"]]
            if value not in allowed:
                raise ValueError(f"不支持的取值: {value!r}")
            out["prefs"][rest] = value
    else:
        raise KeyError(section)
    return out


def visible_tabs(settings: dict) -> list[str]:
    """当前应该显示的页签 key 列表（按 TAB_ITEMS 顺序）。"""
    out = [k for k, _ in TAB_ITEMS
           if (settings.get("tabs") or {}).get(k, True)]
    return out or [TAB_ITEMS[0][0]]


def hidden_subplots(settings: dict, page: str) -> list[str]:
    """某页签下被隐藏的子图 item_key 列表。"""
    sb = settings.get("subplots") or {}
    return [k for p, k, _ in SUBPLOT_ITEMS
            if p == page and not sb.get(f"{p}.{k}", True)]


def hidden_dash_items(settings: dict) -> list[str]:
    """被隐藏的仪表显示项（形如 'f1.speed' / 'gt.rpm'）；默认全显示。"""
    ds = settings.get("dash") or {}
    return [k for k in ds if not ds.get(k, True)]


# ---------------------------------------------------------------- 设置页样式
def dialog_qss() -> str:
    return f"""
QDialog {{ background: {C['bg']}; color: {C['text']}; border: 1px solid {C['border']}; }}
QLabel#SettingsTitle {{ color: {C['text']}; font-size: 16pt; font-weight: 600; }}
QLabel#SettingsGroup {{ color: {C['accent']}; font-size: 10pt; font-weight: 600; }}
QLabel#SettingName {{ color: {C['text']}; font-size: 10pt; }}
QLabel#SettingHint {{ color: {C['text_dim']}; font-size: 8pt; }}
QLabel#SettingValue {{ color: {C['text']}; font-size: 10pt; }}
QListWidget#SettingsNav {{ background: {C['panel']}; color: {C['text']};
    border: 1px solid {C['border']}; border-radius: 12px; padding: 8px;
    outline: 0; font-size: 11pt; }}
QListWidget#SettingsNav::item {{ padding: 11px 10px; border-radius: 8px; }}
QListWidget#SettingsNav::item:hover {{ background: {C['panel2']}; }}
QListWidget#SettingsNav::item:selected {{ background: {C['panel2']};
    color: {C['text']}; }}
QScrollArea#SettingsScroll {{ background: transparent; border: none; }}
QWidget#SettingsBody {{ background: transparent; }}
QWidget#SettingRow {{ background: transparent; }}
QPushButton#ThemeOption {{ background: {C['panel2']}; color: {C['text']};
    border: 1px solid {C['border']}; border-radius: 10px;
    padding: 16px 10px; font-size: 11pt; }}
QPushButton#ThemeOption:hover {{ background: {C['border']}; }}
QPushButton#ThemeOption:checked {{ background: {C['panel']};
    border: 2px solid {C['accent']}; }}
QPushButton#SettingsClose {{ background: {C['panel2']}; color: {C['text']};
    border: 1px solid {C['border']}; border-radius: 8px; padding: 6px 14px; }}
QPushButton#SettingsClose:hover {{ background: {C['border']}; }}
QPushButton#UpdateAction {{ background: {C['accent']}; color: {C['on_accent']};
    border: 1px solid {C['accent']}; border-radius: 8px; padding: 7px 16px;
    font-weight: 600; }}
QPushButton#UpdateAction:hover {{ background: {C['accent2'] if C.get('accent2') else C['accent']}; }}
QPushButton#UpdateAction:disabled {{ background: {C['panel2']}; color: {C['text_dim']};
    border: 1px solid {C['border']}; }}
QProgressBar#UpdateProgress {{ background: {C['panel2']}; border: 1px solid {C['border']};
    border-radius: 4px; }}
QProgressBar#UpdateProgress::chunk {{ background: {C['accent']}; border-radius: 3px; }}
QLabel#UpdateStatus {{ color: {C['text']}; font-size: 10pt; }}
QLabel#UpdateNotes {{ color: {C['text_dim']}; font-size: 9pt; }}
"""


# 各分类页面构建函数表：section_id → SettingsDialog 方法名
# 新增分类只需要在 SECTIONS 加一行 + 在这里登记（或实现 _page_<id>）。
PAGE_BUILDERS = {
    "about": "_page_about",
    "theme": "_page_theme",
    "telemetry": "_page_telemetry",
    "dash": "_page_dash",
}


class SettingsDialog(QDialog):
    """设置页：左侧分类导航，右侧内容（参考常见设置页样式）。

    2026-12-19 用户要求：做成**无边框窗口** —— 没有系统标题栏/边框；
    顶部标题区（「设置」所在那一行）可按住拖动窗口，右上角「关闭」
    按钮或 Esc 关闭；边缘可拖拽调整大小（内容区控件会自己消费鼠标事件，
    所以不会误拖）。
    """

    HEADER_H = 54       # 顶部可拖动区域高度（px）
    EDGE = 8            # 边缘拖拽调整大小的热区（px）

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self._drag = None
        self.setMouseTracking(True)
        self._app = app
        self._theme_btns: dict[str, QPushButton] = {}
        self._tab_checks: dict[str, QCheckBox] = {}
        self._sub_checks: dict[str, QCheckBox] = {}
        self._pref_controls: dict[str, QWidget] = {}
        self._dash_editor = None
        self.setWindowTitle("设置")
        self.setModal(False)
        self.resize(920, 640)
        self.setMinimumSize(760, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("设置")
        title.setObjectName("SettingsTitle")
        # 标题不接收鼠标 → 在标题上按下也能拖动窗口
        title.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        head.addWidget(title)
        head.addStretch(1)
        btn_close = QPushButton("关闭")
        btn_close.setObjectName("SettingsClose")
        btn_close.clicked.connect(self.close)
        head.addWidget(btn_close)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        self._nav = QListWidget()
        self._nav.setObjectName("SettingsNav")
        self._nav.setFixedWidth(180)
        self._nav.setFocusPolicy(Qt.NoFocus)
        self._stack = QStackedWidget()
        for sid, name in SECTIONS:
            self._nav.addItem(name)
            fn = getattr(self, PAGE_BUILDERS.get(sid, f"_page_{sid}"), None)
            page = fn(sid) if callable(fn) else self._page_generic(sid, name)
            self._stack.addWidget(page)
        body.addWidget(self._nav, 0)
        body.addWidget(self._stack, 1)
        root.addLayout(body, 1)
        self._nav.currentRowChanged.connect(self._stack.setCurrentIndex)
        if self._nav.count():
            self._nav.setCurrentRow(0)
        # 应用内更新：监听后台检查/下载状态，刷新「软件信息」页的按钮
        ctrl = getattr(self._app, "update_ctrl", None)
        if ctrl is not None:
            try:
                ctrl.state_changed.connect(self.sync_update)
                self.sync_update()
            except Exception:
                pass

    # ------------------------------------------------------------ 通用构建
    def _settings(self) -> dict:
        return self._app.get_settings()

    def _toggle_row(self, label: str, hint: str, checked: bool,
                    on_change) -> QWidget:
        """一行开关：左边标题+说明，右边开关（iOS 样式 QCheckBox）。
        on_change(checked) 返回 False 表示拒绝（如：至少保留一个）→ 回滚。"""
        row = QWidget()
        row.setObjectName("SettingRow")
        h = QHBoxLayout(row)
        h.setContentsMargins(2, 5, 2, 5)
        h.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(2)
        l1 = QLabel(label)
        l1.setObjectName("SettingName")
        left.addWidget(l1)
        if hint:
            l2 = QLabel(hint)
            l2.setObjectName("SettingHint")
            l2.setWordWrap(True)
            left.addWidget(l2)
        h.addLayout(left, 1)
        cb = QCheckBox()
        cb.setChecked(bool(checked))
        cb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        def _on(v):
            ok = True
            try:
                ok = on_change(bool(v)) is not False
            except Exception:
                ok = False
            if not ok:
                cb.blockSignals(True)
                cb.setChecked(not bool(v))
                cb.blockSignals(False)

        cb.toggled.connect(_on)
        h.addWidget(cb, 0, Qt.AlignRight | Qt.AlignVCenter)
        row._check = cb                    # 测试/刷新用
        return row

    def _choice_row(self, label: str, hint: str, current: str,
                    options: list[tuple[str, str]], on_change) -> QWidget:
        row = QWidget()
        row.setObjectName("SettingRow")
        h = QHBoxLayout(row)
        h.setContentsMargins(2, 5, 2, 5)
        h.setSpacing(10)
        left = QVBoxLayout()
        left.setSpacing(2)
        l1 = QLabel(label)
        l1.setObjectName("SettingName")
        left.addWidget(l1)
        if hint:
            l2 = QLabel(hint)
            l2.setObjectName("SettingHint")
            l2.setWordWrap(True)
            left.addWidget(l2)
        h.addLayout(left, 1)
        cb = QComboBox()
        for val, name in options:
            cb.addItem(name, val)
        idx = cb.findData(current)
        if idx >= 0:
            cb.setCurrentIndex(idx)
        cb.setMinimumWidth(130)

        def _on(i):
            val = cb.itemData(i)
            ok = True
            try:
                ok = on_change(val) is not False
            except Exception:
                ok = False
            if not ok:
                old = cb.findData(current)
                cb.blockSignals(True)
                if old >= 0:
                    cb.setCurrentIndex(old)
                cb.blockSignals(False)

        cb.currentIndexChanged.connect(_on)
        h.addWidget(cb, 0, Qt.AlignRight | Qt.AlignVCenter)
        row._combo = cb
        return row

    @staticmethod
    def _card(title: str, hint: str = "", rows: list[QWidget] | None = None,
              extra: QWidget | None = None) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(6)
        t = QLabel(title)
        t.setObjectName("SettingsGroup")
        v.addWidget(t)
        if hint:
            h = QLabel(hint)
            h.setObjectName("SettingHint")
            h.setWordWrap(True)
            v.addWidget(h)
        for r in rows or []:
            v.addWidget(r)
        if extra is not None:
            v.addWidget(extra)
        return card

    def _scroll_page(self) -> tuple[QWidget, QVBoxLayout]:
        outer = QWidget()
        ol = QVBoxLayout(outer)
        ol.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("SettingsBody")
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 10, 0)
        il.setSpacing(12)
        scroll.setWidget(inner)
        ol.addWidget(scroll)
        return outer, il

    # ------------------------------------------------------------ 软件信息
    def _page_about(self, _sid: str) -> QWidget:
        page, il = self._scroll_page()
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(10)
        name = QLabel(f"{APP_NAME}")
        name.setObjectName("SettingsTitle")
        v.addWidget(name)
        ver = QLabel(f"版本 {APP_VERSION}")
        ver.setObjectName("SettingHint")
        v.addWidget(ver)
        v.addSpacing(6)
        info = [
            ("程序", APP_NAME),
            ("版本", APP_VERSION),
            ("仓库", REPO_URL),
        ]
        try:
            import PySide6
            import pyqtgraph
            import numpy
            info += [
                ("Python", sys.version.split()[0]),
                ("PySide6", PySide6.__version__),
                ("pyqtgraph", pyqtgraph.__version__),
                ("numpy", numpy.__version__),
            ]
        except Exception:
            pass
        for k, val in info:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 2, 0, 2)
            lk = QLabel(k)
            lk.setObjectName("SettingHint")
            lv = QLabel(str(val))
            lv.setObjectName("SettingValue")
            lv.setTextInteractionFlags(Qt.TextSelectableByMouse)
            h.addWidget(lk)
            h.addStretch(1)
            h.addWidget(lv)
            v.addWidget(row)
        il.addWidget(card)
        il.addWidget(self._build_update_card())
        il.addStretch(1)
        return page

    # ------------------------------------------------------------ 应用内更新
    def _build_update_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)
        t = QLabel("应用内更新")
        t.setObjectName("SettingsGroup")
        v.addWidget(t)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.lbl_update_status = QLabel("尚未检查更新")
        self.lbl_update_status.setObjectName("UpdateStatus")
        self.lbl_update_status.setWordWrap(True)
        row.addWidget(self.lbl_update_status, 1)
        self.btn_update_check = QPushButton("检查更新")
        self.btn_update_check.setObjectName("UpdateAction")
        self.btn_update_check.clicked.connect(self._on_update_check)
        row.addWidget(self.btn_update_check)
        self.btn_update_install = QPushButton("下载并安装")
        self.btn_update_install.setObjectName("UpdateAction")
        self.btn_update_install.clicked.connect(self._on_update_install)
        self.btn_update_install.setVisible(False)
        row.addWidget(self.btn_update_install)
        v.addLayout(row)
        self.progress_update = QProgressBar()
        self.progress_update.setObjectName("UpdateProgress")
        self.progress_update.setTextVisible(False)
        self.progress_update.setFixedHeight(8)
        self.progress_update.setVisible(False)
        v.addWidget(self.progress_update)
        self.lbl_update_notes = QLabel("")
        self.lbl_update_notes.setObjectName("UpdateNotes")
        self.lbl_update_notes.setWordWrap(True)
        self.lbl_update_notes.setVisible(False)
        v.addWidget(self.lbl_update_notes)
        hint = QLabel("从 GitHub Release 检查新版本；下载后校验 SHA-256，"
                      "确认后静默安装并自动重启（非安装版仅手动运行安装包）。")
        hint.setObjectName("SettingHint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        return card

    def _update_ctrl(self):
        return getattr(self._app, "update_ctrl", None)

    def sync_update(self) -> None:
        """按 controller 状态刷新更新区的文本、按钮与进度条。"""
        ctrl = self._update_ctrl()
        if ctrl is None or not hasattr(self, "btn_update_check"):
            return
        st = ctrl.state
        msg = ctrl.message or ""
        self.lbl_update_status.setText(msg)
        busy = st in ("checking", "downloading", "applying")
        self.btn_update_check.setEnabled(not busy)
        self.btn_update_check.setText("检查中…" if st == "checking" else "检查更新")
        self.progress_update.setVisible(st == "downloading")
        if st == "downloading":
            done, total = ctrl.progress
            self.progress_update.setRange(0, 1000 if total <= 0 else total)
            self.progress_update.setValue(1000 if total <= 0 else min(done, total))
            if total > 0:
                self.lbl_update_status.setText(
                    f"正在下载… {int(done * 100 / total)}%（{done / 1048576:.1f} / "
                    f"{total / 1048576:.1f} MB）")
        info = ctrl.info
        can_auto = bool(info and info.can_auto_install)
        self.btn_update_install.setVisible(st in ("available", "ready"))
        if st == "available":
            self.btn_update_install.setText("下载并安装" if can_auto else "打开下载页")
        elif st == "ready":
            self.btn_update_install.setText("立即安装并重启")
        self.btn_update_install.setEnabled(st in ("available", "ready"))
        notes = info.notes if info else ""
        self.lbl_update_notes.setVisible(bool(notes))
        self.lbl_update_notes.setText(notes)

    def _on_update_check(self) -> None:
        ctrl = self._update_ctrl()
        if ctrl is not None:
            ctrl.check(manual=True)
            self.sync_update()

    def _on_update_install(self) -> None:
        ctrl = self._update_ctrl()
        if ctrl is None or ctrl.info is None:
            return
        info = ctrl.info
        if ctrl.state == "available":
            if not info.can_auto_install:
                import webbrowser
                webbrowser.open(info.url)
                return
            notes = f"\n\n{info.notes}" if info.notes else ""
            r = QMessageBox.question(
                self, "发现新版本",
                f"发现新版本 v{info.version}（当前 v{APP_VERSION}）{notes}\n\n"
                "是否下载并安装？\n更新完成后程序会自动重新启动。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if r == QMessageBox.Yes:
                ctrl.download()
        elif ctrl.state == "ready":
            r = QMessageBox.question(
                self, "安装更新",
                f"v{info.version} 已下载并通过 SHA-256 校验。\n\n"
                "现在安装并重启程序？（安装期间程序会关闭）",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if r == QMessageBox.Yes:
                ctrl.install()

    # ------------------------------------------------------------ 主题选项
    def _page_theme(self, _sid: str) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        card = QFrame()
        card.setObjectName("Card")
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 16)
        cv.setSpacing(10)
        t = QLabel("外观")
        t.setObjectName("SettingsGroup")
        cv.addWidget(t)
        row = QHBoxLayout()
        row.setSpacing(12)
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        self._theme_btns = {}
        for mode in MODES:
            b = QPushButton(MODE_NAMES.get(mode, mode))
            b.setObjectName("ThemeOption")
            b.setCheckable(True)
            b.setMinimumHeight(64)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _c=False, m=mode: self._pick_theme(m))
            grp.addButton(b)
            row.addWidget(b, 1)
            self._theme_btns[mode] = b
        cv.addLayout(row)
        hint = QLabel("浅色 / 深色 / 跟随系统 三选一，切换立即生效并记住")
        hint.setObjectName("SettingHint")
        cv.addWidget(hint)
        v.addWidget(card)
        v.addStretch(1)
        self.sync_theme()
        return page

    def _pick_theme(self, mode: str) -> None:
        try:
            self._app.apply_theme(mode)
        except Exception:
            pass
        self.sync_theme()

    def sync_theme(self) -> None:
        """把三态按钮的选中状态同步成当前主题。"""
        cur = get_mode()
        for m, b in getattr(self, "_theme_btns", {}).items():
            try:
                b.blockSignals(True)
                b.setChecked(m == cur)
                b.blockSignals(False)
            except Exception:
                pass

    # ------------------------------------------------------------ 遥测选项
    def _page_telemetry(self, _sid: str) -> QWidget:
        page, il = self._scroll_page()
        st = self._settings()
        # 1) 页签
        rows = []
        self._tab_checks = {}
        for key, label in TAB_ITEMS:
            row = self._toggle_row(
                label, "", bool((st.get("tabs") or {}).get(key, True)),
                lambda v, k=key: self._app.set_setting(f"tabs/{k}", v))
            rows.append(row)
            self._tab_checks[key] = row._check
        il.addWidget(self._card(
            "显示的页签", "关闭的页签不会出现在工具栏（至少保留一个显示的页签）",
            rows))
        # 2) 每个页签下的子图
        tab_names = dict(TAB_ITEMS)
        self._sub_checks = {}
        for key, label in TAB_ITEMS:
            items = [s for s in SUBPLOT_ITEMS if s[0] == key]
            if not items:
                continue
            rows = []
            for _page, skey, slabel in items:
                sid = f"subplots/{_page}.{skey}"
                row = self._toggle_row(
                    slabel, "", bool((st.get("subplots") or {}).get(
                        f"{_page}.{skey}", True)),
                    lambda v, s=sid: self._app.set_setting(s, v))
                rows.append(row)
                self._sub_checks[f"{key}.{skey}"] = row._check
            il.addWidget(self._card(
                f"「{label if key != 'live' else tab_names.get(key, label)}」子图",
                "关闭后该子图不再显示（同分类至少保留一张）", rows))
        # 3) 偏好设置
        rows = []
        self._pref_controls = {}
        for spec in PREF_ITEMS:
            key = spec["key"]
            cur = (st.get("prefs") or {}).get(key, spec.get("default"))
            if spec["kind"] == "bool":
                row = self._toggle_row(
                    spec["label"], spec.get("hint", ""), bool(cur),
                    lambda v, k=key: self._app.set_setting(f"prefs/{k}", v))
                self._pref_controls[key] = row._check
            else:
                row = self._choice_row(
                    spec["label"], spec.get("hint", ""), str(cur),
                    list(spec["options"]),
                    lambda v, k=key: self._app.set_setting(f"prefs/{k}", v))
                self._pref_controls[key] = row._combo
            rows.append(row)
        il.addWidget(self._card("偏好设置", "", rows))
        il.addStretch(1)
        return page

    # ------------------------------------------------------------ 兜底页
    def _page_dash(self, _sid: str) -> QWidget:
        """仪表设置：左预览（可交互）+ 右设置区（预设组件 / 格子设置）。"""
        from .dash_editor import DashLayoutEditor
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        editor = DashLayoutEditor(self._app)
        self._dash_editor = editor
        v.addWidget(editor)
        return page

    def _page_generic(self, sid: str, name: str) -> QWidget:
        page, il = self._scroll_page()
        lab = QLabel(f"（未实现的分组：{sid}）")
        lab.setObjectName("SettingHint")
        il.addWidget(lab)
        il.addStretch(1)
        return page

    # ------------------------------------------------------------ 刷新
    def refresh_state(self) -> None:
        """主题切换后调用：更新三态按钮检查态。"""
        self.sync_theme()

    # ------------------------------------------------------------ 无边框交互
    def _edges_at(self, pos) -> tuple[bool, bool, bool, bool]:
        m = self.EDGE
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        return (x <= m, x >= w - m, y <= m, y >= h - m)

    @staticmethod
    def _cursor_for(edges):
        l, r, t, b = edges
        if (l or r) and (t or b):
            return (Qt.SizeFDiagCursor if (l and t) or (r and b)
                    else Qt.SizeBDiagCursor)
        if l or r:
            return Qt.SizeHorCursor
        if t or b:
            return Qt.SizeVerCursor
        return None

    def mousePressEvent(self, ev) -> None:                  # noqa: N802
        """无边框窗口（2026-12-19）：标题区拖动；四边/四角拖拽调整大小。"""
        if ev.button() == Qt.LeftButton:
            p = ev.position().toPoint()
            edges = self._edges_at(p)
            if any(edges):
                self._drag = ("resize", edges, ev.globalPosition().toPoint(),
                              self.geometry())
                cur = self._cursor_for(edges)
                if cur is not None:
                    self.setCursor(cur)
                ev.accept()
                return
            if p.y() <= self.HEADER_H:
                self._drag = ("move", ev.globalPosition().toPoint(),
                              self.geometry())
                self.setCursor(Qt.SizeAllCursor)
                ev.accept()
                return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev) -> None:                   # noqa: N802
        gp = ev.globalPosition().toPoint()
        if self._drag is None:
            cur = self._cursor_for(self._edges_at(ev.position().toPoint()))
            if cur is not None:
                self.setCursor(cur)
            else:
                self.unsetCursor()
            return
        if self._drag[0] == "move":
            start, g = self._drag[1], self._drag[2]
            self.move(g.x() + gp.x() - start.x(),
                      g.y() + gp.y() - start.y())
        else:
            edges, start, g = self._drag[1], self._drag[2], self._drag[3]
            l, r, t, b = edges
            dx = gp.x() - start.x()
            dy = gp.y() - start.y()
            nw, nh = g.width(), g.height()
            if l or r:
                nw = g.width() + (dx if r else -dx)
            if t or b:
                nh = g.height() + (dy if b else -dy)
            nw = max(self.minimumWidth(), nw)
            nh = max(self.minimumHeight(), nh)
            nx = g.x() + g.width() - nw if l else g.x()
            ny = g.y() + g.height() - nh if t else g.y()
            self.setGeometry(nx, ny, nw, nh)
        ev.accept()

    def mouseReleaseEvent(self, ev) -> None:                # noqa: N802
        self._drag = None
        self.unsetCursor()
        super().mouseReleaseEvent(ev)

    def keyPressEvent(self, ev) -> None:                    # noqa: N802
        if ev.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(ev)
