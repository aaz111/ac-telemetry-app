"""
主题配色 —— iOS 风格，深色 / 浅色两套 + 跟随系统。

为什么是"原地更新 C"
-------------------
`C[...]` 被 `qt_plots` / `track_panel` / `delta_panel` / `sector_bar` /
`mini_sector_bar` / `qt_live_panel` 等十余处用 `from .theme import C` 引用。
`from X import C` 拿到的是**同一个 dict 对象的引用**，所以切换主题时
只要 `C.update(...)` 原地改值，所有持有该引用的模块立刻看到新颜色
—— 不需要重新 import，也不需要重启。

同样的道理适用于 `LAP_COLORS`（list），用 `LAP_COLORS[:] = ...` 原地替换。

成绩四色 `COL_*` 是**字符串**，`from .theme import COL_HIST` 是值拷贝，
改模块变量不会同步到已 import 的地方。所以四色统一放进 `C`
（`col_hist` / `col_sess` / `col_slow` / `col_pit`），引用处一律从 C 取；
模块级 `COL_HIST` 等保留为**深色主题的初始值**，只为兼容旧的测试脚本。

设计约束（两套都遵守）
--------------------
1. **中性灰，不是蓝灰** —— iOS 靠背景**亮度差**分层，不画 1px 边框。
   深色是"底更暗、卡片更亮"，浅色反过来"底偏灰、卡片纯白"。
2. **系统色**用 Apple 官方色值。浅色主题用 Light 变体（比 Dark 深一档），
   因为同一色值在白底上对比度会掉一半。
3. **大圆角**（卡片 12 / 按钮 10 / 输入框 8），iOS 从不用直角。
4. **成绩四色在浅底上必须加深**：纯黄 `#ffd60a` 在白底几乎看不见，
   必须换成深橄榄色；否则"未刷新"那一列等于没有颜色。
"""
from __future__ import annotations

# ====================================================================
# 深色（iOS Dark）
# ====================================================================
# 注意：值是 `str`（十六进制色）**或 float**（fill_mul / grid_alpha
# 这类透明度系数），所以类型是 object 而不是 str。
DARK: dict[str, object] = {
    # ---- 背景层次（靠亮度差分层，不画边框）
    "bg":        "#000000",      # 窗口底（纯黑）
    "panel":     "#1c1c1e",      # 一级卡片：顶栏 / 侧栏 / 绘图面板
    "panel2":    "#2c2c2e",      # 二级：输入框 / 按钮 / 分段控件底座
    "border":    "#3a3a3c",      # 三级（只在必须画线的少数地方用）
    # ---- 文字
    "text":      "#ffffff",      # 主文字（iOS label 是纯白）
    "text_dim":  "#8e8e93",      # 三级 / 说明（iOS secondaryLabel）
    # ---- 系统色（Dark 变体，更亮更饱和）
    "accent":    "#0a84ff",      # iOS systemBlue
    "gas":       "#30d158",      # iOS systemGreen（油门）
    "brake":     "#ff453a",      # iOS systemRed（刹车）
    "speed":     "#bf5af2",      # iOS systemPurple（速度主色）
    "speed_dim": "#5e5ce6",      # iOS systemIndigo（多圈非最快圈）
    "gear_line": "#98989d",      # 挡位阶梯线（iOS systemGray）
    "rpm":       "#bf5af2",      # 转速（紫）
    "ers":       "#64d2ff",      # iOS systemCyan
    "ers_reg":   "#ff9f0a",      # iOS systemOrange（回收）
    "ers_out":   "#ff453a",      # 放电（红）
    # ---- 绘图
    "grid":      "#2c2c2e",      # 网格（iOS 图表参考线很淡）
    "plotbg":    "#0a0a0a",      # 绘图区底（比卡片再深一点）
    # ---- 分段条底色 / 中性色
    "seg1":      "#2b3350",      # S1 格子底
    "seg2":      "#2f3a52",      # S2
    "seg3":      "#33304d",      # S3
    "seg_neutral": "#2b3350",    # mini sector 无基准时的中性色
    "pit_tint":  "#4c8cc8",      # 维修区底纹（半透明叠加用）
    # ---- 成绩四色（圈次表 / 分段条）
    "col_hist":  "#bf5af2",      # 历史最快 —— 紫
    "col_sess":  "#30d158",      # 本次会话最快 —— 绿
    "col_slow":  "#ffd60a",      # 未刷新 —— 黄
    "col_pit":   "#64d2ff",      # 维修区 —— 青
    # ---- 前景反色（蓝底/彩色底上的文字）
    "on_accent": "#ffffff",      # 蓝底上的字
    "on_badge":  "#0d1015",      # 彩色 badge 上的深字
    # ---- 派生色
    "accent_hover": "#409cff",   # 主按钮悬停（比 accent 亮）
    "seg_knob":  "#48484a",      # 分段控件选中块的描边
    # ---- 地图底图（track_map.map_to_qimage 用）
    "map_bg":    "#12161c",      # 透明区填充
    "map_line":  "#a8b2c4",      # 边界线
    "map_pave":  "#2e3848",      # 路面填充
    "map_dim":   0.72,           # 彩色路缘石压暗系数
    # ---- 透明度系数（绘图用）
    # 深色底上 0.20 的填充刚好：看得出区域、又不盖住网格和线条。
    "fill_mul":  1.0,
    # 深色底上网格 alpha 0.16 够用；浅色底同样的 alpha 几乎看不见，
    # 需要放大到 2 倍左右（换来浅灰但可辨的参考线）。
    "grid_alpha": 0.16,
}

# ====================================================================
# 浅色（iOS Light）
# ====================================================================
LIGHT: dict[str, object] = {
    # ---- 背景层次：方向相反 —— 底色偏灰，卡片纯白（"纸上叠卡片"）
    "bg":        "#f2f2f7",      # iOS systemGroupedBackground
    "panel":     "#ffffff",      # 卡片纯白（比底更亮）
    "panel2":    "#e9e9ef",      # 输入框 / 按钮：比卡片暗一档
    "border":    "#d1d1d6",      # 分隔线（iOS separator）
    # ---- 文字
    "text":      "#000000",
    "text_dim":  "#6c6c70",      # 比 Dark 的 #8e8e93 深，白底上才读得清
    # ---- 系统色（Light 变体，比 Dark 深一档）
    "accent":    "#007aff",      # iOS systemBlue (Light)
    "gas":       "#34c759",      # iOS systemGreen (Light)
    "brake":     "#ff3b30",      # iOS systemRed (Light)
    "speed":     "#af52de",      # iOS systemPurple (Light)
    "speed_dim": "#5856d6",      # iOS systemIndigo (Light)
    "gear_line": "#8e8e93",
    "rpm":       "#af52de",
    "ers":       "#32ade6",      # iOS systemCyan (Light)
    "ers_reg":   "#ff9500",      # iOS systemOrange (Light)
    "ers_out":   "#ff3b30",
    # ---- 绘图
    "grid":      "#e5e5ea",      # 网格在白底上是浅灰
    "plotbg":    "#ffffff",      # 绘图区白底
    # ---- 分段条底色 / 中性色
    "seg1":      "#dfe4f2",      # 浅蓝灰
    "seg2":      "#e3e8f4",
    "seg3":      "#e9e3f0",
    "seg_neutral": "#e3e6ee",
    "pit_tint":  "#7aa8d8",
    # ---- 成绩四色：**必须加深**，浅色系统色在白底上对比度过低
    "col_hist":  "#8e2fb8",      # 深紫（#bf5af2 在白底只有 3.0:1）
    "col_sess":  "#1d8a3c",      # 深绿
    "col_slow":  "#8a6a00",      # 深橄榄（纯黄 #ffd60a 在白底几乎不可见）
    "col_pit":   "#0a7ea4",      # 深青
    # ---- 前景反色
    "on_accent": "#ffffff",      # 蓝底仍用白字（#007aff 足够深）
    "on_badge":  "#ffffff",      # 浅色主题的 badge 是深色彩底，用白字
    # ---- 派生色
    "accent_hover": "#0066d6",   # 悬停比 accent 再深一点
    "seg_knob":  "#ffffff",      # 分段控件选中块：白底浮在灰胶囊上
    # ---- 地图底图：浅色版 —— 深色路面线 + 浅灰路面
    "map_bg":    "#f2f2f7",      # 透明区填成底色（与卡片同色系）
    "map_line":  "#3a3a3c",      # 边界线：深色才看得见
    "map_pave":  "#d8d8de",      # 路面填充：比底稍深
    "map_dim":   1.0,            # 浅色下路缘石不压暗
    # ---- 透明度系数：浅底要大幅降低填充浓度
    # 实测踩到：深色那套 0.20 在白色绘图区上直接变成整片实色色块，
    # 网格和曲线全被盖住（截图里油门/刹车的绿红两块糊成一片）。
    # 0.30 倍后填充是淡淡的水彩感，网格与线条都还看得清。
    "fill_mul":  0.30,
    # 浅色底网格要更明显（深色版 0.16 在白底上等于没有）
    "grid_alpha": 0.55,
}

# ====================================================================
# 当前生效的色板（原地更新，保证所有 `from .theme import C` 同步）
# ====================================================================
C: dict[str, object] = dict(DARK)

# 多圈对比色 —— 16 色（9 圈时不能回到第 1 色的旧坑）
# list 是可变对象，切换主题时用 `[:] = ...` 原地替换才能真正同步。
DARK_LAPS = [
    "#0a84ff",   # blue
    "#30d158",   # green
    "#ff9f0a",   # orange
    "#ff375f",   # pink
    "#64d2ff",   # cyan
    "#ffd60a",   # yellow
    "#bf5af2",   # purple
    "#ac8e68",   # brown
    "#ff6482",   # light pink
    "#5e5ce6",   # indigo
    "#66d4cf",   # teal
    "#ff453a",   # red
    "#a2845e",   # dark brown
    "#98989d",   # gray
    "#ffd60a",   # yellow2
    "#32d74b",   # green2
]

# 浅色版：同色系但整体加深，白底上 16 条线仍要分得清
LIGHT_LAPS = [
    "#007aff",   # blue
    "#248a3d",   # green
    "#c93400",   # orange
    "#d70015",   # pink/red
    "#0089a7",   # cyan
    "#8a6a00",   # yellow → 深橄榄
    "#8e2fb8",   # purple
    "#8b6a45",   # brown
    "#c2185b",   # light pink → 深玫红
    "#4b45b8",   # indigo
    "#1a7f78",   # teal
    "#b3261e",   # red
    "#6d4c2e",   # dark brown
    "#6c6c70",   # gray
    "#9a7b00",   # yellow2
    "#1d8a3c",   # green2
]

LAP_COLORS: list[str] = list(DARK_LAPS)

# ---- 兼容旧引用（check_records.py 等测试脚本用；值 = 深色主题初始值）----
# 界面代码不要用这些常量，改从 `C["col_hist"]` 等取，否则切主题时不更新。
COL_HIST = DARK["col_hist"]
COL_SESS = DARK["col_sess"]
COL_SLOW = DARK["col_slow"]
COL_PIT = DARK["col_pit"]

# 主题模式（持久化到 records/ui_state.json）
MODE_LIGHT = "light"
MODE_DARK = "dark"
MODE_AUTO = "auto"          # 跟随系统（Windows 应用主题）

# 三态循环顺序（点按钮依次切换）。默认浅色（用户选定）。
MODES = (MODE_LIGHT, MODE_DARK, MODE_AUTO)
MODE_NAMES = {MODE_LIGHT: "浅色", MODE_DARK: "深色", MODE_AUTO: "跟随系统"}

_mode: str = MODE_LIGHT


def _apply_palette(light: bool) -> None:
    """把 C 与 LAP_COLORS 原地切到指定色板（会同步到所有引用方）。"""
    src = LIGHT if light else DARK
    C.update(src)
    LAP_COLORS[:] = LIGHT_LAPS if light else DARK_LAPS


def system_is_light() -> bool:
    """
    读 Windows 应用主题（浅色/深色）。

    Qt 6.5+ 的 `QStyleHints.colorScheme()` 是主路径；读不到时按浅色处理
    （返回 True）。**不要**用 RegWrite 之类的东西去改系统设置。
    """
    try:
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtCore import Qt
        app = QGuiApplication.instance()
        if app is None:
            return True
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return False
        if scheme == Qt.ColorScheme.Light:
            return True
        # Unknown：退回读注册表 AppsUseLightTheme
        import winreg
        with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            return bool(val)
    except Exception:
        return True


def effective_light(mode: str | None = None) -> bool:
    """某模式下实际是否用浅色（`auto` 要问系统）。"""
    m = mode or _mode
    if m == MODE_DARK:
        return False
    if m == MODE_LIGHT:
        return True
    return system_is_light()


def set_mode(mode: str) -> bool:
    """
    切换主题模式，返回**实际是否用了浅色**（auto 时由系统决定）。

    只改色板数据，不碰任何控件 —— 重绘由主窗口 `apply_theme()` 负责。
    """
    global _mode
    if mode not in MODES:
        mode = MODE_LIGHT
    _mode = mode
    light = effective_light(mode)
    _apply_palette(light)
    return light


def get_mode() -> str:
    return _mode


def next_mode() -> str:
    """三态循环：浅色 → 深色 → 跟随系统 → 浅色 …"""
    i = MODES.index(_mode) if _mode in MODES else 0
    return MODES[(i + 1) % len(MODES)]


# 模块加载时按默认模式初始化一次（浅色）
_apply_palette(effective_light(_mode))
